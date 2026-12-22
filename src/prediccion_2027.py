"""Predice el torneo 2027 completo (todos contra todos, ida y vuelta).

Supuestos (ajústalos abajo):
  - Bajan los DESCENSOS equipos con más probabilidad de descender en 2026.
  - Suben los equipos que pases con --ascienden. Puedes pasar menos de DESCENSOS: los cupos
    que falten quedan como pendientes ("Ascendido 2", etc.), p. ej. si la liguilla no termina.
  - Un ascendido tiene la fuerza promedio de los equipos más débiles de Primera, aunque haya
    jugado en Primera antes (su historia no se usa para darle fuerza).
  - Las fuerzas se acercan al promedio (REGRESION): entre temporadas hay fichajes,
    cambios de DT, etc., así que el pasado predice peor el año siguiente.

Uso:
    python src/prediccion_2027.py
    python src/prediccion_2027.py --ascienden "Cobreloa"                     # 2° ascendido pendiente
    python src/prediccion_2027.py --ascienden "Cobreloa" "Deportes Iquique"
"""
import argparse
import itertools

import numpy as np
import pandas as pd

from modelo import DEBILES_REF, ModeloDixonColes, cargar_partidos, sortear_marcadores
from nombres import canonico
from simulacion import DESCENSOS, jugar, resumir, simular

REGRESION = 0.7


def pendiente(cupo: int) -> str:
    """Nombre del ascendido aún no definido en el cupo `cupo` (desde 1)."""
    return f"Ascendido {cupo}"


def validar_ascendidos(ascienden: list[str], en_primera: list[str]) -> list[str]:
    """Devuelve DESCENSOS nombres unificados o lanza ValueError con un mensaje claro.
    Se pueden escribir menos de DESCENSOS: los cupos que falten quedan pendientes
    ("Ascendido 2", ...). Sin nombres: "Ascendido 1", "Ascendido 2"."""
    suben = [canonico(e.strip()) for e in ascienden if e and e.strip()]
    if len(suben) > DESCENSOS:
        raise ValueError(f"Escribe a lo más {DESCENSOS} ascendidos (escribiste {len(suben)}).")
    if len(set(suben)) != len(suben):
        raise ValueError(f"Los ascendidos deben ser distintos: {suben}.")
    repetidos = [e for e in suben if e in en_primera]
    if repetidos:
        raise ValueError(f"{', '.join(repetidos)} ya juega en Primera; no puede ser ascendido.")
    return suben + [pendiente(i + 1) for i in range(len(suben), DESCENSOS)]


def fuerzas_torneo(modelo: ModeloDixonColes, siguen: list[str], suben: list[str],
                   regresion: float = REGRESION) -> tuple[float, float, pd.DataFrame]:
    """(base, localía, fuerzas) para proyectar un torneo completo: las de los que siguen, acercadas al promedio
    (`regresion`; 1.0 las deja como están), y para cada ascendido el promedio de los más débiles de los que siguen."""
    base, local, f = modelo.fuerzas()
    f = f * regresion
    fuerza = f.loc[siguen, "ataque"] - f.loc[siguen, "defensa"]
    ref = f.loc[fuerza.nsmallest(DEBILES_REF).index].mean()
    for e in suben:
        f.loc[e] = ref
    return base, local, f


def simular_2027(equipos: list[str], f: pd.DataFrame, base: float, local: float, rho: float,
                 n: int = 10_000, semilla: int = 0) -> pd.DataFrame:
    idx = {e: i for i, e in enumerate(equipos)}
    fixture = list(itertools.permutations(equipos, 2))
    il = np.array([idx[a] for a, _ in fixture])
    iv = np.array([idx[b] for _, b in fixture])

    att = f.loc[equipos, "ataque"].to_numpy()
    dfn = f.loc[equipos, "defensa"].to_numpy()
    lam_l = np.exp(base + local + att[il] + dfn[iv])
    lam_v = np.exp(base + att[iv] + dfn[il])

    rng = np.random.default_rng(semilla)
    gl, gv = sortear_marcadores(np.column_stack([lam_l, lam_v]), rho, n, rng)

    pts, dif, gf = (np.zeros((n, len(equipos))) for _ in range(3))
    jugar(pts, dif, gf, il, iv, gl, gv)
    return resumir(pts, dif, gf, equipos, rng)


def proyectar_2027(ascienden: list[str] | None = None, n: int = 10_000):
    """Devuelve (tabla, bajan, suben) con la proyección del torneo 2027."""
    sim26 = simular(2026, 10_000)
    bajan = sim26.sort_values("desciende", ascending=False).index[:DESCENSOS].tolist()
    siguen = [e for e in sim26.index if e not in bajan]

    suben = validar_ascendidos(ascienden or [], list(sim26.index))

    modelo = ModeloDixonColes().entrenar(cargar_partidos())
    base, local, f = fuerzas_torneo(modelo, siguen, suben)
    res = simular_2027(siguen + suben, f, base, local, modelo.rho, n)
    return res, bajan, suben


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ascienden", nargs="*", default=[])
    ap.add_argument("-n", type=int, default=10_000)
    args = ap.parse_args()

    try:
        res, bajan, suben = proyectar_2027(args.ascienden, args.n)
    except ValueError as e:
        ap.error(str(e))
    print(f"Bajan (estimado): {bajan}")
    print(f"Suben: {suben}\n")
    for c in ["campeon", "top3", "desciende"]:
        res[c] = (res[c] * 100).map(lambda x: f"{x:5.1f}%")
    print(f"Torneo 2027 — {len(res)} equipos — {args.n:,} simulaciones\n")
    print(res.to_string())
