"""Registro de córners y amarillas: qué dijo el modelo de src/conteos.py antes de cada partido y cómo le fue.

Tiene las mismas garantías que src/predicciones.py, en su propia tabla (predicciones_conteos) y su propio CSV:
  - Solo se guardan predicciones de partidos que no han empezado.
  - Una predicción guardada no se modifica ni se borra (la base lo impide). Si cambia, se agrega otra fila.
  - Se evalúa la última predicción hecha antes del inicio real de cada partido.
  - Las dos bases (promedio de la liga y del equipo) se guardan en la misma fila, antes del partido.

La página muestra solo los córners. Las amarillas se registran para decidir al terminar 2027 (regla en docs/registro.md):
se publican solo si les ganan en log loss a las dos bases, con el intervalo del 95 % bajo cero.

Uso:
    python src/registro_conteos.py registrar   # guarda las predicciones nuevas y actualiza el CSV
    python src/registro_conteos.py evaluar     # córners y amarillas contra las dos bases
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from conteos import ELEGIDO, Vigente, bootstrap, cargar, filas_de, log_loss
from db import COLUMNAS_CONTEO, RAIZ, guardar_predicciones, leer
from modelo import ESTADOS_PENDIENTES
from nombres import canonico
from predicciones import MINIMO_IC, iso, version_codigo
from torneo import TEMPORADA

RUTA_CSV = RAIZ / "data" / "predicciones_conteos.csv"
TABLA, CLAVE = "predicciones_conteos", ["partido_id", "estadistica", "hecha_en"]
SI_CAMBIA = [c for c in COLUMNAS_CONTEO if c not in (*CLAVE, "temporada", "version_modelo")]   # la versión sola no cuenta
BASES = ("liga", "equipo")


def leer_registro() -> pd.DataFrame:
    return leer(f"SELECT {', '.join(COLUMNAS_CONTEO)} FROM {TABLA} ORDER BY hecha_en, partido_id, estadistica")


# ---------------------------------------------------------------- guardar
def registrar() -> int:
    """Predice los partidos que no han empezado y guarda los que no tenían predicción o cuya predicción cambió."""
    lista = ", ".join(f"'{e}'" for e in ESTADOS_PENDIENTES)
    p = leer(f"SELECT id, temporada, fecha, local, visita FROM partidos WHERE estado IN ({lista}) ORDER BY fecha, id")
    if p.empty:
        return 0
    p["fecha"] = pd.to_datetime(p["fecha"], utc=True, format="mixed")
    d = cargar(int(p["temporada"].max()))
    if d.empty:
        raise ValueError("La base no tiene estadísticas por partido: mira python src/estadisticas.py")
    modelos = {(e, int(t)): Vigente(d, e, int(t)) for e in ELEGIDO for t in p["temporada"].unique()}
    version = version_codigo()
    ultimas = leer_registro().groupby(["partido_id", "estadistica"]).tail(1).set_index(["partido_id", "estadistica"])

    ahora = pd.Timestamp(datetime.now(timezone.utc))   # después de entrenar: es la hora en que se guarda
    filas = []
    for f in p[p["fecha"] > ahora].itertuples():
        local, visita = canonico(f.local), canonico(f.visita)
        for e in ELEGIDO:
            m = modelos[e, int(f.temporada)]
            (min_l, max_l), (min_v, max_v) = m.rangos(local, visita)
            numeros = {}
            for nombre, (l, v, alfa) in (("esperado", (*m.esperados(local, visita), m.alfa)), *((b, m.de_base(b, local, visita)) for b in BASES)):
                numeros |= {f"{nombre}_local": round(l, 4), f"{nombre}_visita": round(v, 4),
                            "dispersion" if nombre == "esperado" else f"{nombre}_dispersion": round(alfa, 4)}
            fila = {"partido_id": int(f.id), "estadistica": e, "hecha_en": iso(ahora), "temporada": int(f.temporada),
                    "fecha_partido": iso(f.fecha), "local": local, "visita": visita, **numeros,
                    "minimo_local": min_l, "maximo_local": max_l, "minimo_visita": min_v, "maximo_visita": max_v, "version_modelo": version}
            clave = (int(f.id), e)
            if clave not in ultimas.index or any(ultimas.at[clave, c] != fila[c] for c in SI_CAMBIA):
                filas.append(fila)
    return guardar_predicciones(filas, TABLA, COLUMNAS_CONTEO)


def recuperar_csv(ruta: Path = RUTA_CSV) -> int:
    """Agrega a la base las predicciones que solo están en el CSV (base nueva o de otro computador). Si una fila dice
    otra cosa que la base, se detiene."""
    if not ruta.exists():
        return 0
    csv = pd.read_csv(ruta, dtype={"version_modelo": str})[COLUMNAS_CONTEO]
    junto = csv.merge(leer_registro(), on=CLAVE, how="left", suffixes=("", "_base"), indicator=True)
    en_base = junto[junto["_merge"] == "both"]
    distintas = [c for c in COLUMNAS_CONTEO if c not in CLAVE and (en_base[c] != en_base[c + "_base"]).any()]
    if distintas:
        sys.exit(f"{ruta.name} no coincide con la base en: {', '.join(distintas)}. Una predicción guardada no se "
                 f"modifica; recupera el archivo con: git checkout -- data/{ruta.name}")
    return guardar_predicciones(csv[(junto["_merge"] == "left_only").to_numpy()].astype(object).to_dict(orient="records"), TABLA, COLUMNAS_CONTEO)


def exportar_csv(ruta: Path = RUTA_CSV) -> int:
    """Escribe todas las predicciones de la base en el CSV, en el orden en que se hicieron."""
    recuperar_csv(ruta)
    registro = leer_registro()
    ruta.write_text(registro.to_csv(index=False, float_format="%.4f", lineterminator="\n"), encoding="utf-8")
    return len(registro)


# ---------------------------------------------------------------- evaluar
def evaluables(estadistica: str, temporada: int | None = None) -> pd.DataFrame:
    """Dos filas (local y visita) por partido jugado y con dato: la última predicción hecha antes de su inicio real, lo que
    pasó (y) y lo que decían las bases. Los partidos por secretaría no cuentan."""
    registro = leer_registro()
    registro = registro[(registro["estadistica"] == estadistica) & (registro["temporada"].eq(temporada) if temporada else True)]
    if registro.empty:
        return pd.DataFrame()
    d, objetivo, _ = filas_de(cargar(int(registro["temporada"].max())), estadistica, {})
    d = d.assign(inicio=pd.to_datetime(d["fecha"], utc=True, format="mixed"), y=d[objetivo])[["partido_id", "lado", "dia", "inicio", "y"]]
    r = registro.merge(d, on="partido_id")
    r = r[pd.to_datetime(r["hecha_en"], utc=True) < r["inicio"]].sort_values("hecha_en").groupby(["partido_id", "lado"]).tail(1)
    r = r[r.groupby("partido_id")["lado"].transform("size") == 2].sort_values(["inicio", "partido_id", "lado"]).reset_index(drop=True)
    es_local = r["lado"] == "local"
    for c in ("esperado", *BASES, "minimo", "maximo"):
        r[c] = r[f"{c}_local"].where(es_local, r[f"{c}_visita"])
    return r


def resumen(estadistica: str, temporada: int | None = None) -> dict:
    r = evaluables(estadistica, temporada)
    if r.empty:
        return {"evaluados": 0}
    partidos = int(r["partido_id"].nunique())
    ll = log_loss(r["y"], r["esperado"], r["dispersion"])
    s = {"evaluados": partidos, "desde": f"{pd.Timestamp(leer_registro()['hecha_en'].min()).tz_convert('America/Santiago'):%Y-%m-%d}",
         "dentro": int(r["y"].between(r["minimo"], r["maximo"]).sum()), "casos": len(r),
         "error": {"modelo": round(float((r["y"] - r["esperado"]).abs().mean()), 4)}, "dif": {}, "ic": {} if partidos >= MINIMO_IC else None}
    for b in BASES:
        s["error"][b] = round(float((r["y"] - r[b]).abs().mean()), 4)
        dif, lo, hi = bootstrap(ll - log_loss(r["y"], r[b], r[f"{b}_dispersion"]), r["dia"])
        s["dif"][b] = round(dif, 4)
        if s["ic"] is not None:
            s["ic"][b] = [round(lo, 4), round(hi, 4)]
    return s


def gana(s: dict) -> bool:
    """La regla: log loss mejor que las dos bases, con los dos intervalos del 95 % bajo cero."""
    return bool(s.get("ic")) and all(s["ic"][b][1] < 0 for b in BASES)


if __name__ == "__main__":
    if sys.argv[1:] == ["registrar"]:
        recuperar_csv()   # antes de registrar, para comparar con lo ya predicho
        for e, por_torneo in ELEGIDO.items():
            if TEMPORADA not in por_torneo:
                print(f"⚠️  Falta {TEMPORADA} en ELEGIDO[\"{e}\"] de src/conteos.py: uso el anterior. Corre: python src/conteos.py elegir {TEMPORADA}")
        try:
            nuevas = registrar()
        except ValueError as e:
            sys.exit(str(e))
        total = exportar_csv()
        print(f"{nuevas} predicciones nuevas de córners y amarillas ({total} en total en data/{RUTA_CSV.name})")
    elif sys.argv[1:] == ["evaluar"]:
        lista = ", ".join(f"'{e}'" for e in ESTADOS_PENDIENTES)
        quedan = int(leer(f"SELECT COUNT(*) AS n FROM partidos WHERE temporada = :t AND estado IN ({lista})", t=TEMPORADA)["n"].iloc[0])
        for e in ELEGIDO:
            s = resumen(e, TEMPORADA)
            print(f"{e} {TEMPORADA}: {s['evaluados']} partidos evaluados")
            if not s["evaluados"]:
                continue
            print(f"  error absoluto medio: modelo {s['error']['modelo']:.3f}, liga {s['error']['liga']:.3f}, equipo {s['error']['equipo']:.3f}; "
                  f"dentro del rango {s['dentro'] / s['casos']:.1%}")
            for b in BASES:
                ic = "IC 95%: {:+.4f} a {:+.4f}".format(*s["ic"][b]) if s["ic"] else f"sin intervalo: menos de {MINIMO_IC} partidos"
                print(f"  log loss, modelo − {b}: {s['dif'][b]:+.4f} ({ic})")
            if e == "amarillas":
                print("  Regla para publicarlas: " + (f"todavía no se decide, quedan {quedan} partidos de {TEMPORADA}" if quedan else
                                                     "SE CUMPLE" if gana(s) else "NO se cumple: siguen solo como estadística"))
    else:
        print(__doc__)
