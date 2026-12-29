#!/usr/bin/env bash
# Corre ./actualizar.sh --push todos los días a las 10:00 y 23:30, con launchd. Se instala una vez y no hay que hacer nada más.
# Si a esa hora el Mac duerme o no hay conexión, se reintenta sola cuando esté despierto y con internet.
#
# Uso:
#   ./automatico.sh instalar   # lo programa (también lo reanuda después de pausar o de un rechazo de ESPN)
#   ./automatico.sh estado     # la última corrida, la última buena, la última falla con su causa y si hay un reintento pendiente
#   ./automatico.sh probar     # una corrida completa con launchd, sin publicar
#   ./automatico.sh pausar     # deja de correr; conserva los registros
#   ./automatico.sh quitar     # lo saca y borra los registros: no deja rastros
#
# Los registros quedan en registros/ (git los ignora) y se borran a los 30 días. Detalles: docs/uso.md
set -uo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${RAIZ:?}" || exit 1

# Las variables LIGA_... son para las pruebas: por defecto no hay que definir ninguna.
NOMBRE="${LIGA_NOMBRE:-cl.lacabapio.actualizar}"
AGENTES="${LIGA_AGENTES:-$HOME/Library/LaunchAgents}"
LIMITE="${LIGA_LIMITE:-1800}"            # segundos con el Mac despierto: una corrida que demora más se corta
SALTO="${LIGA_SALTO:-10}"                # segundos: si el reloj salta esto entre dos vueltas de una espera, el Mac estuvo dormido
PAUSA_RED="${LIGA_PAUSA_RED:-20}"        # segundos entre intentos: al despertar, la red demora en volver
INTENTOS_RED=6
PAUSA_DOCKER="${LIGA_PAUSA_DOCKER:-2}"   # segundos entre una lista de contenedores y la siguiente, recién abierto Docker
RUTA="${LIGA_PATH:-/opt/homebrew/bin:/usr/local/bin:$HOME/.docker/bin:/usr/bin:/bin:/usr/sbin:/sbin}"   # launchd solo trae /usr/bin:/bin:/usr/sbin:/sbin

REGISTROS="$RAIZ/registros"
ESTADO="$REGISTROS/estado"
PYTHON="$RAIZ/venv/bin/python"
HORA=3600
REVISAR=300              # segundos entre una mirada y otra del agente de reintentos, que sale al instante si no hay nada pendiente
REINTENTOS=3             # por cada corrida programada, contando solo los que alcanzan a pedirle algo a ESPN
ESPERAS=(600 1800 3600)  # segundos antes de cada uno
SEGUIDAS=3   # si una parte menor falla estas corridas seguidas, se dice en el aviso y en estado
# Lo único que cambia la actualización automática. Todo se puede volver a generar desde la base.
GENERADOS=(web/datos.js web/estadisticas.js web/planteles.js web/jugadores.js data/predicciones.csv data/predicciones_conteos.csv)

FECHA_SOLA='^ *"(generado|actualizado)": "[0-9]{4}-[0-9]{2}-[0-9]{2}",?$'   # la misma que en actualizar.sh

leer_dato() { cat "$ESTADO/$1" 2>/dev/null || true; }
olvidar() { local n; for n in "$@"; do rm -f "${ESTADO:?}/${n:?}"; done; }
fecha() { date -r "$1" "+$2" 2>/dev/null || date -d "@$1" "+$2"; }
avisar() { osascript -e 'on run a' -e 'display notification (item 1 of a) with title "LA CABAPIO"' -e 'end run' "$1" >/dev/null 2>&1 || true; }
una_linea() { tr '\n' ' ' | sed 's/  */ /g; s/ $//'; }

referencia() {   # la última actualización buena o, si todavía no hay, cuándo se instaló
  local buena instalado
  buena="$(leer_dato ultima_buena)"; instalado="$(leer_dato instalado)"
  if (( ${buena:-0} > ${instalado:-0} )); then echo "$buena"; else echo "${instalado:-0}"; fi
}

# ---------------------------------------------------------------- reposo
DORMIDO=0; LATIDO=$SECONDS   # SECONDS sigue la hora del Mac: también avanza mientras duerme
latido() {   # se llama seguido durante una espera. Si el reloj saltó, el Mac durmió ese tiempo: se anota y no cuenta para los límites
  local paso=$((SECONDS - LATIDO))
  LATIDO=$SECONDS
  if (( paso >= SALTO )); then DORMIDO=$((DORMIDO + paso)); fi
}
despierto() {   # falso si el Mac duerme o solo despertó por un momento. Si no se puede saber, cuenta como despierto.
  local capaz tapa
  # Al despertar por un momento (DarkWake), macOS prende el procesador y la red, pero no la parte gráfica.
  capaz="$(pmset -g systemstate 2>/dev/null | sed -n 's/.*Capabilities are: *//p')"
  if [[ -n "$capaz" && "$capaz" != *Graphics* ]]; then return 1; fi
  # Con la tapa cerrada y sin otra pantalla vuelve a dormirse en segundos. Con una pantalla conectada, la tapa no lo duerme.
  tapa="$(ioreg -r -k AppleClamshellState -d 1 2>/dev/null)"
  if [[ "$tapa" == *'"AppleClamshellState" = Yes'* && "$tapa" == *'"AppleClamshellCausesSleep" = Yes'* ]]; then return 1; fi
  return 0
}

