"""Simula lo que queda del torneo miles de veces para estimar quién sale campeón.

Uso:
    python src/simulacion.py 2026            # 10.000 simulaciones
    python src/simulacion.py 2026 50000
"""
import sys

import numpy as np
import pandas as pd

from db import leer
from modelo import ESTADOS_PENDIENTES, ModeloDixonColes, cargar_partidos, sortear_marcadores
from nombres import canonico

DESCENSOS = 2


def partidos_pendientes(temporada: int) -> pd.DataFrame:
    """Partidos por jugar: no empezados (NS), sin fecha definida (TBD) o postergados (PST)."""
    lista = ", ".join(f"'{e}'" for e in ESTADOS_PENDIENTES)
    df = leer(f"SELECT local, visita FROM partidos WHERE temporada = :t AND estado IN ({lista})", t=temporada)
    df["local"] = df["local"].map(canonico)
    df["visita"] = df["visita"].map(canonico)
    return df


def estadisticas(jugados: pd.DataFrame) -> pd.DataFrame:
    """Tabla de posiciones: una fila por equipo con pj, g, e, p, gf, gc, forma (últimos 5), dif y pts.
    Es la única tabla de puntos del proyecto: la usan la simulación, exportar.py y la página."""
    local = pd.DataFrame({"equipo": jugados["local"], "gf": jugados["gl"], "gc": jugados["gv"], "fecha": jugados["fecha"]})
    visita = pd.DataFrame({"equipo": jugados["visita"], "gf": jugados["gv"], "gc": jugados["gl"], "fecha": jugados["fecha"]})
    filas = pd.concat([local, visita]).sort_values("fecha")
    filas["res"] = "E"
    filas.loc[filas["gf"] > filas["gc"], "res"] = "G"
    filas.loc[filas["gf"] < filas["gc"], "res"] = "P"

    grupos = filas.groupby("equipo")
    tabla = pd.DataFrame({
        "pj": grupos.size(),
        "g": grupos["res"].apply(lambda r: int((r == "G").sum())),
        "e": grupos["res"].apply(lambda r: int((r == "E").sum())),
        "p": grupos["res"].apply(lambda r: int((r == "P").sum())),
        "gf": grupos["gf"].sum().astype(int),
        "gc": grupos["gc"].sum().astype(int),
        "forma": grupos["res"].apply(lambda r: "".join(r.tail(5))),
    })
    tabla["dif"] = tabla["gf"] - tabla["gc"]
    tabla["pts"] = tabla["g"] * 3 + tabla["e"]
    return tabla


def jugar(pts: np.ndarray, dif: np.ndarray, gf: np.ndarray,
          il: np.ndarray, iv: np.ndarray, gl: np.ndarray, gv: np.ndarray) -> None:
    """Suma a cada simulación (fila) los puntos, la diferencia y los goles de los partidos sorteados.
    il, iv: índice del local y de la visita de cada partido; gl, gv: goles sorteados (simulaciones × partidos)."""
    for k in range(gl.shape[1]):
        pts[:, il[k]] += np.select([gl[:, k] > gv[:, k], gl[:, k] == gv[:, k]], [3, 1], 0)
        pts[:, iv[k]] += np.select([gv[:, k] > gl[:, k], gl[:, k] == gv[:, k]], [3, 1], 0)
        dif[:, il[k]] += gl[:, k] - gv[:, k]
        dif[:, iv[k]] += gv[:, k] - gl[:, k]
        gf[:, il[k]] += gl[:, k]
        gf[:, iv[k]] += gv[:, k]


def resumir(pts: np.ndarray, dif: np.ndarray, gf: np.ndarray, equipos: list[str],
            rng: np.random.Generator) -> pd.DataFrame:
    """Ordena cada simulación (puntos, diferencia, goles a favor y, si siguen empatados, al azar)
    y cuenta cuántas veces cada equipo sale campeón, top 3 o desciende."""
    puntaje = pts * 1e6 + dif * 1e3 + gf + rng.random(pts.shape) * 1e-3
    pos = (-puntaje).argsort(axis=1).argsort(axis=1) + 1
    t = len(equipos)
    return pd.DataFrame({
        "pts_esperados": pts.mean(axis=0).round(1),
        "pos_media": pos.mean(axis=0).round(1),
        "campeon": (pos == 1).mean(axis=0),
        "top3": (pos <= 3).mean(axis=0),
        "desciende": (pos > t - DESCENSOS).mean(axis=0),
    }, index=equipos).sort_values(["campeon", "pts_esperados"], ascending=False)


def simular(temporada: int, n: int = 10_000, semilla: int = 0) -> pd.DataFrame:
    modelo = ModeloDixonColes().entrenar(cargar_partidos())
    # La tabla incluye los partidos ganados por secretaría (AWD, WO); el modelo no.
    con_secretaria = cargar_partidos(con_secretaria=True)
    jugados = con_secretaria[con_secretaria["temporada"] == temporada]
    pendientes = partidos_pendientes(temporada)

    base = estadisticas(jugados)[["pts", "dif", "gf"]]
    equipos = sorted(set(base.index) | set(pendientes.local) | set(pendientes.visita))
    base = base.reindex(equipos, fill_value=0)
    idx = {e: i for i, e in enumerate(equipos)}

    lam = np.array([modelo.goles_esperados(l, v) for l, v in zip(pendientes.local, pendientes.visita)])
    il = pendientes.local.map(idx).to_numpy()
    iv = pendientes.visita.map(idx).to_numpy()

    rng = np.random.default_rng(semilla)
    # Cada marcador se sortea desde la matriz de Dixon-Coles (no con dos Poisson independientes).
    gl, gv = sortear_marcadores(lam.reshape(-1, 2), modelo.rho, n, rng)

    pts = np.tile(base["pts"].to_numpy(), (n, 1)).astype(float)
    dif = np.tile(base["dif"].to_numpy(), (n, 1)).astype(float)
    gf = np.tile(base["gf"].to_numpy(), (n, 1)).astype(float)
    jugar(pts, dif, gf, il, iv, gl, gv)

    res = resumir(pts, dif, gf, equipos, rng).drop(columns="pos_media")
    res.insert(0, "pts_actuales", base["pts"].reindex(res.index).to_numpy())
    res.attrs["pendientes"] = len(pendientes)
    return res


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit()
    temporada = int(sys.argv[1])
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 10_000
    res = simular(temporada, n)
    print(f"Temporada {temporada} — {res.attrs['pendientes']} partidos pendientes — {n:,} simulaciones\n")
    tabla = res.copy()
    for c in ["campeon", "top3", "desciende"]:
        tabla[c] = (tabla[c] * 100).map(lambda x: f"{x:5.1f}%")
    print(tabla.to_string())
