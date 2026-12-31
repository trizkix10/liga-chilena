#!/usr/bin/env bash
# Actualiza los datos de la liga: levanta PostgreSQL (Docker), descarga de ESPN los partidos y los
# goles del torneo en curso, guarda las predicciones nuevas (partidos, córners y amarillas) y regenera web/datos.js, web/fichajes.js y web/rumores.js.
# También trae las estadísticas y los planteles y regenera web/estadisticas.js, web/planteles.js y web/jugadores.js; si eso falla, sigue.
#
# Uso:
#   ./actualizar.sh          # actualiza y muestra un resumen
#   ./actualizar.sh --push   # además, si cambiaron los datos (página, predicciones, fichajes, rumores o planteles), commit de esos archivos y git push
#
# Solo corre una a la vez: si hay otra, espera a que termine. automatico.sh la corre con LIGA_AUTOMATICA=1, que es más estricta:
# no toca fichajes, rumores ni avisos, corre las pruebas antes de publicar y anota qué partes menores fallaron, para avisarlo.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$RAIZ"

PUSH=0
for arg in "$@"; do
  case "$arg" in
    --push) PUSH=1 ;;
    -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Opción desconocida: $arg. Usa ./actualizar.sh o ./actualizar.sh --push" >&2; exit 2 ;;
  esac
done

AUTOMATICA="${LIGA_AUTOMATICA:-0}"

