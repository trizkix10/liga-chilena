#!/usr/bin/env bash
# Actualiza los datos de la liga: levanta PostgreSQL (Docker), descarga de ESPN los partidos y los
# goles del torneo en curso, guarda las predicciones nuevas (partidos, córners y amarillas) y regenera web/datos.js, web/fichajes.js y web/rumores.js.
# También trae las estadísticas y los planteles y regenera web/estadisticas.js, web/planteles.js y web/jugadores.js; si eso falla, sigue.
#
# Uso:
#   ./actualizar.sh          # actualiza y muestra un resumen
#   ./actualizar.sh --push   # además, si cambiaron los datos (página, predicciones, fichajes, rumores o planteles), commit de esos archivos y git push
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

fallar() { echo; echo "❌ $*" >&2; exit 1; }
paso() { echo; echo "▶ $*"; }
trap 'echo "❌ Falló inesperadamente en la línea $LINENO: $BASH_COMMAND" >&2' ERR

export PYTHONUNBUFFERED=1

# ---------------------------------------------------------------- entorno virtual
[[ -f venv/bin/activate ]] || fallar "No encontré el entorno virtual (venv/). Créalo con:
   python3 -m venv venv && venv/bin/pip install -r requirements.txt"
set +u   # el script de activación usa variables que pueden no existir
# shellcheck disable=SC1091
source venv/bin/activate
set -u

# ---------------------------------------------------------------- Docker y base de datos
paso "Docker"
command -v docker >/dev/null || fallar "No encontré el comando docker. Instala Docker Desktop."
if ! docker info >/dev/null 2>&1; then
  echo "Docker Desktop no está abierto: lo abro y espero hasta 90 segundos..."
  open -a Docker 2>/dev/null || fallar "No pude abrir Docker Desktop (open -a Docker). ¿Está instalado?"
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
docker compose up -d || fallar "docker compose up -d falló. Revisa que .env tenga POSTGRES_USER, POSTGRES_PASSWORD y POSTGRES_DB."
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
python src/espn.py descargar $TORNEOS || fallar "Falló la descarga de partidos desde ESPN (detalle arriba)."

paso "Registro de predicciones (solo partidos que no han empezado)"
python src/predicciones.py registrar || fallar "src/predicciones.py falló (detalle arriba)."

paso "Goles $TORNEOS desde ESPN (solo los partidos que faltan)"
python src/espn.py goles $TORNEOS || fallar "Falló la descarga de goles desde ESPN (detalle arriba)."

# Lo que sigue es extra: si ESPN no lo trae o falla, avisa y continúa. Lo que falte se pide la próxima vez.
paso "Estadísticas $TORNEOS desde ESPN (solo los partidos que faltan)"
ESTADISTICAS="al día"
if ! python src/estadisticas.py actualizar $TORNEOS; then
  ESTADISTICAS="incompletas: se piden de nuevo la próxima vez (detalle arriba)"
  echo "⚠️  Sigo sin las estadísticas que faltan."
fi

# Va después de las estadísticas, para usar lo último, y con las mismas reglas: solo partidos que no han empezado.
paso "Registro de córners y amarillas (solo partidos que no han empezado)"
CONTEOS="al día"
if ! python src/registro_conteos.py registrar; then
  CONTEOS="NO se registraron (detalle arriba)"
  echo "⚠️  Sigo sin registrar córners ni amarillas."
fi

paso "Planteles desde ESPN (si tienen más de un día)"
PLANTELES="al día"
if ! python src/planteles.py descargar; then
  PLANTELES="incompletos: queda el último de cada equipo (detalle arriba)"
  echo "⚠️  Sigo con los planteles que ya estaban."
fi

paso "Generando web/datos.js"
python src/exportar.py || fallar "src/exportar.py falló (detalle arriba)."

# Los fichajes se anotan a mano: un error en data/fichajes.csv no detiene lo demás y deja la versión anterior en la página.
paso "Generando web/fichajes.js"
FICHAJES="al día"
if ! python src/fichajes.py exportar; then
  FICHAJES="NO se actualizaron: corrige data/fichajes.csv, data/tecnicos.csv o data/avisos.csv (detalle arriba)"
  echo "⚠️  Sigo con los fichajes que ya estaban en la página."
