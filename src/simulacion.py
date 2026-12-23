"""Simula lo que queda del torneo miles de veces para estimar quién sale campeón.

Uso:
    python src/simulacion.py 2026            # 10.000 simulaciones
    python src/simulacion.py 2026 50000
"""
import itertools
import sys

import numpy as np
import pandas as pd

from db import leer
from modelo import ESTADOS_PENDIENTES, cargar_partidos, modelo_vigente, sortear_marcadores
from nombres import canonico
from torneo import ANTERIOR, DESCENSOS, TEMPORADA, descendidos, equipos_en_base, equipos_torneo


def partidos_pendientes(temporada: int) -> pd.DataFrame:
    """Partidos por jugar: no empezados (NS), sin fecha definida (TBD) o postergados (PST)."""
    lista = ", ".join(f"'{e}'" for e in ESTADOS_PENDIENTES)
    df = leer(f"SELECT local, visita FROM partidos WHERE temporada = :t AND estado IN ({lista}) ORDER BY fecha, id", t=temporada)
    df["local"] = df["local"].map(canonico)
    df["visita"] = df["visita"].map(canonico)
    return df


def equipos_de(temporada: int) -> list[str]:
    """Equipos del torneo, hayan debutado o no."""
    return equipos_torneo() if temporada == TEMPORADA else sorted(equipos_en_base(temporada))


def sin_programar(temporada: int) -> pd.DataFrame:
    """Cruces del todos contra todos (ida y vuelta) de TEMPORADA que aún no están en la base: ESPN puede publicar el
    fixture por partes. Los torneos anteriores se quedan como están (el de 2019 se suspendió)."""
    if temporada != TEMPORADA:
        return pd.DataFrame(columns=["local", "visita"])
    p = leer("SELECT local, visita FROM partidos WHERE temporada = :t", t=temporada)
    programados = set(zip(p["local"].map(canonico), p["visita"].map(canonico)))
    return pd.DataFrame([c for c in itertools.permutations(equipos_de(temporada), 2) if c not in programados],
                        columns=["local", "visita"])


def estadisticas(jugados: pd.DataFrame, equipos: list[str] | None = None) -> pd.DataFrame:
    """Tabla de posiciones: una fila por equipo con pj, g, e, p, gf, gc, forma (últimos 5), dif y pts.
    Es la única tabla de puntos del proyecto: la usan la simulación, exportar.py y la página.
    Con `equipos` incluye, en cero, a los que todavía no juegan."""
    if equipos is not None:
        cero = pd.DataFrame({c: 0 for c in ["pj", "g", "e", "p", "gf", "gc", "forma", "dif", "pts"]}, index=equipos).assign(forma="")
        if jugados.empty:
            return cero
        t = estadisticas(jugados)
        return pd.concat([t, cero.loc[[e for e in equipos if e not in t.index]]])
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
    """Juega n veces lo que falta. Usa las fuerzas del día para todos los partidos: dentro de una simulación no suben con
    los partidos sorteados ni cambian con sus resultados."""
    modelo = modelo_vigente()
    # La tabla incluye los partidos ganados por secretaría (AWD, WO); el modelo no.
    con_secretaria = cargar_partidos(con_secretaria=True)
    jugados = con_secretaria[con_secretaria["temporada"] == temporada]
    pendientes = pd.concat([partidos_pendientes(temporada), sin_programar(temporada)], ignore_index=True)

    equipos = equipos_de(temporada)
    base = estadisticas(jugados, equipos)[["pts", "dif", "gf"]].loc[equipos]
    idx = {e: i for i, e in enumerate(equipos)}

    lam = np.array([modelo.goles_esperados(l, v) for l, v in zip(pendientes.local, pendientes.visita)])
    il = pendientes.local.map(idx).to_numpy(dtype=int)
    iv = pendientes.visita.map(idx).to_numpy(dtype=int)

    rng = np.random.default_rng(semilla)
    # Cada marcador se sortea desde la matriz de Dixon-Coles (no con dos Poisson independientes).
    gl, gv = sortear_marcadores(lam.reshape(-1, 2), modelo.rho, n, rng)

    pts = np.tile(base["pts"].to_numpy(), (n, 1)).astype(float)
    dif = np.tile(base["dif"].to_numpy(), (n, 1)).astype(float)
    gf = np.tile(base["gf"].to_numpy(), (n, 1)).astype(float)
    jugar(pts, dif, gf, il, iv, gl, gv)

    res = resumir(pts, dif, gf, equipos, rng).drop(columns="pos_media")
    res.insert(0, "pts_actuales", base["pts"].reindex(res.index).to_numpy())
    if temporada == ANTERIOR:   # ya terminó: baja quien diga src/torneo.py, aunque la tabla no lo muestre
        res["desciende"] = res.index.isin(descendidos()).astype(float)
    res.attrs["pendientes"] = len(pendientes)
    return res


def tabla_torneo(temporada: int) -> pd.DataFrame:
    """Posiciones de la temporada (con los partidos por secretaría) y probabilidades de cada equipo."""
    df = cargar_partidos(con_secretaria=True)
    t = estadisticas(df[df["temporada"] == temporada], equipos_de(temporada))
    t = t.join(simular(temporada)[["pts_esperados", "campeon", "top3", "desciende"]])
    return t.sort_index().sort_values(["pts", "dif", "gf"], ascending=False, kind="stable")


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
