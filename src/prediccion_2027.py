"""Proyecta el torneo siguiente completo (todos contra todos, ida y vuelta) mientras no haya fixture.

Supuestos:
  - Quién baja y quién sube está en src/torneo.py.
  - Un ascendido tiene la fuerza promedio de los equipos más débiles de Primera, aunque haya
    jugado en Primera antes (su historia no se usa para darle fuerza).
  - Las fuerzas se acercan al promedio (REGRESION): entre temporadas hay fichajes,
    cambios de DT, etc., así que el pasado predice peor el año siguiente.

Uso:
    python src/prediccion_2027.py
    python src/prediccion_2027.py --ascienden "Cobreloa"     # otros ascendidos; el cupo que falta queda pendiente
"""
import argparse
import itertools

import numpy as np
import pandas as pd

from modelo import DEBILES_REF, ModeloDixonColes, cargar_partidos, sortear_marcadores
from simulacion import jugar, resumir, simular
from torneo import ANTERIOR, NOTA_ASCENDIDOS, TEMPORADA, ascendidos, descendidos

REGRESION = 0.7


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
    """Devuelve (tabla, bajan, suben) con la proyección de TEMPORADA. `ascienden` reemplaza a los de src/torneo.py."""
    bajan, suben = descendidos(), ascendidos(ascienden)
    modelo = ModeloDixonColes().entrenar(cargar_partidos())
    # En el orden de la última tabla simulada: el sorteo depende del orden de los equipos.
    siguen = [e for e in simular(ANTERIOR).index if e not in bajan]
    base, local, f = fuerzas_torneo(modelo, siguen, suben)
    res = simular_2027(siguen + suben, f, base, local, modelo.rho, n)
    return res, bajan, suben


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ascienden", nargs="*")
    ap.add_argument("-n", type=int, default=10_000)
    args = ap.parse_args()

    try:
        res, bajan, suben = proyectar_2027(args.ascienden, args.n)
    except ValueError as e:
        ap.error(str(e))
    print(f"Bajaron en {ANTERIOR}: {', '.join(bajan)}")
    print(f"Suben: {', '.join(suben)}\n")
    for c in ["campeon", "top3", "desciende"]:
        res[c] = (res[c] * 100).map(lambda x: f"{x:5.1f}%")
    print(f"Torneo {TEMPORADA} — {len(res)} equipos — {args.n:,} simulaciones\n")
    print(res.to_string())
    print(f"\n{NOTA_ASCENDIDOS}")
