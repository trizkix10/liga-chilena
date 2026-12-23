"""Registro de predicciones: qué dijo el modelo antes de cada partido y cómo le fue.

  - Solo se guardan predicciones de partidos que no han empezado.
  - Una predicción guardada no se modifica ni se borra (la base lo impide). Si cambia, se agrega otra fila.
  - Se evalúa la última predicción hecha antes del inicio real de cada partido.
  - data/predicciones.csv es la copia que queda en git: el historial muestra cuándo se subió cada fila.

Uso:
    python src/predicciones.py registrar   # guarda las predicciones nuevas y actualiza el CSV
    python src/predicciones.py evaluar     # log loss y acierto contra la base (frecuencias históricas)
"""
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from comparar import ic_bootstrap, metricas, por_partido, resultado
from db import COLUMNAS_PREDICCION, RAIZ, guardar_predicciones, leer
from modelo import ESTADOS_JUGADOS, ESTADOS_PENDIENTES, VERSION, modelo_vigente
from nombres import canonico

RUTA_CSV = RAIZ / "data" / "predicciones.csv"
NUMEROS = ["p_local", "p_empate", "p_visita", "goles_local", "goles_visita"]
SI_CAMBIA = ["fecha_partido", "local", "visita", *NUMEROS]   # la versión sola no cuenta: cambia en cada commit
MINIMO_IC = 30                          # con menos partidos el intervalo no dice nada útil
DURACION = pd.Timedelta(hours=2)        # un partido que empezó hace menos puede no haber terminado


def iso(fecha) -> str:
    """Fecha en UTC, siempre con el mismo formato: 2027-02-01T21:00:00+00:00."""
    return pd.Timestamp(fecha).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S+00:00")