fi

# También a mano, y aparte: los rumores no cambian ningún otro archivo de la página.
paso "Generando web/rumores.js"
RUMORES="al día"
if ! python src/rumores.py exportar; then
  RUMORES="NO se actualizaron: corrige data/rumores.csv o data/rumores_historial.csv (detalle arriba)"
  echo "⚠️  Sigo con los rumores que ya estaban en la página."
fi

# Si una de estas dos falla, la página conserva la versión anterior. Los planteles llevan los fichajes aplicados:
# con un error en los fichajes tampoco se generan.
paso "Generando web/estadisticas.js"
PAGINA_ESTADISTICAS="al día"
if ! python src/estadisticas.py exportar; then
  PAGINA_ESTADISTICAS="NO se actualizó (detalle arriba)"
  echo "⚠️  Sigo con las estadísticas que ya estaban en la página."
fi

paso "Generando web/planteles.js"
PAGINA_PLANTELES="al día"
if ! python src/planteles.py exportar; then
  PAGINA_PLANTELES="NO se actualizó (detalle arriba)"
  echo "⚠️  Sigo con los planteles que ya estaban en la página."
fi

# La proyección usa hasta el torneo anterior: aquí solo cambian los equipos de cada jugador, por los planteles y fichajes.
paso "Generando web/jugadores.js"
PAGINA_JUGADORES="al día"
if ! python src/proyeccion.py exportar; then
  PAGINA_JUGADORES="NO se actualizó (detalle arriba)"
  echo "⚠️  Sigo con los jugadores que ya estaban en la página."
fi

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
echo "Fichajes:                 $FICHAJES"
echo "Rumores:                  $RUMORES"
echo "Estadísticas:             $ESTADISTICAS"
echo "Registro de córners:      $CONTEOS"
echo "Planteles:                $PLANTELES"
echo "web/estadisticas.js:      $PAGINA_ESTADISTICAS"
echo "web/planteles.js:         $PAGINA_PLANTELES"
echo "web/jugadores.js:         $PAGINA_JUGADORES"

# ---------------------------------------------------------------- git (opcional)
if (( PUSH )); then
  paso "Git"
  SUBIR=()
  git diff --quiet -I'"generado"' HEAD -- web/datos.js || SUBIR+=(web/datos.js)
  [[ -z "$(git status --porcelain -- data/predicciones.csv)" ]] || SUBIR+=(data/predicciones.csv)
  [[ "$CONTEOS" != "al día" || -z "$(git status --porcelain -- data/predicciones_conteos.csv)" ]] || SUBIR+=(data/predicciones_conteos.csv)
  if [[ "$FICHAJES" == "al día" ]]; then
    for archivo in data/fichajes.csv data/tecnicos.csv data/avisos.csv web/fichajes.js; do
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
    git diff --quiet -I'"actualizado"' HEAD -- web/estadisticas.js || SUBIR+=(web/estadisticas.js)
  fi
  if [[ "$PAGINA_PLANTELES" == "al día" ]]; then
    git diff --quiet -I'"actualizado"' HEAD -- web/planteles.js || SUBIR+=(web/planteles.js)
    [[ -z "$(git status --porcelain -- data/planteles.csv)" ]] || SUBIR+=(data/planteles.csv)
  fi
  if [[ "$PAGINA_JUGADORES" == "al día" ]]; then
    [[ -n "$(git ls-files -- web/jugadores.js)" ]] && git diff --quiet -I'"actualizado"' HEAD -- web/jugadores.js || SUBIR+=(web/jugadores.js)
  fi
  if (( ${#SUBIR[@]} == 0 )); then
    echo "Ni la página (aparte de la fecha), ni las predicciones, ni los fichajes, ni los rumores, ni los planteles cambiaron desde el último commit. No hay nada que subir."
  else
    FECHA="$(date +%Y-%m-%d)"
    git add -- "${SUBIR[@]}"
    git commit -m "Actualiza datos de la liga ($FECHA)" -- "${SUBIR[@]}" || fallar "git commit falló (detalle arriba)."
    git push || fallar "git push falló. El commit quedó hecho en local; revisa tu conexión o permisos y corre: git push"
    echo "Subido: Actualiza datos de la liga ($FECHA)"
  fi
fi