# ---------------------------------------------------------------- procesos
HIJO=""
matar_arbol() {
  local p
  for p in $(pgrep -P "$1" 2>/dev/null); do matar_arbol "$p"; done
  kill -TERM "$1" 2>/dev/null
}
con_limite() {   # con_limite SEGUNDOS comando...: lo corta si demora más y devuelve 124. El tiempo dormido no cuenta.
  local limite=$((SECONDS - DORMIDO + $1)) codigo vueltas=0
  LATIDO=$SECONDS
  shift
  "$@" &
  HIJO=$!
  while kill -0 "$HIJO" 2>/dev/null; do
    latido
    if (( SECONDS - DORMIDO >= limite )); then
      matar_arbol "$HIJO"; sleep 1; kill -KILL "$HIJO" 2>/dev/null
      wait "$HIJO" 2>/dev/null; HIJO=""
      return 124
    fi
    if (( vueltas++ < 40 )); then sleep 0.05; else sleep 0.5; fi
  done
  wait "$HIJO"; codigo=$?; HIJO=""
  latido
  return "$codigo"
}

# ---------------------------------------------------------------- git
sin_guardar() {   # archivos con cambios sin guardar que la actualización modifica o usa. No cuenta los que solo cambiaron de fecha.
  local archivo
  { git status --porcelain --untracked-files=no -- data web tests actualizar.sh automatico.sh docker-compose.yml requirements.txt
    git status --porcelain -- src; } | cut -c4- | while read -r archivo; do
    case "$archivo" in
      web/datos.js|web/estadisticas.js|web/planteles.js|web/jugadores.js) git diff --quiet -I"$FECHA_SOLA" HEAD -- "$archivo" && continue ;;
    esac
    echo "$archivo"
  done
}
restaurar() { git checkout --quiet HEAD -- "${GENERADOS[@]}" && olvidar en_curso indice; }
traer() {
  local i
  for (( i = 1; i <= INTENTOS_RED; i++ )); do
    con_limite 60 git -c maintenance.auto=false fetch --quiet origin main 9>&- && return 0
    (( i == INTENTOS_RED )) || { echo "Sin conexión con GitHub: intento de nuevo en $PAUSA_RED segundos ($i de $INTENTOS_RED)."; sleep "$PAUSA_RED"; }
  done
  return 1
}