def version_codigo() -> str:
    """Hash del commit actual, con "+cambios" si src/ tiene cambios sin commit."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(RAIZ), *args], capture_output=True, text=True, check=True).stdout.strip()
    try:
        return git("rev-parse", "--short=12", "HEAD") + ("+cambios" if git("status", "--porcelain", "--", "src") else "")
    except (OSError, subprocess.CalledProcessError):
        return "desconocida"


def version_modelo() -> str:
    """Versión del modelo de partidos (VERSION, en src/modelo.py) y commit con que se calculó: "v2 1a2b3c4d5e6f"."""
    return f"v{VERSION} {version_codigo()}"


def leer_registro() -> pd.DataFrame:
    return leer(f"SELECT {', '.join(COLUMNAS_PREDICCION)} FROM predicciones ORDER BY hecha_en, partido_id")


# ---------------------------------------------------------------- guardar
def registrar() -> int:
    """Predice los partidos que no han empezado y guarda los que no tenían predicción o cuya predicción cambió."""
    lista = ", ".join(f"'{e}'" for e in ESTADOS_PENDIENTES)
    p = leer(f"SELECT id, temporada, fecha, local, visita FROM partidos WHERE estado IN ({lista}) ORDER BY fecha, id")
    if p.empty:
        return 0
    p["fecha"] = pd.to_datetime(p["fecha"], utc=True, format="mixed")
    modelo = modelo_vigente()
    version = version_modelo()
    ultimas = leer_registro().groupby("partido_id").tail(1).set_index("partido_id")

    ahora = pd.Timestamp(datetime.now(timezone.utc))   # después de entrenar: es la hora en que se guarda
    filas = []
    for f in p[p["fecha"] > ahora].itertuples():
        local, visita = canonico(f.local), canonico(f.visita)
        numeros = [*modelo.probabilidades(local, visita), *modelo.goles_esperados(local, visita)]
        fila = {"partido_id": int(f.id), "hecha_en": iso(ahora), "temporada": int(f.temporada),
                "fecha_partido": iso(f.fecha), "local": local, "visita": visita,
                **{c: round(float(x), 4) for c, x in zip(NUMEROS, numeros)}, "version_modelo": version}
        if f.id not in ultimas.index or any(ultimas.at[f.id, c] != fila[c] for c in SI_CAMBIA):
            filas.append(fila)
    return guardar_predicciones(filas)


def recuperar_csv(ruta: Path = RUTA_CSV) -> int:
    """Agrega a la base las predicciones que solo están en el CSV (base nueva o de otro computador). Así
    exportar nunca borra una. Si una fila dice otra cosa que la base, se detiene."""
    if not ruta.exists():
        return 0
    csv = pd.read_csv(ruta, dtype={"version_modelo": str})[COLUMNAS_PREDICCION]
    clave = ["partido_id", "hecha_en"]
    junto = csv.merge(leer_registro(), on=clave, how="left", suffixes=("", "_base"), indicator=True)
    en_base = junto[junto["_merge"] == "both"]
    distintas = [c for c in COLUMNAS_PREDICCION if c not in clave and (en_base[c] != en_base[c + "_base"]).any()]
    if distintas:
        sys.exit(f"{ruta.name} no coincide con la base en: {', '.join(distintas)}. Una predicción guardada no se "
                 f"modifica; recupera el archivo con: git checkout -- data/{ruta.name}")
    return guardar_predicciones(csv[(junto["_merge"] == "left_only").to_numpy()].astype(object).to_dict(orient="records"))


def exportar_csv(ruta: Path = RUTA_CSV) -> int:
    """Escribe todas las predicciones de la base en el CSV, en el orden en que se hicieron."""
    recuperar_csv(ruta)
    registro = leer_registro()
    ruta.write_text(registro.to_csv(index=False, float_format="%.4f", lineterminator="\n"), encoding="utf-8")
    return len(registro)


# ---------------------------------------------------------------- evaluar
def evaluables() -> pd.DataFrame:
    """Una fila por partido jugado con predicción: la última hecha antes de su inicio real, su resultado (y) y la
    base, que son las frecuencias de local, empate y visita de los partidos terminados al hacer la predicción."""
    lista = ", ".join(f"'{e}'" for e in ESTADOS_JUGADOS)   # sin los resueltos por secretaría, igual que el modelo
    jugados = leer(f"SELECT id AS partido_id, fecha, gl, gv FROM partidos WHERE estado IN ({lista}) AND gl IS NOT NULL")
    jugados["fecha"] = pd.to_datetime(jugados["fecha"], utc=True, format="mixed")
    jugados["y"] = resultado(jugados["gl"], jugados["gv"])
    d = leer_registro().merge(jugados, on="partido_id")
    d["hecha"] = pd.to_datetime(d["hecha_en"], utc=True)
    d = d[d["hecha"] < d["fecha"]].sort_values("hecha").groupby("partido_id").tail(1).sort_values(["fecha", "partido_id"])
    base = [np.bincount(jugados.loc[jugados["fecha"] < h - DURACION, "y"], minlength=3) for h in d["hecha"]]
    d[["b_local", "b_empate", "b_visita"]] = np.array([b / max(b.sum(), 1) for b in base]).reshape(-1, 3)
    return d.reset_index(drop=True)


def resumen() -> dict:
    """Lo que muestra la página en «Cómo le ha ido al modelo»."""
    registro = leer_registro()
    d = evaluables()
    r = {"predicciones": len(registro), "partidos": int(registro["partido_id"].nunique()), "evaluados": len(d),
         "desde": f"{pd.Timestamp(registro['hecha_en'].min()).tz_convert('America/Santiago'):%Y-%m-%d}" if len(registro) else None}
    if d.empty:
        return r
    y = d["y"].to_numpy()
    p, b = d[["p_local", "p_empate", "p_visita"]].to_numpy(), d[["b_local", "b_empate", "b_visita"]].to_numpy()
    for nombre, x in (("modelo", p), ("base", b)):
        m = metricas(x, y)
        r[nombre] = {"log_loss": round(m["log loss"], 4), "acierto": round(m["acierto"], 4)}
    dif, lo, hi = ic_bootstrap(por_partido(p, y), por_partido(b, y), d["fecha"].dt.tz_convert("America/Santiago").dt.date)
    r["dif"] = round(dif, 4)
    r["ic"] = [round(lo, 4), round(hi, 4)] if len(d) >= MINIMO_IC else None
    return r


if __name__ == "__main__":
    if sys.argv[1:] == ["registrar"]:
        recuperar_csv()   # antes de registrar, para comparar con lo ya predicho
        try:
            nuevas = registrar()
        except ValueError as e:   # src/torneo.py mal escrito
            sys.exit(str(e))
        total = exportar_csv()
        print(f"{nuevas} predicciones nuevas ({total} en total en data/{RUTA_CSV.name})")
    elif sys.argv[1:] == ["evaluar"]:
        r = resumen()
        print(f"{r['predicciones']} predicciones guardadas de {r['partidos']} partidos; {r['evaluados']} ya se jugaron.")
        if r["evaluados"]:
            for nombre in ("modelo", "base"):
                print(f"  {nombre:<7} log loss {r[nombre]['log_loss']:.4f}   acierto {r[nombre]['acierto']:.1%}")
            ic = "IC 95%: {:+.4f} a {:+.4f}".format(*r["ic"]) if r["ic"] else f"sin intervalo: menos de {MINIMO_IC} partidos"
            print(f"  Diferencia de log loss (modelo − base): {r['dif']:+.4f} ({ic})")
    else:
        print(__doc__)