CAUSA=otra   # rechazo o conexion: automatico.sh reintenta solo por conexión (o si el Mac se durmió) y nunca tras un rechazo
fallar() {   # con LIGA_MOTIVO, deja además la primera línea en ese archivo: es lo que dice la notificación
  echo; echo "❌ $*" >&2
  if [[ -n "${LIGA_MOTIVO:-}" ]]; then
    printf '%s\n' "$*" | head -1 | sed 's/ (detalle arriba)//' > "$LIGA_MOTIVO"
    echo "$CAUSA" > "$LIGA_ESTADO/causa"
  fi
  exit 1
}
revisar_espn() {   # revisar_espn CÓDIGO: los códigos de espn.error_conexion. Un rechazo detiene todo, también en las partes menores: no se le pide nada más.
  case "$1" in
    6) CAUSA=rechazo
      if [[ -d registros/estado ]]; then   # la marca que detiene a la automática, también si esta corrida es a mano. Solo la saca ./automatico.sh instalar
        [[ -f registros/estado/bloqueo ]] || date +%s > registros/estado/bloqueo
        echo "La actualización automática queda detenida. Para reanudarla: ./automatico.sh instalar"
      fi
      fallar "ESPN rechazó la conexión (401, 403 o 429): me detuve y no voy a insistir (detalle arriba)." ;;
    7) CAUSA=conexion ;;
  esac
}
parte_fallo() {   # parte_fallo PARTE [archivo...]: en la automática lo anota y deja el archivo como estaba. No detiene nada.
  if (( AUTOMATICA )); then
    grep -qxs -- "$1" "$LIGA_ESTADO/partes.nuevo" || echo "$1" >> "$LIGA_ESTADO/partes.nuevo"
    if (( $# > 1 )); then git checkout --quiet HEAD -- "${@:2}"; fi
  fi
}
paso() { echo; echo "▶ $*"; }

# Los archivos de la página llevan la fecha en que se generaron, sola en su línea. Si no cambió nada más, no hay nada que publicar.
FECHA_SOLA='^ *"(generado|actualizado)": "[0-9]{4}-[0-9]{2}-[0-9]{2}",?$'   # la misma que en automatico.sh
CON_FECHA=(web/datos.js web/estadisticas.js web/planteles.js web/jugadores.js)
sin_novedades() { git diff --quiet -I"$FECHA_SOLA" HEAD -- "$1"; }   # igual que en el último commit, o solo cambió la fecha
restaurar_fechas() {   # deja como en el último commit los que solo cambiaron de fecha. Uno con cualquier otro cambio, también preparado con git add, no se toca.
  local archivo
  for archivo in "${CON_FECHA[@]}"; do
    [[ -n "$(git ls-files -- "$archivo")" ]] || continue
    git diff --quiet HEAD -- "$archivo" && git diff --quiet --cached HEAD -- "$archivo" && continue
    if sin_novedades "$archivo" && git diff --quiet --cached -I"$FECHA_SOLA" HEAD -- "$archivo"; then git checkout --quiet HEAD -- "$archivo"; fi
  done
}
trap 'echo "❌ Falló inesperadamente en la línea $LINENO: $BASH_COMMAND" >&2' ERR

export PYTHONUNBUFFERED=1

# ---------------------------------------------------------------- entorno virtual
[[ -f venv/bin/activate ]] || fallar "No encontré el entorno virtual (venv/). Créalo con:
   python3 -m venv venv && venv/bin/pip install -r requirements.txt"
set +u   # el script de activación usa variables que pueden no existir
# shellcheck disable=SC1091
source venv/bin/activate
set -u

# ---------------------------------------------------------------- una a la vez
# El candado es de la carpeta (descriptor 9) y se suelta solo al terminar, aunque el script se corte. automatico.sh ya lo trae tomado.
if [[ "${LIGA_CANDADO:-}" != "tomado" ]]; then
  exec 9<"$RAIZ"
  python src/candado.py 2100 || fallar "Hay otra actualización corriendo hace más de 35 minutos. Revisa: ./automatico.sh estado"
fi

# ---------------------------------------------------------------- Docker y base de datos
paso "Docker"
command -v docker >/dev/null || fallar "No encontré el comando docker. Instala Docker Desktop."
if ! docker info >/dev/null 2>&1; then
  echo "Docker Desktop no está abierto: lo abro y espero hasta 90 segundos..."
  open -a Docker 2>/dev/null 9>&- || fallar "No pude abrir Docker Desktop (open -a Docker). ¿Está instalado?"
  espera=0
  until docker info >/dev/null 2>&1; do
    if (( espera >= 90 )); then
      fallar "Docker no respondió en 90 segundos. Abre Docker Desktop a mano y vuelve a correr ./actualizar.sh"
    fi
    sleep 3
    espera=$((espera + 3))
  done
fi
echo "Docker responde."

paso "Base de datos (docker compose up -d)"
docker compose up -d 9>&- || fallar "docker compose up -d falló. Revisa que .env tenga POSTGRES_USER, POSTGRES_PASSWORD y POSTGRES_DB."
espera=0
until [[ "$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' liga-db 2>/dev/null || true)" == "healthy" ]]; do
  if (( espera >= 60 )); then
    fallar "La base liga-db no quedó lista (healthy) en 60 segundos. Revisa: docker logs liga-db"
  fi
  sleep 2
  espera=$((espera + 2))
done
echo "liga-db está healthy."

# ---------------------------------------------------------------- consultas para el resumen
consultar() {   # $1 = qué: "jugados" o "ultimo"
  python - "$1" $TORNEOS <<'PY'
import sys
sys.path.insert(0, "src")
import pandas as pd
from db import leer
from nombres import canonico

que, torneos = sys.argv[1], [int(t) for t in sys.argv[2:]]
if que == "jugados":
    print(sum(leer("SELECT COUNT(*) AS n FROM partidos WHERE temporada = :t AND estado IN ('FT', 'AET', 'PEN', 'AWD', 'WO')", t=t)["n"].iloc[0]
              for t in torneos))
else:
    p = leer("SELECT fecha, local, visita, gl, gv FROM partidos WHERE estado IN ('FT', 'AET', 'PEN', 'AWD', 'WO') ORDER BY fecha DESC, id LIMIT 1")
    if p.empty:
        print("ninguno")
    else:
        f = p.iloc[0]
        dia = pd.to_datetime(f["fecha"], utc=True, format="mixed").tz_convert("America/Santiago").strftime("%Y-%m-%d")
        print(f"{dia} · {canonico(f['local'])} {int(f['gl'])}-{int(f['gv'])} {canonico(f['visita'])}")
PY
}
huella() {   # contenido de web/datos.js sin la línea "generado" (la fecha cambia en cada ejecución)
  if [[ -f web/datos.js ]]; then grep -v '"generado"' web/datos.js | shasum | cut -d' ' -f1; else echo "ninguno"; fi
}

# Año del torneo en curso (no el de hoy: un torneo puede terminar al año siguiente). Si ya no le quedan
# partidos, incluye también el siguiente, por si ESPN ya lo publicó.
TORNEOS="$(python src/espn.py torneos)" || fallar "No pude leer la base de datos (detalle arriba)."

JUGADOS_ANTES="$(consultar jugados)" || fallar "No pude leer la base de datos (detalle arriba)."
HUELLA_ANTES="$(huella)"

# ---------------------------------------------------------------- descargas y exportación
# $TORNEOS va sin comillas a propósito: pueden ser dos años.
paso "Partidos $TORNEOS desde ESPN"
python src/espn.py descargar $TORNEOS || {
  codigo=$?
  revisar_espn "$codigo"
  case "$codigo" in
    3) fallar "ESPN respondió vacío o con muchos menos partidos que antes: conservo los guardados (detalle arriba)." ;;
    4) fallar "ESPN trajo un equipo desconocido: conservo lo guardado. Revisa src/nombres.py (detalle arriba)." ;;
  esac
  fallar "Falló la descarga de partidos desde ESPN (detalle arriba)."
}

