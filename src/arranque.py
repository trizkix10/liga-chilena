"""¿Conviene acercar las fuerzas al promedio al empezar un torneo e ir soltándolas con las fechas, igual en Cruce, Cartelera y
registro? Al escribirlo, la proyección (Cartelera sin fixture) usaba las fuerzas × 0.7 y las predicciones de partidos, las del modelo tal cual.
Es un experimento: la página no usa este archivo.

RESULTADO: ninguna alternativa cumplió la regla. DECISIÓN POSTERIOR, tomada después de ver los resultados y por coherencia, no por
precisión: se adoptó "sube" con los ascendidos como en la proyección (`fuerzas_torneo`, en src/modelo.py). Mira docs/modelo.md. En lo que
sigue, "actual" y "hoy" son lo que había antes de esa decisión.

REGLA, ESCRITA ANTES DE MEDIR (diciembre de 2026)

Qué se compara. Se entrena el modelo actual antes de cada día de partidos, solo con lo jugado hasta ese momento. A sus fuerzas, centradas
en 0 como en la proyección (`fuerzas()`), se les aplica un factor r. Sin cambiar nada más: vida media, ridge, localía y ρ son los mismos.
    actual   r = 1
    fijo     r = 0.7 todo el torneo
    sube     r = 0.7 + 0.3 · min(n / 15, 1), con n = partidos que ese equipo ya jugó en el torneo. 15 es la primera rueda: ya jugó
             contra todos. Con 5, 10 y 30 se informa cuánto depende de ese número, pero no sirven para decidir.

Etapa 1, las fuerzas. Los ascendidos quedan como hoy (r = 1), para que la diferencia venga solo de los demás. Se adopta "fijo" o "sube" si,
contra "actual" y en los 720 partidos de 2023–2025:
    a) el intervalo de la diferencia de log loss queda completo bajo 0, al 97,5 % porque se miran dos alternativas;
    b) mejora en al menos 2 de las 3 temporadas;
    c) en ningún tramo de fechas (1–5, 6–10, 11–20, 21–30) el intervalo del 95 % queda completo sobre 0.
Si pasan las dos, la de menor log loss. Si no pasa ninguna, queda "actual".

Etapa 2, los ascendidos, con las fuerzas que ganaron la etapa 1:
    hoy         las del modelo, sin acercar (el ridge ya los lleva hacia los 4 más débiles)
    igual       el mismo factor r que los demás (con "actual" es lo mismo que "hoy")
    proyección  parten como en la proyección, con el promedio de los 4 más débiles que siguen, y pasan a la suya con
                s = min(n / 15, 1): (1 − s) · promedio + s · r · la suya
Se cambia "hoy" si, en los partidos de 2023–2025 con algún ascendido, se cumplen a) y b), y la diferencia en todos los partidos no es
mayor que 0. Como informe, la etapa 2 también se muestra con "sube" aunque no gane la etapa 1.

Intervalos: bootstrap pareado que remuestrea fechas del calendario completas. La fecha de un partido es el promedio de los partidos ya jugados
por los dos equipos, más 1. 2026 se mide una vez, al final: es una prueba ya mirada y no decide nada.

El salto. Se informa cuánto cambiarían campeón y descenso de 2027 el día que aparezca el fixture, sin partidos jugados, contra la proyección de
hoy. No decide: que dos secciones digan lo mismo es una ventaja, pero no hace mejores las predicciones.

Uso:
    python src/arranque.py revisar    # "actual" da lo mismo que el modelo del proyecto; no muestra resultados
    python src/arranque.py validar    # 2023–2025, con la regla
    python src/arranque.py probar     # 2026, prueba ya mirada
    python src/arranque.py salto      # campeón y descenso de 2027 al aparecer el fixture
"""
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")   # el paralelismo es por proceso, no dentro de cada ajuste

import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from comparar import PRUEBA, VALIDACION, Goles, movil, resultado
from modelo import DEBILES_REF, REGRESION, ModeloDixonColes, cargar_partidos, matriz_marcadores, resultado_1x2, temporadas_por_equipo
from prediccion_2027 import proyectar_2027, simular_2027
from torneo import TEMPORADA