# ---------------------------------------------------------------- Docker
pid_docker() { pgrep -f '/com\.docker\.backend( --.*)?$' 2>/dev/null | head -1 || true; }   # sin el || true, no encontrarlo parecería que Docker no abrió
docker_responde() { con_limite 20 docker info >/dev/null 2>&1 9>&-; }
abrir_docker() {
  if docker_responde; then echo "Docker ya estaba abierto: no lo toco."; return 0; fi
  echo "Docker estaba cerrado: lo abro sin mostrar ventanas."
  olvidar docker_solos
  echo "abriendo" > "$ESTADO/docker_abierto"
  open -g -j -a Docker --args --with-frontend=false 9>&- || return 1   # sin eso, Docker muestra su ventana aunque se abra con -g -j
  local limite=$((SECONDS - DORMIDO + 180)) pid
  until docker_responde; do
    (( SECONDS - DORMIDO < limite )) || return 1
    sleep 3; latido
  done
  pid="$(pid_docker)"
  if [[ -n "$pid" ]]; then echo "$pid" > "$ESTADO/docker_abierto"; fi
  anotar_solos || echo "⚠️  No pude anotar qué contenedores partieron solos: al terminar no voy a cerrar Docker."
}
anotar_solos() {   # los que partieron junto con Docker. Uno sin reinicio automático no parte solo: si está, lo abrió alguien.
  local antes="-" ahora i
  for (( i = 0; i < 8; i++ )); do   # hasta que la lista no cambie
    ahora="$(con_limite 20 docker ps --quiet --no-trunc 9>&-)" || return 1
    [[ "$ahora" != "$antes" ]] || break
    antes="$ahora"; sleep "$PAUSA_DOCKER"
  done
  : > "$ESTADO/docker_solos.nuevo"
  if [[ -n "$ahora" ]]; then   # shellcheck disable=SC2086
    con_limite 20 docker inspect -f '{{.Id}} {{.HostConfig.RestartPolicy.Name}}' $ahora 9>&- > "$ESTADO/docker_solos.todos" || return 1
    awk '$2 != "" && $2 != "no" { print $1 }' "$ESTADO/docker_solos.todos" > "$ESTADO/docker_solos.nuevo"
  fi
  mv "$ESTADO/docker_solos.nuevo" "$ESTADO/docker_solos"
  olvidar docker_solos.todos
  echo "Contenedores que partieron solos: $(wc -l < "$ESTADO/docker_solos" | tr -d ' ')."
}
docker_en_uso() {   # escribe "libre" o por qué no hay que cerrar Docker. Lo que no se puede comprobar cuenta como en uso.
  local codigo contenedores id nombre nuevos="" puertos conexiones usados
  [[ -f "$ESTADO/docker_solos" ]] || { echo "no sé qué contenedores partieron solos"; return; }
  # Se abrió sin interfaz: si ahora está, alguien abrió la ventana. Minimizada o en otro escritorio también cuenta.
  pgrep -f 'Docker Desktop\.app/Contents/MacOS/Docker Desktop' >/dev/null 2>&1; codigo=$?
  if (( codigo == 0 )); then echo "la ventana de Docker Desktop está abierta"; return; fi
  if (( codigo != 1 )); then echo "no pude revisar si su ventana está abierta"; return; fi
  contenedores="$(con_limite 30 docker ps --no-trunc --format '{{.ID}} {{.Names}}' 2>/dev/null 9>&-)" || { echo "no responde y no sé qué contenedores hay"; return; }
  [[ -n "$contenedores" ]] || { echo libre; return; }
  while read -r id nombre; do
    [[ "$nombre" == liga-db ]] || grep -qx -- "$id" "$ESTADO/docker_solos" || nuevos="$nuevos $nombre"
  done <<<"$contenedores"
  if [[ -n "$nuevos" ]]; then echo "hay contenedores nuevos:$nuevos"; return; fi
  # shellcheck disable=SC2046
  puertos="$(con_limite 30 docker inspect -f '{{range $p, $b := .NetworkSettings.Ports}}{{range $b}}{{.HostPort}}/{{$p}} {{end}}{{end}}' $(cut -d' ' -f1 <<<"$contenedores") 2>/dev/null 9>&-)" ||
    { echo "no pude revisar los puertos de los contenedores"; return; }
  if grep -q '/udp' <<<"$puertos"; then echo "hay un puerto UDP, y no se puede saber si alguien lo usa"; return; fi
  conexiones="$(con_limite 20 netstat -anp tcp 2>/dev/null 9>&-)" && [[ -n "$conexiones" ]] || { echo "no pude revisar las conexiones"; return; }
  # El lado de Docker de cada conexión: la dirección local termina en el puerto publicado.
  usados="$(awk -v puertos="$(tr ' ' '\n' <<<"$puertos" | cut -d/ -f1 | una_linea)" '
    BEGIN { n = split(puertos, lista, " "); for (i = 1; i <= n; i++) publicado[lista[i]] = 1 }
    $6 == "ESTABLISHED" { p = $4; sub(/.*[.:]/, "", p); if (p in publicado && !(p in visto)) { visto[p] = 1; print p } }' <<<"$conexiones" | una_linea)"
  if [[ -n "$usados" ]]; then echo "hay alguien conectado al puerto $usados"; else echo libre; fi
}
cerrar_docker() {   # solo si lo abrió esta actualización (o una anterior que se cortó) y nadie más lo usa
  [[ -f "$ESTADO/docker_abierto" ]] || return 0
  local suyo uso
  suyo="$(leer_dato docker_abierto)"
  olvidar docker_abierto
  if [[ "$suyo" != "abriendo" && "$suyo" != "$(pid_docker)" ]]; then return 0; fi   # ya es otro Docker
  uso="$(docker_en_uso)"
  if [[ "$uso" != libre ]]; then
    echo "No cierro Docker: ${uso:-no pude comprobar si alguien lo usa}."
    # Se abrió sin interfaz, y así un clic en Docker no muestra nada. Si queda abierto, tiene que poder usarse.
    open -g -j "docker-desktop://dashboard/open" 9>&- || true
  elif con_limite 120 docker desktop stop 9>&-; then
    echo "Cerré Docker."
  else
    echo "⚠️  No pude cerrar Docker."
  fi
  olvidar docker_solos
}

# ---------------------------------------------------------------- una corrida
PROBAR=""; MOTIVO=""; EMPEZO=0; REGISTRO=""; TOCO=0
CAUSA=""      # por qué falló: reposo, conexion, rechazo (de ESPN), corte u otra. Solo las dos primeras se reintentan.
REINTENTO=0   # 1 si esta corrida es un reintento
HECHOS=0      # reintentos que ya le pidieron algo a ESPN desde la última corrida programada
anotar() {   # $1: resultado; $2: motivo
  printf 'inicio=%s\nfin=%s\nresultado=%s\ncausa=%s\ndormido=%s\nmotivo=%s\nregistro=%s\n' \
    "$EMPEZO" "$(date +%s)" "$1" "$CAUSA" "$DORMIDO" "$2" "$REGISTRO" > "$ESTADO/ultima_${PROBAR:-corrida}"
  if [[ "$1" == "falló" && -z "$PROBAR" ]]; then cp "$ESTADO/ultima_corrida" "$ESTADO/ultima_falla"; fi
}
dato() { sed -n "s/^$2=//p" "$ESTADO/$1" 2>/dev/null | head -1; }
detener() { MOTIVO="$1"; CAUSA="${2:-otra}"; exit 1; }

