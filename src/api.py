"""API del Predictor Liga Chilena (FastAPI).

Uso (desde la raíz del proyecto, con el venv activado):
    uvicorn api:app --reload --app-dir src
    open http://127.0.0.1:8000/docs

Los cálculos pesados (modelo, simulación, goleadores) se hacen una vez y quedan en memoria.
Después de ./actualizar.sh, llama a POST /recargar para recalcular con los datos nuevos.
"""
from datetime import datetime, timezone
from functools import lru_cache

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from exportar import dia_chile, pendientes_con_fecha
from goleadores import NOTA, modelo_actual, tabla_goleadores
from modelo import ModeloDixonColes, cargar_partidos
from nombres import clave
from prediccion_2027 import proyectar_2027
from simulacion import equipos_de, tabla_torneo
from torneo import NOTA_ASCENDIDOS, TEMPORADA, hay_fixture, vigente

app = FastAPI(
    title="Predictor Liga Chilena",
    description="Predicciones de la Primera División de Chile con un modelo Dixon-Coles.",
    version="1.0.0",
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"])


# ---------------------------------------------------------------- cálculos en caché
@lru_cache
def modelo() -> ModeloDixonColes:
    return ModeloDixonColes().entrenar(cargar_partidos())


@lru_cache
def partidos_tabla() -> pd.DataFrame:
    """Partidos jugados, incluidos los ganados por secretaría (cuentan en la tabla)."""
    return cargar_partidos(con_secretaria=True)


@lru_cache
def posiciones(temporada: int) -> pd.DataFrame:
    return tabla_torneo(temporada)


@lru_cache
def goleadores_modelo():
    return modelo_actual()


@lru_cache
def proyeccion_2027():
    return proyectar_2027()


def buscar(nombre: str, temporada: int = TEMPORADA) -> str:
    """'coquimbo' -> 'Coquimbo Unido'. Responde 404 o 400 si no hay uno solo."""
    equipos = equipos_de(temporada)
    encontrados = [e for e in equipos if clave(nombre) in clave(e)]
    if not encontrados:
        raise HTTPException(404, f"No encontré '{nombre}'. Mira GET /equipos.")
    if len(encontrados) > 1:
        raise HTTPException(400, f"'{nombre}' es ambiguo: {encontrados}")
    return encontrados[0]


def registros(df: pd.DataFrame) -> list[dict]:
    return df.replace({np.nan: None}).to_dict(orient="records")


# ---------------------------------------------------------------- respuestas
class Prediccion(BaseModel):
    local: str
    visita: str
    goles_esperados_local: float
    goles_esperados_visita: float
    p_local: float
    p_empate: float
    p_visita: float
    marcador_probable: str
    marcadores_top: list[dict]


class Probable(BaseModel):
    jugador: str
    equipo: str
    goles_esperados: float
    p_marcar: float


# ---------------------------------------------------------------- endpoints
@app.get("/", tags=["General"])
def inicio():
    return {"api": "Predictor Liga Chilena", "temporada": TEMPORADA, "en_curso": hay_fixture(), "docs": "/docs"}


@app.get("/equipos", tags=["General"])
def equipos(temporada: int = TEMPORADA) -> list[str]:
    lista = equipos_de(temporada)
    if not lista:
        raise HTTPException(404, f"No hay partidos de la temporada {temporada}.")
    return lista


@app.get("/predecir", tags=["Partidos"], response_model=Prediccion)
def predecir(local: str = Query(examples=["coquimbo"]), visita: str = Query(examples=["colo"])):
    """Probabilidades 1X2, goles esperados y los 5 marcadores más probables."""
    l, v = buscar(local), buscar(visita)
    if l == v:
        raise HTTPException(400, "El local y la visita son el mismo equipo.")
    m = modelo()
    r = m.predecir(l, v)
    matriz = m.matriz(l, v)
    top = np.dstack(np.unravel_index(np.argsort(matriz, axis=None)[::-1][:5], matriz.shape))[0]
    return Prediccion(
        local=l, visita=v,
        goles_esperados_local=r["goles_esperados"][0], goles_esperados_visita=r["goles_esperados"][1],
        p_local=round(r["p_local"], 4), p_empate=round(r["p_empate"], 4), p_visita=round(r["p_visita"], 4),
        marcador_probable=r["marcador_probable"],
        marcadores_top=[{"marcador": f"{i}-{j}", "p": round(float(matriz[i, j]), 4)} for i, j in top],
    )


@app.get("/pendientes", tags=["Partidos"])
def pendientes(temporada: int = TEMPORADA):
    """Partidos por jugar, con su predicción."""
    m = modelo()
    salida = []
    for p in pendientes_con_fecha(temporada).itertuples():
        r = m.predecir(p.local, p.visita)
        salida.append({"fecha": p.fecha, "local": p.local, "visita": p.visita,
                       "p_local": round(r["p_local"], 4), "p_empate": round(r["p_empate"], 4),
                       "p_visita": round(r["p_visita"], 4), "marcador_probable": r["marcador_probable"]})
    return salida


@app.get("/resultados", tags=["Partidos"])
def resultados(temporada: int | None = None, equipo: str | None = None, limite: int = Query(20, ge=1, le=500)):
    """Últimos resultados de la temporada; con `equipo`, solo los de ese equipo.
    Sin `temporada`: el torneo en curso o, si aún no hay fixture, el anterior."""
    temporada = temporada or vigente()
    df = partidos_tabla()
    df = df[df["temporada"] == temporada]
    if equipo:
        e = buscar(equipo, temporada)
        df = df[(df["local"] == e) | (df["visita"] == e)]
    df = df.sort_values("fecha", ascending=False).head(limite)
    return [{"fecha": f, "local": l, "visita": v, "gl": int(gl), "gv": int(gv)}
            for f, l, v, gl, gv in zip(dia_chile(df["fecha"]), df["local"], df["visita"], df["gl"], df["gv"])]


@app.get("/tabla", tags=["Campeonato"])
def tabla(temporada: int | None = None):
    """Tabla de posiciones con probabilidad de campeón, top 3 y descenso.
    Sin `temporada`: el torneo en curso o, si aún no hay fixture, el anterior."""
    temporada = temporada or vigente()
    if (temporada == TEMPORADA and not hay_fixture()) or not equipos_de(temporada):
        raise HTTPException(404, f"No hay partidos de la temporada {temporada}.")
    t = posiciones(temporada).copy()
    t.insert(0, "pos", range(1, len(t) + 1))
    return registros(t.reset_index(names="equipo"))


@app.get(f"/proyeccion-{TEMPORADA}", tags=["Campeonato"])
def proyeccion():
    """Torneo siguiente simulado completo: quién bajó, quién sube y probabilidades de cada equipo. Solo sin fixture."""
    if hay_fixture():
        raise HTTPException(404, f"El torneo {TEMPORADA} ya tiene fixture: mira GET /tabla.")
    res, bajan, suben = proyeccion_2027()
    return {"bajan": bajan, "suben": suben, "nota": NOTA_ASCENDIDOS, "tabla": registros(res.reset_index(names="equipo"))}


@app.get("/goleadores", tags=["Goleadores"])
def goleadores(temporada: int | None = None, limite: int = Query(20, ge=1, le=500)):
    """Tabla de goleadores. Sin `temporada`: el torneo en curso o, si aún no hay fixture, el anterior."""
    temporada = temporada or vigente()
    _, apar, eqp = goleadores_modelo()
    t = tabla_goleadores(apar, eqp, temporada).drop(columns="jugador_id", errors="ignore").head(limite)
    if t.empty:
        raise HTTPException(404, f"No hay goles descargados de {temporada} (python src/espn.py goles {temporada}).")
    return registros(t)


@app.get("/goleadores/probables", tags=["Goleadores"], response_model=dict[str, list[Probable]])
def probables(local: str, visita: str, n: int = Query(3, ge=1, le=10)):
    """Los n jugadores de cada equipo con más probabilidad de marcar en ese partido."""
    l, v = buscar(local), buscar(visita)
    lam_l, lam_v = modelo().goles_esperados(l, v)
    g, apar, _ = goleadores_modelo()
    if apar.empty:
        raise HTTPException(404, "No hay goles descargados (python src/espn.py goles 2025 2026).")
    salida = {}
    for equipo, lam in [(l, lam_l), (v, lam_v)]:
        df = g.probables(equipo, lam, n)
        salida[equipo] = [Probable(jugador=f.jugador, equipo=equipo, goles_esperados=round(float(f.goles_esperados), 3),
                                   p_marcar=round(float(f.p_marcar), 4)) for f in df.itertuples()]
    return salida


@app.post("/recargar", tags=["General"])
def recargar():
    """Borra la caché: los próximos pedidos recalculan con lo que haya en la base."""
    for f in (modelo, partidos_tabla, posiciones, goleadores_modelo, proyeccion_2027):
        f.cache_clear()
    return {"ok": True, "recargado": datetime.now(timezone.utc).isoformat(timespec="seconds")}