RUEDA = 15
OTRAS = (5, 10, 30)                       # solo para ver cuánto depende de RUEDA
FACTORES = ("actual", "fijo", "sube")
TRATOS = ("hoy", "igual", "proyección")
TRAMOS = {"1–5": (1, 5), "6–10": (6, 10), "11–20": (11, 20), "21–30": (21, 99)}
REMUESTRAS = 10_000


def factor(nombre: str, n: int, rueda: int = RUEDA) -> float:
    return {"actual": 1.0, "fijo": REGRESION, "sube": REGRESION + (1 - REGRESION) * min(n / rueda, 1)}[nombre]


def ajustar_fuerzas(f: pd.DataFrame, jugados: dict[str, int], siguen: list[str], suben: list[str], nombre: str, trato: str,
                    rueda: int = RUEDA) -> pd.DataFrame:
    """Las fuerzas centradas `f` con el factor `nombre` y los ascendidos según `trato`. `jugados`: partidos de cada equipo en el torneo."""
    r = {e: factor(nombre, jugados.get(e, 0), rueda) for e in [*siguen, *suben]}
    g = f.loc[[*siguen, *suben]].copy()
    g.loc[siguen] = g.loc[siguen].mul([r[e] for e in siguen], axis=0)
    fuerza = g.loc[siguen, "ataque"] - g.loc[siguen, "defensa"]
    ref = g.loc[fuerza.nsmallest(DEBILES_REF).index].mean()
    for e in suben:
        if trato == "igual":
            g.loc[e] = r[e] * f.loc[e]
        elif trato == "proyección":
            s = min(jugados.get(e, 0) / rueda, 1)
            g.loc[e] = (1 - s) * ref + s * r[e] * f.loc[e]
    return g


def fuerzas_de(modelo: ModeloDixonColes, equipos) -> tuple[float, float, pd.DataFrame]:
    """`fuerzas()` más la de quien no tiene partidos en la base, en la misma escala (igual que src/exportar.py)."""
    base, local, f = modelo.fuerzas()
    medias = np.mean(list(modelo.att.values())), np.mean(list(modelo.dfn.values()))
    for e in equipos:
        if e not in f.index:
            f.loc[e] = modelo.att_nuevo - medias[0], modelo.dfn_nuevo - medias[1]
    return base, local, f


VARIANTES = [(n, t, RUEDA) for n in FACTORES for t in TRATOS] + [("sube", t, k) for k in OTRAS for t in ("hoy", "proyección")]


def _temporada(args) -> pd.DataFrame:
    """Una fila por partido y variante, con su log loss. Antes de cada día se entrena una sola vez: las variantes salen del mismo modelo."""
    df, oficiales, t = args
    pt, torneo = temporadas_por_equipo(df), df[df["temporada"] == t]
    suben, siguen = sorted(pt[t] - pt[t - 1]), sorted(pt[t] & pt[t - 1])
    filas = []
    for dia, hoy in torneo.groupby("dia"):
        modelo = ModeloDixonColes().entrenar(df[df["dia"] < dia], t, pt[t])
        base, local, f = fuerzas_de(modelo, pt[t])
        antes = oficiales[(oficiales["temporada"] == t) & (oficiales["dia"] < dia)]
        n = pd.concat([antes["local"], antes["visita"]]).value_counts().to_dict()
        for v in VARIANTES:
            g = ajustar_fuerzas(f, n, siguen, suben, *v)
            for i, p in hoy.iterrows():
                l, w = g.loc[p["local"]], g.loc[p["visita"]]
                q = resultado_1x2(matriz_marcadores(np.exp(base + local + l["ataque"] + w["defensa"]), np.exp(base + w["ataque"] + l["defensa"]), modelo.rho))
                y = int(resultado([p["gl"]], [p["gv"]])[0])
                filas.append({"i": i, "t": t, "dia": dia, "v": v, "ll": -np.log(max(q[y], 1e-12)), "p": tuple(q),
                              "asc": p["local"] in suben or p["visita"] in suben, "fecha": int((n.get(p["local"], 0) + n.get(p["visita"], 0)) / 2) + 1})
    return pd.DataFrame(filas)


def con_dia(df: pd.DataFrame) -> pd.DataFrame:
    return df.assign(dia=df["fecha"].dt.tz_convert("America/Santiago").dt.date)