# ---------------------------------------------------------------- reintentos
bloqueada() { [[ -f "$ESTADO/bloqueo" ]]; }   # ESPN rechazó la conexión: nada automático le pide algo hasta que alguien corra instalar
avisar_bloqueo() {   # una sola vez por bloqueo, aunque la corrida que lo encontró no haya alcanzado a avisar
  if [[ -f "$ESTADO/bloqueo_avisado" ]]; then return 0; fi
  touch "$ESTADO/bloqueo_avisado"
  avisar "ESPN rechazó la conexión: la actualización automática quedó detenida. Para reanudarla: ./automatico.sh instalar"
}
dejar_pendiente() {   # dejar_pendiente CAUSA SEGUNDOS: el agente de reintentos la corre cuando pase la espera, el Mac esté despierto y haya internet
  printf 'causa=%s\nhechos=%s\ndesde=%s\n' "$1" "$HECHOS" "$(( $(date +%s) + $2 ))" > "$ESTADO/pendiente.nuevo" &&
    mv "$ESTADO/pendiente.nuevo" "$ESTADO/pendiente"
}
agotado() { (( $(dato pendiente hechos) >= REINTENTOS )); }
primer_dia() {   # verdadero una sola vez por racha: cuando ya pasó más de un día desde la última actualización buena
  local desde; desde="$(referencia)"
  (( $(date +%s) - desde > 24 * HORA )) && [[ "$(leer_dato aviso_dia)" != "$desde" ]] || return 1
  echo "$desde" > "$ESTADO/aviso_dia"
}
avisar_primer_dia() { if primer_dia; then avisar "Más de un día sin una actualización buena. $1"; fi; }
toca_reintentar() {   # lo mira el agente cada REVISAR segundos. No deja registro ni le pide nada a ESPN.
  (( EMPEZO >= $(dato pendiente desde) )) || return 1
  despierto || return 1
  if agotado; then avisar_primer_dia "Ya no reintento: queda la próxima hora programada."; return 1; fi
  if ! con_limite 20 git ls-remote --exit-code origin refs/heads/main >/dev/null 2>&1 </dev/null; then
    # La segunda vez seguida: recién abierto el Mac, el wifi demora en volver.
    if [[ -f "$ESTADO/sin_internet" ]]; then avisar_primer_dia "No hay conexión con GitHub: apenas vuelva, se actualiza sola."; else touch "$ESTADO/sin_internet"; fi
    return 1
  fi
  olvidar sin_internet
}

contar_partes() {   # las partes menores que fallaron, para el aviso: "planteles (3 corridas seguidas), córners"
  local parte veces texto=""
  [[ -f "$ESTADO/partes" ]] || return 0   # se detuvo antes de saberlo: la cuenta queda igual
  : > "$ESTADO/fallas.nuevo"
  while read -r parte; do
    veces="$(awk -v p="$parte" '$2 == p { print $1 }' "$ESTADO/fallas" 2>/dev/null)"; veces=$((${veces:-0} + 1))
    echo "$veces $parte" >> "$ESTADO/fallas.nuevo"
    texto="$texto, $parte"
    if (( veces >= SEGUIDAS )); then texto="$texto ($veces corridas seguidas)"; fi
  done < "$ESTADO/partes"
  if [[ -n "$PROBAR" ]]; then olvidar fallas.nuevo; else mv "$ESTADO/fallas.nuevo" "$ESTADO/fallas"; fi
  olvidar partes
  echo "${texto#, }"
}