paso "Registro de predicciones (solo partidos que no han empezado)"
python src/predicciones.py registrar || fallar "src/predicciones.py falló (detalle arriba)."

paso "Goles $TORNEOS desde ESPN (solo los partidos que faltan)"
GOLES="al día"
python src/espn.py goles $TORNEOS || {
  codigo=$?
  revisar_espn "$codigo"
  [[ "$codigo" == 5 ]] || fallar "Falló la descarga de goles desde ESPN (detalle arriba)."
  parte_fallo "goles"
  GOLES="hay partidos por revisar (detalle arriba)"
}

# Lo que sigue es extra: si ESPN no lo trae o falla, avisa y continúa. Lo que falte se pide la próxima vez.
paso "Estadísticas $TORNEOS desde ESPN (solo los partidos que faltan)"
ESTADISTICAS="al día"
python src/estadisticas.py actualizar $TORNEOS || {
  revisar_espn $?
  CAUSA=otra   # sin conexión en una parte menor: se sigue, y no es la causa de lo que falle después
  parte_fallo "estadísticas"
  ESTADISTICAS="incompletas: se piden de nuevo la próxima vez (detalle arriba)"
  echo "⚠️  Sigo sin las estadísticas que faltan."
}

# Va después de las estadísticas, para usar lo último, y con las mismas reglas: solo partidos que no han empezado.
paso "Registro de córners y amarillas (solo partidos que no han empezado)"
CONTEOS="al día"
if ! python src/registro_conteos.py registrar; then
  parte_fallo "córners" data/predicciones_conteos.csv
  CONTEOS="NO se registraron (detalle arriba)"
  echo "⚠️  Sigo sin registrar córners ni amarillas."
fi

paso "Planteles desde ESPN (si tienen más de un día)"
PLANTELES="al día"
python src/planteles.py descargar || {
  revisar_espn $?
  CAUSA=otra
  parte_fallo "planteles"
  PLANTELES="incompletos: queda el último de cada equipo (detalle arriba)"
  echo "⚠️  Sigo con los planteles que ya estaban."
}

paso "Generando web/datos.js"
python src/exportar.py || fallar "src/exportar.py falló (detalle arriba)."
python src/exportar.py avisos 2>/dev/null || parte_fallo "equipos"   # el detalle ya salió arriba

# Los fichajes se anotan a mano: un error en data/fichajes.csv no detiene lo demás y deja la versión anterior en la página.
paso "Generando web/fichajes.js"
FICHAJES="al día"
if (( AUTOMATICA )); then
  FICHAJES="sin tocar: se revisan a mano"
  echo "La actualización automática no toca los fichajes ni los avisos."
elif ! python src/fichajes.py exportar; then
  FICHAJES="NO se actualizaron: corrige data/fichajes.csv, data/tecnicos.csv, data/avisos.csv o data/descartados.csv (detalle arriba)"
  echo "⚠️  Sigo con los fichajes que ya estaban en la página."
fi

# También a mano, y aparte: los rumores no cambian ningún otro archivo de la página.
paso "Generando web/rumores.js"
RUMORES="al día"
if (( AUTOMATICA )); then
  RUMORES="sin tocar: se revisan a mano"
  echo "La actualización automática no toca los rumores."
elif ! python src/rumores.py exportar; then
  RUMORES="NO se actualizaron: corrige data/rumores.csv o data/rumores_historial.csv (detalle arriba)"
  echo "⚠️  Sigo con los rumores que ya estaban en la página."
fi

# Si una de estas dos falla, la página conserva la versión anterior. Los planteles llevan los fichajes aplicados:
# con un error en los fichajes tampoco se generan.
paso "Generando web/estadisticas.js"
PAGINA_ESTADISTICAS="al día"
if ! python src/estadisticas.py exportar; then
  parte_fallo "estadísticas" web/estadisticas.js
  PAGINA_ESTADISTICAS="NO se actualizó (detalle arriba)"
  echo "⚠️  Sigo con las estadísticas que ya estaban en la página."