def medir(temporadas: list[int]) -> pd.DataFrame:
    df, oficiales = con_dia(cargar_partidos()), con_dia(cargar_partidos(con_secretaria=True))
    df, oficiales = df[df["temporada"] <= max(temporadas)], oficiales[oficiales["temporada"] <= max(temporadas)]
    with ProcessPoolExecutor(min(len(temporadas), 4)) as pool:
        return pd.concat(pool.map(_temporada, [(df, oficiales, t) for t in temporadas]), ignore_index=True)


# ---------------------------------------------------------------- la regla
def diferencia(d: pd.DataFrame, v: tuple, ref: tuple, nivel: float = 0.95) -> dict:
    """Log loss de `v` menos el de `ref` en los mismos partidos, con su intervalo por fechas completas."""
    a, b = (d[d["v"] == x].set_index("i") for x in (v, ref))
    dif = a["ll"] - b["ll"]
    g = pd.DataFrame({"d": dif, "dia": a["dia"]}).groupby("dia")["d"].agg(["sum", "size"]).to_numpy()
    k = np.random.default_rng(0).integers(0, len(g), (REMUESTRAS, len(g)))
    medias = g[k, 0].sum(1) / g[k, 1].sum(1)
    cola = (1 - nivel) / 2 * 100
    return {"n": len(dif), "ll": a["ll"].mean(), "ref": b["ll"].mean(), "dif": dif.mean(), "ic": tuple(np.percentile(medias, [cola, 100 - cola])),
            "anios": dif.groupby(a["t"]).mean().round(4).to_dict()}


def tramo(d: pd.DataFrame, nombre: str) -> pd.DataFrame:
    a, b = TRAMOS[nombre]
    return d[d["fecha"].between(a, b)]


def mejora(c: dict) -> bool:
    return c["ic"][1] < 0 and sum(x < 0 for x in c["anios"].values()) >= 2


def etapa_1(d: pd.DataFrame) -> str:
    ref, pasan = ("actual", "hoy", RUEDA), {}
    for n in ("fijo", "sube"):
        c = diferencia(d, (n, "hoy", RUEDA), ref, 0.975)
        if mejora(c) and all(diferencia(tramo(d, x), (n, "hoy", RUEDA), ref)["ic"][0] <= 0 for x in TRAMOS):
            pasan[n] = c["ll"]
    return min(pasan, key=pasan.get) if pasan else "actual"


def etapa_2(d: pd.DataFrame, nombre: str) -> str:
    ref, pasan = (nombre, "hoy", RUEDA), {}
    for t in ("igual", "proyección"):
        c = diferencia(d[d["asc"]], (nombre, t, RUEDA), ref, 0.975)
        if mejora(c) and diferencia(d, (nombre, t, RUEDA), ref)["dif"] <= 0:
            pasan[t] = c["ll"]
    return min(pasan, key=pasan.get) if pasan else "hoy"


# ---------------------------------------------------------------- informes
def linea(nombre: str, c: dict) -> str:
    return (f"{nombre:34}{c['n']:5}{c['ref']:9.4f}{c['ll']:9.4f}   {c['dif']:+.4f} [{c['ic'][0]:+.4f}, {c['ic'][1]:+.4f}]   "
            + "  ".join(f"{t}: {x:+.4f}" for t, x in c["anios"].items()))