terminar() {   # pase lo que pase: deja los archivos como estaban, cierra Docker si lo abrió, anota y avisa
  local codigo=$? partes
  trap - EXIT; trap '' TERM INT HUP
  if [[ -n "$HIJO" ]]; then matar_arbol "$HIJO"; wait "$HIJO" 2>/dev/null; HIJO=""; fi
  # Si publicó, ya están en el commit; si no, vuelven a lo anterior. También los que solo cambiaron de fecha.
  if (( TOCO )) && ! restaurar; then codigo=1; MOTIVO="${MOTIVO:-No pude dejar los archivos como estaban.}"; fi
  cerrar_docker
  partes="$(contar_partes)"
  if (( DORMIDO )); then echo; echo "El Mac durmió unos $(( (DORMIDO + 59) / 60 )) minutos durante la corrida."; fi
  if (( codigo == 0 )); then
    CAUSA=""
    [[ -n "$PROBAR" ]] || olvidar pendiente sin_internet
    echo; echo "✅ Terminó bien en $(( $(date +%s) - EMPEZO )) segundos."
    if [[ -n "$partes" ]]; then echo "⚠️  Pero falló: $partes. Queda lo anterior de esa parte."; fi
    anotar bien "$partes"
    if [[ -n "$partes" ]]; then avisar "${PROBAR:+Prueba. }Resultados y predicciones al día, pero falló: $partes."
    elif [[ -n "$PROBAR" ]]; then avisar "Prueba terminada: todo bien. Así se ve un aviso."; fi
    exit 0
  fi
  if [[ -s "$ESTADO/motivo" && -z "$MOTIVO" ]]; then MOTIVO="$(una_linea < "$ESTADO/motivo")"; fi
  MOTIVO="${MOTIVO:-Falló inesperadamente. Mira el registro.}"
  CAUSA="${CAUSA:-$(leer_dato causa)}"; CAUSA="${CAUSA:-otra}"
  if (( DORMIDO )) && [[ "$CAUSA" != rechazo && "$CAUSA" != corte ]]; then CAUSA=reposo; fi   # despierto puede salir bien: se reintenta
  echo; echo "❌ No se actualizó: $MOTIVO"
  anotar "falló" "$MOTIVO"
  if bloqueada; then
    olvidar pendiente sin_internet
    avisar_bloqueo
    exit "$codigo"
  fi
  if [[ -n "$PROBAR" ]]; then avisar "$MOTIVO"; exit "$codigo"; fi
  case "$CAUSA" in
    corte) avisar "$MOTIVO" ;;   # se apaga el Mac o alguien la detuvo: un reintento que ya estaba pendiente sigue pendiente
    reposo|conexion)
      dejar_pendiente "$CAUSA" "${ESPERAS[HECHOS]:-0}"
      if agotado; then echo "Ya van $REINTENTOS reintentos: espero a la próxima hora programada."; avisar_primer_dia "$MOTIVO"
      else echo "La reintento en $(( ESPERAS[HECHOS] / 60 )) minutos o cuando el Mac esté despierto y con internet."; avisar_primer_dia "$MOTIVO La reintento sola."; fi ;;
    *) olvidar pendiente
      if primer_dia; then MOTIVO="Más de un día sin una actualización buena. $MOTIVO"; fi
      avisar "$MOTIVO" ;;
  esac
  exit "$codigo"
}