fi

paso "Generando web/planteles.js"
PAGINA_PLANTELES="al día"
if ! python src/planteles.py exportar; then
  parte_fallo "planteles" web/planteles.js
  PAGINA_PLANTELES="NO se actualizó (detalle arriba)"
  echo "⚠️  Sigo con los planteles que ya estaban en la página."
fi

# La proyección usa hasta el torneo anterior: aquí solo cambian los equipos de cada jugador, por los planteles y fichajes.
paso "Generando web/jugadores.js"
PAGINA_JUGADORES="al día"
if ! python src/proyeccion.py exportar; then
  parte_fallo "jugadores" web/jugadores.js
  PAGINA_JUGADORES="NO se actualizó (detalle arriba)"
  echo "⚠️  Sigo con los jugadores que ya estaban en la página."
fi

# Llegó hasta aquí: ya se sabe qué partes fallaron (ninguna: archivo vacío). automatico.sh lleva la cuenta y avisa.
if (( AUTOMATICA )); then touch "$LIGA_ESTADO/partes.nuevo"; mv "$LIGA_ESTADO/partes.nuevo" "$LIGA_ESTADO/partes"; fi

# ---------------------------------------------------------------- resumen
JUGADOS_DESPUES="$(consultar jugados)" || fallar "No pude leer la base de datos (detalle arriba)."
ULTIMO="$(consultar ultimo)" || fallar "No pude leer la base de datos (detalle arriba)."
NUEVOS=$((JUGADOS_DESPUES - JUGADOS_ANTES))
if [[ "$(huella)" != "$HUELLA_ANTES" ]]; then CAMBIO="sí"; else CAMBIO="no (solo la fecha de generación)"; fi

echo
echo "──────── Resumen ────────"
echo "Último partido guardado:  $ULTIMO"
echo "Partidos nuevos ($TORNEOS):   $NUEVOS (jugados en total: $JUGADOS_DESPUES)"
echo "web/datos.js cambió:      $CAMBIO"
echo "Goles:                    $GOLES"
echo "Fichajes:                 $FICHAJES"
echo "Rumores:                  $RUMORES"
echo "Estadísticas:             $ESTADISTICAS"
echo "Registro de córners:      $CONTEOS"
echo "Planteles:                $PLANTELES"
echo "web/estadisticas.js:      $PAGINA_ESTADISTICAS"
echo "web/planteles.js:         $PAGINA_PLANTELES"
echo "web/jugadores.js:         $PAGINA_JUGADORES"

# ---------------------------------------------------------------- publicar en la automática
probar_todo() {
  paso "Pruebas"
  python -m unittest discover tests || fallar "Una prueba falló: no publiqué nada (detalle arriba)."
}

# Arma el commit aparte, con un índice propio, y lo sube; main avanza en este Mac solo cuando GitHub ya lo tiene. Así un corte o un
# push fallido nunca deja un commit sin publicar, y lo que tengas preparado con git add no entra. LIGA_BASE es el commit que revisó automatico.sh.
publicar_automatica() {
  local mensaje arbol nuevo remoto
  mensaje="Actualiza datos de la liga ($(date +%Y-%m-%d))"
  paso "Publicar"
  [[ "$(git symbolic-ref --quiet --short HEAD)" == main && "$(git rev-parse HEAD)" == "$LIGA_BASE" ]] ||
    fallar "Cambió la rama o hay un commit nuevo desde que empezó: no publiqué nada."
  # Los fichajes aplicados a los planteles salen de estos archivos: si alguien los editó mientras corría, no están aprobados.
  [[ -z "$(git status --porcelain --untracked-files=no -- "${REVISADOS_A_MANO[@]}" src)" ]] ||
    fallar "Se editaron archivos que revisas a mano mientras corría: no publiqué nada."
  export GIT_INDEX_FILE="$LIGA_ESTADO/indice"
  git read-tree "$LIGA_BASE" && git add -- "${SUBIR[@]}" && arbol="$(git write-tree)" &&
    nuevo="$(git commit-tree "$arbol" -p "$LIGA_BASE" -m "$mensaje")" || fallar "No pude armar el commit (detalle arriba)."
  unset GIT_INDEX_FILE
  rm -f "$LIGA_ESTADO/indice"
  git --no-pager diff --stat "$LIGA_BASE" "$nuevo"
  if [[ -n "${LIGA_PROBAR:-}" ]]; then
    git push --dry-run origin "$nuevo:refs/heads/main" 9>&- || fallar "GitHub no acepta el push: revisa gh auth status."
    echo "Es una prueba: no publiqué nada."
    return
  fi
  echo "$nuevo" > "$LIGA_ESTADO/publicando"   # si se corta justo después de subir, la próxima corrida lo reconoce
  if ! git push origin "$nuevo:refs/heads/main" 9>&-; then
    remoto="$(git ls-remote origin refs/heads/main | cut -f1)" || CAUSA=conexion   # si GitHub contesta, no es la conexión
    [[ "$remoto" == "$nuevo" ]] || fallar "No pude subir los datos a GitHub (git push falló)."
  fi
  git update-ref -m "actualización automática" refs/heads/main "$nuevo" "$LIGA_BASE" && git add -- "${SUBIR[@]}" ||
    fallar "Publiqué, pero main quedó atrás en este Mac: corre git pull."
  rm -f "$LIGA_ESTADO/publicando"
  echo "Subido: $mensaje"
}
REVISADOS_A_MANO=(data/fichajes.csv data/tecnicos.csv data/avisos.csv data/descartados.csv data/rumores.csv data/rumores_historial.csv data/planteles.csv data/correcciones.csv web/fichajes.js web/rumores.js)