def informe(d: pd.DataFrame, decide: bool) -> None:
    ref = ("actual", "hoy", RUEDA)
    print(f"{'':34}{'n':>5}{'ref.':>9}{'nuevo':>9}   diferencia de log loss [IC]")
    print("Etapa 1: contra el modelo actual, ascendidos como hoy")
    for n in ("fijo", "sube"):
        v = (n, "hoy", RUEDA)
        print(linea(f"  {n}, todos (IC 97,5 %)", diferencia(d, v, ref, 0.975)))
        print(linea(f"  {n}, todos (IC 95 %)", diferencia(d, v, ref)))
        for x in TRAMOS:
            print(linea(f"  {n}, fechas {x}", diferencia(tramo(d, x), v, ref)))
    print("  Informativo, sube con otra cantidad de partidos:")
    for k in OTRAS:
        print(linea(f"  sube en {k}", diferencia(d, ("sube", "hoy", k), ref)))
    gana = etapa_1(d) if decide else None
    if decide:
        print(f"→ Etapa 1: {'queda el modelo actual' if gana == 'actual' else 'se adopta ' + gana}\n")
    for n in dict.fromkeys([gana, "actual", "sube", "fijo"] if decide else ["actual", "sube", "fijo"]):
        print(f"Etapa 2 con «{n}»: contra dejar a los ascendidos como hoy")
        for t in ("igual", "proyección"):
            if n == "actual" and t == "igual":
                continue
            v, r = (n, t, RUEDA), (n, "hoy", RUEDA)
            print(linea(f"  {t}, con ascendidos (97,5 %)", diferencia(d[d["asc"]], v, r, 0.975)))
            print(linea(f"  {t}, todos", diferencia(d, v, r)))
            for x in TRAMOS:
                print(linea(f"  {t}, con asc., fechas {x}", diferencia(tramo(d[d["asc"]], x), v, r)))
        if decide:
            print(f"→ Etapa 2 con «{n}»: {etapa_2(d, n)}{'' if n == gana else ' (informativo)'}\n")
    print("Todo junto, contra lo que hace hoy la página en los partidos:")
    for v in (("fijo", "proyección", RUEDA), ("sube", "proyección", RUEDA)):
        print(linea(f"  {v[0]} + ascendidos {v[1]}", diferencia(d, v, ref)))
        for x in TRAMOS:
            print(linea(f"    fechas {x}", diferencia(tramo(d, x), v, ref)))


def salto(n: int = 50_000) -> None:
    """Campeón y descenso de 2027 sin partidos jugados: la proyección de hoy contra lo que diría cada variante con el fixture recién publicado."""
    hoy, _, suben = proyectar_2027(n=n)
    siguen = [e for e in hoy.index if e not in suben]
    modelo = ModeloDixonColes().entrenar(cargar_partidos(), TEMPORADA, siguen + suben)
    base, local, f = fuerzas_de(modelo, siguen + suben)
    tablas = {"proyección de hoy": hoy}
    for nombre, trato in (("actual", "hoy"), ("sube", "hoy"), ("sube", "igual"), ("sube", "proyección")):
        g = ajustar_fuerzas(f, {}, siguen, suben, nombre, trato)
        tablas[f"{nombre} + {trato}"] = simular_2027(siguen + suben, g, base, local, modelo.rho, n)
    print("Sin partidos jugados, «fijo» y «sube» son lo mismo. En puntos porcentuales; el azar de la simulación mueve hasta unas décimas.")
    for c, titulo in (("campeon", "Campeón"), ("desciende", "Descenso")):
        t = pd.DataFrame({k: 100 * x[c] for k, x in tablas.items()}).sort_values("proyección de hoy", ascending=False)
        print(f"\n{titulo}\n" + t.to_string(float_format=lambda x: f"{x:.1f}"))
        s = t.drop(columns="proyección de hoy").sub(t["proyección de hoy"], axis=0)
        print("Salto mayor: " + "; ".join(f"{k}: {s[k][s[k].abs().idxmax()]:+.1f} ({s[k].abs().idxmax()})" for k in s))
        print("Salto medio: " + "; ".join(f"{k}: {s[k].abs().mean():.1f}" for k in s))


def revisar() -> None:
    d = medir([VALIDACION[0]])
    a = d[d["v"] == ("actual", "hoy", RUEDA)].set_index("i")["p"]
    df = con_dia(cargar_partidos())
    p = movil(df, Goles, VALIDACION[0])
    q = np.array(a.loc[df[df["temporada"] == VALIDACION[0]].index].tolist())
    print(f"«actual» contra el modelo del proyecto en {VALIDACION[0]}: diferencia máxima {np.abs(p - q).max():.1e}")
    f = d[d["v"] == VARIANTES[0]].groupby("t")["fecha"]
    print("Partidos por tramo:", {x: len(tramo(d[d["v"] == VARIANTES[0]], x)) for x in TRAMOS}, "última fecha", int(f.max().iloc[0]))


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["revisar"]:
            revisar()
        case ["validar"]:
            informe(medir(VALIDACION), decide=True)
        case ["probar"]:
            informe(medir([PRUEBA]), decide=False)
        case ["salto"]:
            salto()
        case _:
            print(__doc__)