correr() {
  local al_iniciar=0 pendientes atras adelante subido codigo
  case "${1:-}" in --inicio) al_iniciar=1 ;; --probar) PROBAR=prueba ;; --reintento) REINTENTO=1; [[ -f "$ESTADO/pendiente" ]] || bloqueada || return 0 ;; esac
  export PATH="$RUTA" GIT_TERMINAL_PROMPT=0 GIT_OPTIONAL_LOCKS=0
  EMPEZO="$(date +%s)"
  if bloqueada; then avisar_bloqueo; return 0; fi   # antes que todo lo demás: a la hora programada, al iniciar sesión, en un reintento o en una prueba
  if (( al_iniciar && EMPEZO - $(referencia) <= 8 * HORA )); then return 0; fi
  mkdir -p "$ESTADO"
  if (( REINTENTO )); then
    toca_reintentar || return 0
    DORMIDO=0
  elif [[ -z "$PROBAR" ]] && ! despierto; then
    dejar_pendiente reposo 0   # launchd partió porque el Mac despertó por un momento, y se va a dormir a la mitad
    return 0
  fi

  REGISTRO="$REGISTROS/$(date +%Y-%m-%d_%H%M%S)_$$.log"
  exec >>"$REGISTRO" 2>&1 </dev/null
  echo "Actualización automática, $(date '+%Y-%m-%d %H:%M:%S %z')${1:+ ($1)}"
  find "${REGISTROS:?}" -maxdepth 1 -name '*.log' -mtime +30 -delete

  if [[ ! -x "$PYTHON" ]]; then MOTIVO="No encontré el entorno virtual (venv/)."; olvidar pendiente; echo "❌ $MOTIVO"; anotar "falló" "$MOTIVO"; avisar "$MOTIVO"; return 1; fi
  exec 9<"$RAIZ"
  "$PYTHON" "$RAIZ/src/candado.py" 0; codigo=$?
  if (( codigo == 75 )); then echo "Ya hay otra actualización corriendo: no hago nada."; return 0; fi
  if (( codigo )); then MOTIVO="No pude tomar el candado. Mira el registro."; olvidar pendiente; echo "❌ $MOTIVO"; anotar "falló" "$MOTIVO"; avisar "$MOTIVO"; return 1; fi

  if bloqueada; then echo "ESPN acaba de rechazar la conexión en otra corrida: no hago nada."; return 0; fi
  if (( REINTENTO )); then
    [[ -f "$ESTADO/pendiente" ]] || { echo "Otra corrida ya lo resolvió: no hago nada."; return 0; }
    HECHOS="$(dato pendiente hechos)"
    echo "Es un reintento: la anterior falló por $(nombre_causa "$(dato pendiente causa)")."
  fi

  olvidar motivo causa partes partes.nuevo
  trap terminar EXIT
  trap 'MOTIVO="Se cortó antes de terminar."; CAUSA=corte; exit 143' TERM INT HUP
  anotar corriendo ""
  if command -v caffeinate >/dev/null; then caffeinate -i -w $$ 9>&- & fi   # que el Mac no se duerma a la mitad. Con la tapa cerrada se duerme igual

  # ---- comprobaciones: mientras no pasen todas, solo se ordena lo que dejó una corrida cortada
  [[ "$(git symbolic-ref --quiet --short HEAD)" == main ]] || detener "La carpeta no está en la rama main."
  if [[ -f "$ESTADO/en_curso" ]]; then
    echo "La corrida anterior se cortó: dejo como estaban los archivos que alcanzó a generar."
    restaurar || detener "No pude ordenar lo que dejó una corrida cortada."
  fi
  pendientes="$(sin_guardar | una_linea)"
  [[ -z "$pendientes" ]] || detener "Hay cambios sin guardar: $pendientes"
  traer || detener "No pude conectarme a GitHub. ¿Hay internet?" conexion
  subido="$(leer_dato publicando)"
  if [[ -n "$subido" && "$(git rev-parse origin/main)" == "$subido" && "$(git rev-parse HEAD)" == "$(git rev-parse "$subido^")" ]]; then
    echo "La corrida anterior alcanzó a publicar antes de cortarse: pongo main al día."
    git merge --quiet --ff-only origin/main || detener "No pude poner main al día: corre git pull."
  fi
  olvidar publicando
  adelante="$(git rev-list --count origin/main..HEAD)"; atras="$(git rev-list --count HEAD..origin/main)"
  if (( adelante )); then detener "main tiene $adelante commit(s) sin publicar."; fi
  if (( atras )); then detener "main está atrasada en $atras commit(s): corre git pull."; fi

  # ---- desde aquí sí
  abrir_docker || detener "Docker no abrió en 3 minutos."
  git rev-parse HEAD > "$ESTADO/en_curso"; TOCO=1
  if (( REINTENTO )); then   # se cuenta antes de pedirle nada a ESPN: aunque se corte la luz, no se reintenta más de la cuenta
    HECHOS=$((HECHOS + 1))
    dejar_pendiente "$(dato pendiente causa)" "${ESPERAS[HECHOS]:-0}"
  fi
  export LIGA_AUTOMATICA=1 LIGA_CANDADO=tomado LIGA_PROBAR="$PROBAR" LIGA_ESTADO="$ESTADO" LIGA_MOTIVO="$ESTADO/motivo"
  LIGA_BASE="$(git rev-parse HEAD)"; export LIGA_BASE
  con_limite "$LIMITE" ./actualizar.sh --push; codigo=$?
  if (( codigo == 124 )); then detener "Demoró más de $((LIMITE / 60)) minutos y la corté."; fi
  exit "$codigo"
}

# ---------------------------------------------------------------- launchd
dominio() { echo "gui/$(id -u)"; }
cargado() { launchctl print "$(dominio)/$1" >/dev/null 2>&1; }
descargar_agente() {
  local i
  cargado "$1" || return 0
  launchctl bootout "$(dominio)/$1" 2>/dev/null
  for (( i = 0; i < 90; i++ )); do cargado "$1" || return 0; sleep 1; done
  echo "launchd no soltó $1." >&2; return 1
}
escribir_plist() {   # escribir_plist ARCHIVO NOMBRE horario|inicio|reintento|probar
  "$PYTHON" - "$1" "$2" "$3" "$RAIZ" "$REVISAR" <<'PY'
import plistlib, sys
archivo, nombre, tipo, raiz, revisar = sys.argv[1:]
orden = {"horario": [], "inicio": ["--inicio"], "reintento": ["--reintento"], "probar": ["--probar"]}[tipo]
d = {"Label": nombre, "ProgramArguments": ["/bin/bash", f"{raiz}/automatico.sh", "correr", *orden], "WorkingDirectory": raiz,
     "StandardErrorPath": f"{raiz}/registros/estado/launchd.txt",   # solo si ni siquiera alcanza a abrir su registro
     "ProcessType": "Background", "Nice": 10, "LowPriorityIO": True, "ExitTimeOut": 60}
d |= {"horario": {"StartCalendarInterval": [{"Hour": 10, "Minute": 0}, {"Hour": 23, "Minute": 30}]},
      "reintento": {"StartInterval": int(revisar)}}.get(tipo, {"RunAtLoad": True})
with open(archivo, "wb") as f:
    plistlib.dump(d, f)
PY
}
necesario() {
  local falta="" c
  [[ "$(uname)" == Darwin ]] || { echo "launchd solo existe en macOS." >&2; return 1; }
  [[ -x "$PYTHON" ]] || falta="venv/ "
  for c in docker git gh; do PATH="$RUTA" command -v "$c" >/dev/null || falta="$falta$c "; done
  [[ -z "$falta" ]] || { echo "Falta: $falta" >&2; return 1; }
  if [[ "$(date +%z)" != "$(TZ=America/Santiago date +%z)" ]]; then
    echo "⚠️  Este Mac no está en la hora de Chile: launchd usa la hora del Mac, así que correrá a las 10:00 y 23:30 de $(date +%Z)."
  fi
}