# ---------------------------------------------------------------- git (opcional)
if (( PUSH )); then
  paso "Git"
  SUBIR=()
  sin_novedades web/datos.js || SUBIR+=(web/datos.js)
  [[ -z "$(git status --porcelain -- data/predicciones.csv)" ]] || SUBIR+=(data/predicciones.csv)
  [[ "$CONTEOS" != "al día" || -z "$(git status --porcelain -- data/predicciones_conteos.csv)" ]] || SUBIR+=(data/predicciones_conteos.csv)
  if [[ "$FICHAJES" == "al día" ]]; then
    for archivo in data/fichajes.csv data/tecnicos.csv data/avisos.csv data/descartados.csv web/fichajes.js; do
      [[ -z "$(git status --porcelain -- "$archivo")" ]] || SUBIR+=("$archivo")
    done
  fi
  if [[ "$RUMORES" == "al día" ]]; then
    for archivo in data/rumores.csv data/rumores_historial.csv web/rumores.js; do
      [[ -z "$(git status --porcelain -- "$archivo")" ]] || SUBIR+=("$archivo")
    done
  fi
  # Igual que datos.js: si solo cambió la fecha, no hay nada nuevo que publicar.
  if [[ "$PAGINA_ESTADISTICAS" == "al día" ]]; then
    sin_novedades web/estadisticas.js || SUBIR+=(web/estadisticas.js)
  fi
  if [[ "$PAGINA_PLANTELES" == "al día" ]]; then
    sin_novedades web/planteles.js || SUBIR+=(web/planteles.js)
    [[ -z "$(git status --porcelain -- data/planteles.csv)" ]] || SUBIR+=(data/planteles.csv)
  fi
  if [[ "$PAGINA_JUGADORES" == "al día" ]]; then
    [[ -n "$(git ls-files -- web/jugadores.js)" ]] && sin_novedades web/jugadores.js || SUBIR+=(web/jugadores.js)
  fi
  restaurar_fechas
  if (( ${#SUBIR[@]} == 0 )); then
    if [[ -n "${LIGA_PROBAR:-}" ]]; then probar_todo; fi
    echo "Ni la página (aparte de la fecha), ni las predicciones, ni los fichajes, ni los rumores, ni los planteles cambiaron desde el último commit. No hay nada que subir."
  elif (( AUTOMATICA )); then
    probar_todo
    publicar_automatica
  else
    FECHA="$(date +%Y-%m-%d)"
    git add -- "${SUBIR[@]}"
    git commit -m "Actualiza datos de la liga ($FECHA)" -- "${SUBIR[@]}" 9>&- || fallar "git commit falló (detalle arriba)."
    git push 9>&- || fallar "git push falló. El commit quedó hecho en local; revisa tu conexión o permisos y corre: git push"
    echo "Subido: Actualiza datos de la liga ($FECHA)"
  fi
  # Para ./automatico.sh estado y sus avisos. Solo si está instalado: a mano no deja nada.
  if [[ -d registros/estado && -z "${LIGA_PROBAR:-}" ]]; then date +%s > registros/estado/ultima_buena; rm -f registros/estado/pendiente; fi
fi