instalar() {
  necesario || return 1
  mkdir -p "$ESTADO" "$AGENTES"
  [[ -f "$ESTADO/instalado" ]] || date +%s > "$ESTADO/instalado"
  local tipo nombre
  for tipo in horario inicio reintento; do
    nombre="$NOMBRE"; [[ $tipo == horario ]] || nombre="$NOMBRE.$tipo"
    descargar_agente "$nombre" || return 1
    escribir_plist "$AGENTES/$nombre.plist" "$nombre" "$tipo" || return 1
    launchctl bootstrap "$(dominio)" "$AGENTES/$nombre.plist" || { echo "launchd no aceptó $nombre." >&2; return 1; }
  done
  olvidar pausado
  if bloqueada; then   # al final: si algo de lo anterior falla, sigue detenida
    echo "Reanudada: estaba detenida por rechazo de ESPN desde $(fecha "$(leer_dato bloqueo)" '%Y-%m-%d %H:%M'). Si vuelve a rechazar, se detiene de nuevo."
    olvidar bloqueo bloqueo_avisado
  fi
  echo "Listo: corre todos los días a las 10:00 y 23:30, y se reintenta sola si el Mac dormía o no había conexión."
  [[ "$(git symbolic-ref --quiet --short HEAD)" == main ]] || echo "⚠️  Ahora no estás en main: mientras sea así, no va a actualizar."
  echo "Pruébalo sin publicar con: ./automatico.sh probar"
}

sacar_agentes() {
  local nombre
  for nombre in "$NOMBRE" "$NOMBRE.inicio" "$NOMBRE.reintento" "$NOMBRE.prueba"; do
    descargar_agente "$nombre" || return 1
    rm -f "${AGENTES:?}/${nombre:?}.plist"
  done
}
pausar() {
  sacar_agentes || return 1
  if [[ -d "$ESTADO" ]]; then date +%s > "$ESTADO/pausado"; olvidar pendiente sin_internet; fi
  echo "En pausa. Para reanudar: ./automatico.sh instalar"
}
quitar() {
  sacar_agentes || return 1
  if [[ -d "$REGISTROS" ]]; then
    exec 9<"$RAIZ"
    "$PYTHON" "$RAIZ/src/candado.py" 120 || { echo "Hay una actualización corriendo. Espera a que termine y vuelve a correr ./automatico.sh quitar" >&2; return 1; }
    if [[ -f "$ESTADO/en_curso" && "$(git symbolic-ref --quiet --short HEAD)" == main ]]; then restaurar; fi
    rm -rf "${RAIZ:?}/registros"
  fi
  echo "Quitado: no queda nada programado ni registros."
}

probar() {
  if bloqueada; then echo "Detenida por rechazo de ESPN: no le pido nada. Para reanudar: ./automatico.sh instalar" >&2; return 1; fi
  necesario || return 1
  local nombre="$NOMBRE.prueba" plist="$ESTADO/prueba.plist" visto=0 registro="" total
  descargar_agente "$nombre" || return 1
  mkdir -p "$ESTADO"; olvidar ultima_prueba
  escribir_plist "$plist" "$nombre" probar || return 1
  trap 'descargar_agente "$NOMBRE.prueba"; olvidar prueba.plist; exit 130' INT TERM
  echo "Corrida de prueba con launchd: hace todo menos publicar."
  launchctl bootstrap "$(dominio)" "$plist" || { olvidar prueba.plist; return 1; }
  while launchctl print "$(dominio)/$nombre" 2>/dev/null | grep -q 'last exit code = (never exited)'; do   # al arrancar todavía no dice "running"
    registro="$(dato ultima_prueba registro)"
    if [[ -n "$registro" ]]; then
      total="$(wc -l < "$registro")"
      if (( total > visto )); then sed -n "$((visto + 1)),$((total))p" "$registro"; visto=$total; fi
    fi
    sleep 0.5
  done
  registro="$(dato ultima_prueba registro)"
  if [[ -n "$registro" ]]; then tail -n "+$((visto + 1))" "$registro"; else echo "No alcanzó a empezar: puede haber otra actualización corriendo."; fi
  descargar_agente "$nombre"; olvidar prueba.plist; trap - INT TERM
  [[ "$(dato ultima_prueba resultado)" == bien ]]
}

nombre_causa() {
  case "$1" in
    reposo) echo "reposo del Mac" ;;
    conexion) echo "falta de conexión" ;;
    rechazo) echo "rechazo de ESPN" ;;
    corte) echo "corte" ;;
    *) echo "otra causa" ;;
  esac
}
estado_falla() {
  local archivo=ultima_falla causa dormido
  if [[ ! -f "$ESTADO/$archivo" && "$(dato ultima_corrida resultado)" == "falló" ]]; then archivo=ultima_corrida; fi   # de antes de que se anotara aparte
  if [[ ! -f "$ESTADO/$archivo" || -z "$(dato "$archivo" inicio)" || "$(dato "$archivo" resultado)" != "falló" ]]; then echo "Última falla:     ninguna anotada"; return; fi
  causa="$(dato "$archivo" causa)"; dormido="$(dato "$archivo" dormido)"
  echo "Última falla:     $(fecha "$(dato "$archivo" inicio)" '%Y-%m-%d %H:%M')${causa:+, por $(nombre_causa "$causa")}: $(dato "$archivo" motivo)"
  if (( ${dormido:-0} )); then echo "                  (el Mac durmió unos $(( (dormido + 59) / 60 )) minutos durante la corrida)"; fi
}
estado_reintento() {
  local desde ahora cuando
  if [[ ! -f "$ESTADO/pendiente" ]]; then echo "Reintento:        ninguno pendiente"; return; fi
  if agotado; then echo "Reintento:        no quedan, fallaron los $REINTENTOS: espera a la próxima hora programada"; return; fi
  desde="$(dato pendiente desde)"; ahora="$(date +%s)"; cuando="apenas"
  if (( desde > ahora )); then cuando="desde las $(fecha "$desde" '%H:%M'), cuando"; fi
  echo "Reintento:        pendiente por $(nombre_causa "$(dato pendiente causa)") ($(( $(dato pendiente hechos) + 1 )) de $REINTENTOS), $cuando el Mac esté despierto y con internet"
}

estado() {
  local inicio fin resultado motivo buena hhmm
  if bloqueada; then
    echo "⛔ DETENIDA por rechazo de ESPN desde $(fecha "$(leer_dato bloqueo)" '%Y-%m-%d %H:%M'). No le pide nada hasta que la reanudes."
    echo "   Para reanudar:  ./automatico.sh instalar"
  fi
  if cargado "$NOMBRE"; then
    echo "Programado:       sí, a las 10:00 y 23:30"
    cargado "$NOMBRE.reintento" || echo "⚠️  Falta el agente de reintentos: corre ./automatico.sh instalar"
  elif [[ -f "$ESTADO/pausado" ]]; then echo "Programado:       no, en pausa desde $(fecha "$(leer_dato pausado)" '%Y-%m-%d %H:%M')"
  else echo "Programado:       no está instalado"; fi
  inicio="$(dato ultima_corrida inicio)"; fin="$(dato ultima_corrida fin)"; resultado="$(dato ultima_corrida resultado)"; motivo="$(dato ultima_corrida motivo)"
  if [[ -z "$inicio" ]]; then echo "Última corrida:   todavía ninguna"
  else
    echo "Última corrida:   $(fecha "$inicio" '%Y-%m-%d %H:%M')"
    case "$resultado" in
      bien) echo "Resultado:        ✅ bien, en $((fin - inicio)) segundos${motivo:+, pero falló: $motivo}" ;;
      corriendo) echo "Resultado:        no ha terminado (está corriendo o se cortó)" ;;
      *) echo "Resultado:        ❌ $motivo" ;;
    esac
    echo "Registro:         $(dato ultima_corrida registro)"
  fi
  buena="$(leer_dato ultima_buena)"
  echo "Última buena:     $(if [[ -n "$buena" ]]; then fecha "$buena" '%Y-%m-%d %H:%M'; else echo "todavía ninguna"; fi)"
  estado_falla
  estado_reintento
  awk -v n="$SEGUIDAS" '$1 >= n { print "⚠️  " $2 " falla hace " $1 " corridas seguidas" }' "$ESTADO/fallas" 2>/dev/null
  if bloqueada; then echo "Próxima:          ninguna, mientras siga detenida"
  elif cargado "$NOMBRE"; then
    hhmm=$((10#$(date +%H%M)))
    if (( hhmm < 1000 )); then echo "Próxima:          hoy a las 10:00"
    elif (( hhmm < 2330 )); then echo "Próxima:          hoy a las 23:30"
    else echo "Próxima:          mañana a las 10:00"; fi
    echo "                  (si el Mac está dormido a esa hora, al despertar)"
  fi
}

principal() {
  case "${1:-}" in
    instalar|estado|probar|pausar|quitar) "$1" ;;
    correr) correr "${2:-}" ;;   # lo llama launchd
    *) sed -n '2,11p' "$RAIZ/automatico.sh" | sed 's/^# \{0,1\}//'; [[ "${1:-}" =~ ^(-h|--help)?$ ]] || return 2 ;;
  esac
}
principal "$@"; exit   # todo está leído antes de empezar: el archivo puede cambiar mientras corre
