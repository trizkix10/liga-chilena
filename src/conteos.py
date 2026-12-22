"""Córners, amarillas y tapadas de cada equipo en un partido: modelo de conteo, validación y prueba.

Uso:
    python src/conteos.py validar    # 2019–2025, todas las variantes. No lee 2026. Escribe data/conteos_validacion.csv
    python src/conteos.py probar     # 2026, una sola vez. Escribe data/conteos_2026.csv y no se repite si ya existe
    python src/conteos.py localia    # ¿cambia la localía sin público? Hasta 2025
    python src/conteos.py elegir 2027   # vida media y ridge para ese torneo: van en ELEGIDO

En la página van solo los córners. Las predicciones de córners y amarillas se registran con src/registro_conteos.py.

ESPECIFICACIÓN PRINCIPAL, fijada antes de ver resultados (una por estadística)
  - Córners a favor y amarillas recibidas: log(media) = liga + localía + equipo + rival. Equipo y rival se acercan al
    promedio de la liga (ridge) y los partidos pesan menos mientras más antiguos (vida media).
  - Tapadas: los tiros al arco del rival salen de ese mismo modelo y cada uno se ataja con la probabilidad del equipo,
    acercada a la de la liga con el peso de TIROS_LIGA tiros. Sin los casos con más tapadas que tiros al arco del rival.
  - Amarillas: con la que ya tenía cada expulsado (tabla amarillas_previas) y sin árbitro, porque el modelo se registra
    antes de conocer al designado.
  - Distribución: binomial negativa si los datos anteriores varían más que una Poisson; si no, Poisson.
  - Vida media y ridge: para predecir un año, los de menor log loss desde 2019 hasta el año anterior (REJILLA).

CÓMO SE MIDE
  - Cada día se predice solo con los partidos de días anteriores. 2019 y 2020 sirven para elegir; se mide en 2021–2025.
  - Bases: promedio de la liga y promedio del equipo, los dos separando local y visita y con más peso a lo reciente
    (VIDA_BASE), con la misma regla de distribución. Son más exigentes que un promedio simple, que también se informa.
  - Log loss y error absoluto medio por equipo y partido. Intervalos por bootstrap de fechas completas.

CUÁNDO SE PUBLICA (todo a la vez, en la especificación principal)
  1. En 2021–2025 su log loss le gana a las dos bases con el intervalo ajustado por mirar tres estadísticas (98,33 %).
  2. En 2026 también les gana a las dos en log loss y no las empeora en error absoluto medio.
  Las demás variantes se informan, pero no deciden: elegir la mejor entre muchas sería aprovechar la suerte.
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from db import leer
from modelo import ESTADOS_JUGADOS
from nombres import canonico

PRUEBA = 2026
DESDE, MEDIR = 2019, 2021          # primer año con predicciones y primer año que se informa
VIDAS = [180, 365, 730, 1460]      # días
RIDGES = [10, 30, 100, 300]
REJILLA = [(v, r) for v in VIDAS for r in RIDGES]
INICIAL = (365, 100)               # para el primer año, cuando todavía no hay con qué elegir
TIROS_LIGA = 100
# (vida media, ridge) con que se predice cada torneo: la salida de `elegir`, con todo lo jugado hasta el año anterior.
ELEGIDO = {"corners": {2027: (365, 100)}, "amarillas": {2027: (180, 100)}}
VIDA_BASE, MINIMO_BASE = 365, 5    # con menos partidos, la base del equipo usa la de la liga
NIVEL = 100 - 5 / 3                # Bonferroni: tres estadísticas
# Fútbol a puertas cerradas por la pandemia: del regreso del torneo al último día sin ningún partido con público. En ese
# período la fuente trae 0 al principio y después nada; "sin dato" ahí se toma como sin público (es una deducción).
CERRADO = (pd.Timestamp("2020-08-29"), pd.Timestamp("2021-08-12"))
RAIZ = Path(__file__).resolve().parent.parent
VALIDACION_CSV, PRUEBA_CSV = RAIZ / "data" / "conteos_validacion.csv", RAIZ / "data" / "conteos_2026.csv"

# variante: cambios sobre la especificación principal (vacía = la principal)
COMUNES = {
    "principal": {},
    "siempre Poisson": {"poisson": True},
    "sin rival": {"rival": False},
    "sin localía": {"localia": False},
    "sin dar más peso a lo reciente": {"vidas": [None]},
    "sin acercar al promedio": {"ridges": [0.1]},
    "localía aparte sin público": {"sin_publico": True},
}
VARIANTES = {
    "corners": COMUNES,
    "amarillas": COMUNES | {"con árbitro": {"arbitro": True}, "cuenta de ESPN": {"objetivo": "amarillas_espn"}},
    "tapadas": COMUNES | {"directo, sin pasar por los tiros": {"directo": True}, "con más tapadas que tiros": {"raros": True},
                          "atajadas: 30 tiros de la liga": {"tiros_liga": 30}, "atajadas: 300 tiros de la liga": {"tiros_liga": 300}},
}


# ---------------------------------------------------------------- datos
def cargar(hasta: int) -> pd.DataFrame:
    """Una fila por equipo y partido, en orden de día, hasta la temporada `hasta`."""
    jugados = ", ".join(f"'{x}'" for x in ESTADOS_JUGADOS)
    p = leer(f"SELECT id AS partido_id, temporada, fecha, local, visita FROM partidos WHERE estado IN ({jugados}) AND temporada <= :t", t=hasta)
    p["dia"] = pd.to_datetime(p["fecha"], utc=True, format="mixed").dt.tz_convert("America/Santiago").dt.tz_localize(None).dt.normalize()
    e = leer("SELECT partido_id, lado, amarillas AS amarillas_espn, corners, tapadas, tiros_arco FROM estadisticas_equipo")
    e = e.merge(leer("SELECT * FROM amarillas_previas"), on=["partido_id", "lado"], how="left")
    e["amarillas"] = e["amarillas_espn"] + e["previas"]
    rival = e[["partido_id", "lado", "tiros_arco"]].assign(lado=e["lado"].map({"local": "visita", "visita": "local"}))
    e = e.merge(rival.rename(columns={"tiros_arco": "tiros_rival"}), on=["partido_id", "lado"], how="left")
    d = e.merge(p, on="partido_id").merge(leer("SELECT partido_id, arbitro, publico FROM arbitro_publico"), on="partido_id", how="left")
    es_local = d["lado"] == "local"
    d["equipo"] = d["local"].where(es_local, d["visita"]).map(canonico)
    d["rival"] = d["visita"].where(es_local, d["local"]).map(canonico)
    d["loc"] = np.where(es_local, 0.5, -0.5)
    d["sin_publico"] = ((d["publico"] == 0) | (d["publico"].isna() & d["dia"].between(*CERRADO))).astype(float)
    return d.sort_values(["dia", "partido_id", "lado"]).reset_index(drop=True)


# ---------------------------------------------------------------- modelo
def ajustar(x: np.ndarray, y: np.ndarray, w: np.ndarray, castigo: np.ndarray, b: np.ndarray | None = None) -> np.ndarray:
    """Poisson con peso por fila y ridge por coeficiente (Newton). La primera columna de `x` es el intercepto."""
    if b is None:
        b = np.zeros(x.shape[1])
        b[0] = np.log(max(np.average(y, weights=w), 0.05))
    for _ in range(50):
        mu = np.exp(np.clip(x @ b, -5, 5))
        paso = np.linalg.solve((x * (w * mu)[:, None]).T @ x + np.diag(castigo), x.T @ (w * (y - mu)) - castigo * b)
        b = b + np.clip(paso, -1, 1)
        if np.abs(paso).max() < 1e-7:
            break
    return b


def dispersion(y: np.ndarray, mu: np.ndarray, w: np.ndarray) -> float:
    """alfa de la binomial negativa (varianza = mu + alfa·mu²), por momentos. 0 = Poisson."""
    return max(0.0, float((w * ((y - mu) ** 2 - mu)).sum() / (w * mu ** 2).sum()))


def distribucion(mu, alfa):
    mu, alfa = np.asarray(mu, float), np.asarray(alfa, float)
    # Con alfa casi 0 la binomial negativa es una Poisson, y así se calcula sin perder precisión.
    r = 1 / np.maximum(alfa, 1e-6)
    return stats.nbinom(r, r / (r + mu))


def log_loss(y, mu, alfa) -> np.ndarray:
    return -np.where(np.asarray(alfa) > 1e-6, distribucion(mu, alfa).logpmf(y), stats.poisson(mu).logpmf(y))


def rango(mu, alfa, cubre: float = 0.8) -> tuple[np.ndarray, np.ndarray]:
    d = distribucion(mu, alfa)
    return d.ppf((1 - cubre) / 2), d.ppf((1 + cubre) / 2)


def matriz(d: pd.DataFrame, rival=True, localia=True, arbitro=False, sin_publico=False) -> tuple[np.ndarray, np.ndarray]:
    """(x, qué columnas llevan ridge)."""
    equipos = sorted(set(d["equipo"]) | set(d["rival"]))
    columnas = [np.ones((len(d), 1)), d[["loc"]].to_numpy() * localia]
    libres = [False, not localia]   # una columna de ceros necesita ridge para que haya solución
    if sin_publico:
        columnas.append((d["loc"] * d["sin_publico"]).to_numpy()[:, None])
        libres.append(True)
    grupos = [("equipo", equipos)] + ([("rival", equipos)] if rival else [])
    if arbitro:
        grupos.append(("arbitro", sorted(d["arbitro"].dropna().unique())))
    for c, valores in grupos:
        columnas.append((d[c].to_numpy()[:, None] == np.array(valores, dtype=object)[None, :]).astype(float))
        libres += [True] * len(valores)
    return np.hstack(columnas), np.array(libres)


def pesos(dias: np.ndarray, hoy, vida: float | None) -> np.ndarray:
    return np.ones(len(dias)) if vida is None else 0.5 ** ((hoy - dias) / np.timedelta64(1, "D") / vida)


def predecir(d: pd.DataFrame, objetivo: str, vida, ridge, desde: int, poisson=False, tiros_liga=TIROS_LIGA, **forma) -> pd.DataFrame:
    """mu y alfa de cada fila desde la temporada `desde`, usando solo días anteriores. `objetivo` "tapadas": a través de
    los tiros al arco del rival."""
    por_tiros = objetivo == "tapadas"
    y = d["tiros_rival" if por_tiros else objetivo].to_numpy(float)
    tapadas, dias = d["tapadas"].to_numpy(float), d["dia"].to_numpy()
    x, con_ridge = matriz(d, **forma)
    castigo, b = np.where(con_ridge, float(ridge), 1e-6), None
    equipo = pd.Categorical(d["equipo"]).codes
    mu, alfa = np.full(len(d), np.nan), np.full(len(d), np.nan)
    for hoy in np.unique(dias[d["temporada"].to_numpy() >= desde]):
        n = np.searchsorted(dias, hoy)   # las filas están en orden de día: [0, n) son todas anteriores
        w = pesos(dias[:n], hoy, vida)
        k = w > 0.005
        b = ajustar(x[:n][k], y[:n][k], w[k], castigo, b)
        hoy_ = slice(n, np.searchsorted(dias, hoy, side="right"))
        m = np.exp(x[hoy_] @ b)
        alfa[hoy_] = 0 if poisson else dispersion(y[:n][k], np.exp(x[:n][k] @ b), w[k])
        if por_tiros:
            t = np.bincount(equipo[:n], w * tapadas[:n], minlength=equipo.max() + 1)
            s = np.bincount(equipo[:n], w * y[:n], minlength=equipo.max() + 1)
            liga = t.sum() / s.sum()
            m = m * ((t + tiros_liga * liga) / (s + tiros_liga))[equipo[hoy_]]
        mu[hoy_] = m
    return pd.DataFrame({"mu": mu, "alfa": alfa})


def promedios(y: np.ndarray, w: np.ndarray, loc: np.ndarray, equipo: np.ndarray, n: int, simple: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """Las dos bases como tablas [equipo, 0 = visita o 1 = local]: el promedio de la liga y el de cada equipo."""
    general = np.average(y, weights=w)
    lado = np.array([general] * 2) if simple else np.array([np.average(y[loc == v], weights=w[loc == v]) for v in (0, 1)])
    suma, peso, partidos = (np.bincount(equipo, v, minlength=n) for v in (w * y, w, np.ones(len(y))))
    propio = np.where(partidos >= MINIMO_BASE, suma / np.maximum(peso, 1e-12), general)
    return np.tile(lado, (n, 1)), np.maximum(propio[:, None] * lado / general, 0.05)


def bases(d: pd.DataFrame, objetivo: str, desde: int, simple: bool = False) -> dict[str, pd.DataFrame]:
    """Promedio de la liga y del equipo con los días anteriores. `simple`: sin separar local y visita ni pesar por fecha."""
    y, dias, loc = d[objetivo].to_numpy(float), d["dia"].to_numpy(), (d["loc"] > 0).to_numpy().astype(int)
    equipo = pd.Categorical(d["equipo"]).codes
    r = {b: np.full((len(d), 2), np.nan) for b in ("liga", "equipo")}
    for hoy in np.unique(dias[d["temporada"].to_numpy() >= desde]):
        n = np.searchsorted(dias, hoy)
        hoy_ = slice(n, np.searchsorted(dias, hoy, side="right"))
        w = pesos(dias[:n], hoy, None if simple else VIDA_BASE)
        for b, tabla in zip(r, promedios(y[:n], w, loc[:n], equipo[:n], equipo.max() + 1, simple)):
            r[b][hoy_, 0] = tabla[equipo[hoy_], loc[hoy_]]
            r[b][hoy_, 1] = dispersion(y[:n], tabla[equipo[:n], loc[:n]], w)
    return {b: pd.DataFrame(v, columns=["mu", "alfa"]) for b, v in r.items()}


class Vigente:
    """La especificación principal de una estadística entrenada con todos los días de `d`, para partidos que no se han jugado.
    Es el mismo cálculo de `predecir` y `bases`, con el peso contado desde el último día con partidos: así una predicción
    cambia solo si hay datos nuevos. Un equipo sin datos queda en el promedio de la liga, ajustado por localía y rival."""

    def __init__(self, d: pd.DataFrame, estadistica: str, temporada: int, hoy=None):
        f, objetivo, _ = filas_de(d, estadistica, {})
        torneos = [t for t in ELEGIDO[estadistica] if t <= temporada]
        self.vida, self.ridge = ELEGIDO[estadistica][max(torneos)] if torneos else INICIAL
        dias, y, loc = f["dia"].to_numpy(), f[objetivo].to_numpy(float), (f["loc"] > 0).to_numpy().astype(int)
        self.hasta = f["dia"].max()
        hoy = np.datetime64(self.hasta if hoy is None else hoy)
        x, con_ridge = matriz(f)
        w = pesos(dias, hoy, self.vida)
        k = w > 0.005
        b = ajustar(x[k], y[k], w[k], np.where(con_ridge, float(self.ridge), 1e-6))
        self.alfa = round(dispersion(y[k], np.exp(x[k] @ b), w[k]), 6)
        b = b.round(6)   # la página recibe estos mismos números
        equipos = sorted(set(f["equipo"]) | set(f["rival"]))
        self.base, self.local = float(b[0]), float(b[1])
        self.equipo = dict(zip(equipos, b[2:2 + len(equipos)].tolist()))
        self.rival = dict(zip(equipos, b[2 + len(equipos):].tolist()))
        # Partidos con dato en los dos años anteriores al último día: dice si el equipo tiene pocos datos recientes.
        self.recientes = f[f["dia"] > self.hasta - pd.Timedelta(days=730)]["equipo"].value_counts().to_dict()

        codigo, w = f["equipo"].map({e: i for i, e in enumerate(equipos)}).to_numpy(), pesos(dias, hoy, VIDA_BASE)
        self._bases = {}
        for nombre, tabla in zip(("liga", "equipo"), promedios(y, w, loc, codigo, len(equipos))):
            self._bases[nombre] = (dict(zip(equipos, tabla)), dispersion(y, tabla[codigo, loc], w))
        self._sin_datos = self._bases["liga"][0][equipos[0]]   # para un equipo nuevo, las dos bases son la de la liga

    def esperados(self, local: str, visita: str) -> tuple[float, float]:
        una = lambda e, r, loc: float(np.exp(self.base + self.local * loc + self.equipo.get(e, 0) + self.rival.get(r, 0)))
        return una(local, visita, 0.5), una(visita, local, -0.5)

    def rangos(self, local: str, visita: str) -> list[tuple[int, int]]:
        """[(mínimo, máximo) del local, ídem de la visita]."""
        return [tuple(int(v) for v in rango(mu, self.alfa)) for mu in self.esperados(local, visita)]

    def de_base(self, nombre: str, local: str, visita: str) -> tuple[float, float, float]:
        """(local, visita, dispersión) según el promedio de la "liga" o del "equipo"."""
        tabla, alfa = self._bases[nombre]
        return float(tabla.get(local, self._sin_datos)[1]), float(tabla.get(visita, self._sin_datos)[0]), alfa


# ---------------------------------------------------------------- elegir y medir
def filas_de(d: pd.DataFrame, estadistica: str, cambios: dict) -> tuple[pd.DataFrame, str, str]:
    """(filas con dato, qué se predice, qué se le pide a `predecir`)."""
    objetivo = cambios.get("objetivo", estadistica)
    if estadistica == "tapadas":
        d = d.dropna(subset=["tapadas", "tiros_rival"])
        if not cambios.get("raros"):
            d = d[d["tapadas"] <= d["tiros_rival"]]
    return d.dropna(subset=[objetivo]).reset_index(drop=True), objetivo, objetivo


def elegir_por_anio(perdidas: np.ndarray, temporadas: np.ndarray, anios: list[int], inicial: int) -> dict[int, int]:
    """Para cada año, la opción (columna) con menor pérdida total en los años anteriores."""
    return {a: int(perdidas[temporadas < a].sum(0).argmin()) if (temporadas < a).any() else inicial for a in anios}


def _tarea(args) -> np.ndarray:
    d, objetivo, vida, ridge, cambios = args
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    opciones = {k: v for k, v in cambios.items() if k in ("poisson", "tiros_liga", "rival", "localia", "arbitro", "sin_publico")}
    if cambios.get("directo"):
        d, objetivo = d.assign(directo=d["tapadas"]), "directo"
    return predecir(d, objetivo, vida, ridge, DESDE, **opciones).to_numpy()


def evaluar(d: pd.DataFrame, pool, estadisticas=tuple(VARIANTES)) -> dict[tuple[str, str], pd.DataFrame]:
    """{(estadística, variante): filas con la predicción del modelo, ya elegido año por año, y las de las bases}."""
    trabajos = []
    for e in estadisticas:
        for v, cambios in VARIANTES[e].items():
            filas, objetivo, pedir = filas_de(d, e, cambios)
            rejilla = [(vida, ridge) for vida in cambios.get("vidas", VIDAS) for ridge in cambios.get("ridges", RIDGES)]
            trabajos.append((e, v, filas, objetivo, rejilla, [pool.submit(_tarea, (filas, pedir, *g, cambios)) for g in rejilla]))
    salida = {}
    for e, v, filas, objetivo, rejilla, futuros in trabajos:
        p = np.stack([f.result() for f in futuros], axis=1)   # fila × opción × (mu, alfa)
        dentro = (filas["temporada"] >= DESDE).to_numpy()
        r, p = filas[dentro].reset_index(drop=True), p[dentro]
        y, t = r[objetivo].to_numpy(float), r["temporada"].to_numpy()
        perdidas = np.column_stack([log_loss(y, p[:, k, 0], p[:, k, 1]) for k in range(len(rejilla))])
        inicial = rejilla.index(INICIAL) if INICIAL in rejilla else 0
        elegido = elegir_por_anio(perdidas, t, sorted(set(t)), inicial)
        k = np.array([elegido[a] for a in t])
        r = r[["partido_id", "dia", "temporada", "equipo", "rival", "lado", "sin_publico"]].assign(y=y, mu=p[np.arange(len(r)), k, 0], alfa=p[np.arange(len(r)), k, 1])
        for simple in (False, True):
            for b, q in bases(filas, objetivo, DESDE, simple).items():
                q = q[dentro].reset_index(drop=True)
                r[f"{b}{'_simple' if simple else ''}_mu"], r[f"{b}{'_simple' if simple else ''}_alfa"] = q["mu"], q["alfa"]
        r.attrs.update(rejilla=rejilla, elegido={int(a): rejilla[i] for a, i in elegido.items()}, perdidas=perdidas)
        salida[e, v] = r
    return salida


def bootstrap(dif: np.ndarray, dias, nivel: float = 95, n: int = 10_000, semilla: int = 0) -> tuple[float, float, float]:
    """Media de `dif` e intervalo, remuestreando fechas completas (igual que comparar.ic_bootstrap, con otro nivel)."""
    g = pd.DataFrame({"d": dif, "dia": list(dias)}).groupby("dia")["d"].agg(["sum", "size"]).to_numpy()
    i = np.random.default_rng(semilla).integers(0, len(g), (n, len(g)))
    m = g[i, 0].sum(1) / g[i, 1].sum(1)
    return float(dif.mean()), *(float(np.percentile(m, q)) for q in ((100 - nivel) / 2, (100 + nivel) / 2))


def contra_principal(r: pd.DataFrame, principal: pd.DataFrame) -> dict:
    """Log loss de la variante menos el de la principal, en las filas que comparten y si predicen lo mismo."""
    r, principal = r.copy(), principal.copy()
    r.attrs, principal.attrs = {}, {}   # pandas no sabe unir tablas con arreglos en attrs
    m = r.merge(principal, on=["partido_id", "lado"], suffixes=("", "_p"))
    if not len(m) or (m["y"] != m["y_p"]).any():
        return {}
    d, lo, hi = bootstrap((log_loss(m["y"], m["mu"], m["alfa"]) - log_loss(m["y"], m["mu_p"], m["alfa_p"])), m["dia"])
    return {"d_ll_principal": d, "d_ll_principal_lo": lo, "d_ll_principal_hi": hi}


def resumir(estadistica: str, variante: str, r: pd.DataFrame, periodo: str) -> dict:
    ll = lambda c="": log_loss(r["y"], r[f"{c}mu"], r[f"{c}alfa"])
    ea = lambda c="": (r["y"] - r[f"{c}mu"]).abs().to_numpy()
    abajo, arriba = rango(r["mu"], r["alfa"])
    f = {"estadistica": estadistica, "variante": variante, "periodo": periodo, "n": len(r), "log_loss": ll().mean(), "eam": ea().mean(),
         "cubre_80": ((r["y"] >= abajo) & (r["y"] <= arriba)).mean(), "ancho_80": (arriba - abajo).mean()}
    for b in ("liga", "equipo", "liga_simple", "equipo_simple"):
        dif, difea = ll() - ll(b + "_"), ea() - ea(b + "_")
        f |= {f"log_loss_{b}": ll(b + "_").mean(), f"eam_{b}": ea(b + "_").mean()}
        for nombre, x in (("ll", dif), ("eam", difea)):
            _, lo, hi = bootstrap(x, r["dia"])
            f |= {f"d_{nombre}_{b}": x.mean(), f"d_{nombre}_{b}_lo": lo, f"d_{nombre}_{b}_hi": hi}
        _, f[f"d_ll_{b}_lo_aj"], f[f"d_ll_{b}_hi_aj"] = bootstrap(dif, r["dia"], NIVEL)
    return f


def supera_validacion(f) -> bool:
    return bool(f["d_ll_liga_hi_aj"] < 0 and f["d_ll_equipo_hi_aj"] < 0)


def supera_prueba(f) -> bool:
    return bool(all(f[f"d_ll_{b}"] < 0 and f[f"d_eam_{b}"] <= 0 for b in ("liga", "equipo")))


def mostrar(t: pd.DataFrame) -> None:
    ic = lambda f, c, lo="_lo", hi="_hi": f"{f[c]:+.4f} [{f[c + lo]:+.4f}, {f[c + hi]:+.4f}]"
    for (e, periodo), g in t.groupby(["estadistica", "periodo"], sort=False):
        print(f"\n{e} · {periodo}")
        print(pd.DataFrame([{"variante": f["variante"], "n": f["n"], "LL": round(f["log_loss"], 4), "LL liga": round(f["log_loss_liga"], 4),
                             "LL equipo": round(f["log_loss_equipo"], 4), "Δ liga [95 %]": ic(f, "d_ll_liga"), "Δ equipo [95 %]": ic(f, "d_ll_equipo"),
                             "Δ principal [95 %]": "otra cuenta" if pd.isna(f["d_ll_principal"]) else ic(f, "d_ll_principal"),
                             "EAM": round(f["eam"], 3), "liga": round(f["eam_liga"], 3), "equipo": round(f["eam_equipo"], 3),
                             "cubre 80 %": round(f["cubre_80"], 3)} for f in g.to_dict("records")]).to_string(index=False))


def correr(hasta: int, periodos: dict[str, list[int]]) -> tuple[pd.DataFrame, dict]:
    d = cargar(hasta)
    with ProcessPoolExecutor(max(1, min(8, (os.cpu_count() or 2) - 2))) as pool:
        res = evaluar(d, pool)
    del_periodo = lambda r, a: r[r["temporada"].isin(a)].reset_index(drop=True)
    t = pd.DataFrame([resumir(e, v, del_periodo(r, a), p) | contra_principal(del_periodo(r, a), del_periodo(res[e, "principal"], a))
                      for (e, v), r in res.items() for p, a in periodos.items()])
    return t, res


def validar() -> None:
    anios = list(range(MEDIR, PRUEBA))
    t, res = correr(PRUEBA - 1, {f"{MEDIR}–{PRUEBA - 1}": anios} | {str(a): [a] for a in anios})
    t.round(5).to_csv(VALIDACION_CSV, index=False)
    mostrar(t[t["periodo"] == f"{MEDIR}–{PRUEBA - 1}"])
    mostrar(t[(t["variante"] == "principal") & (t["periodo"] != f"{MEDIR}–{PRUEBA - 1}")])
    for (e, v), r in res.items():
        if v == "principal":
            f = t[(t["estadistica"] == e) & (t["variante"] == v)].iloc[0]
            print(f"\n{e}: (vida media, ridge) por año {r.attrs['elegido']}")
            en = (r["temporada"] >= DESDE).to_numpy()
            print("  log loss 2019–2025 de cada opción:", {g: round(float(x), 4) for g, x in zip(r.attrs["rejilla"], r.attrs["perdidas"][en].mean(0))})
            print(f"  intervalo ajustado ({NIVEL:.2f} %): liga [{f['d_ll_liga_lo_aj']:+.4f}, {f['d_ll_liga_hi_aj']:+.4f}], "
                  f"equipo [{f['d_ll_equipo_lo_aj']:+.4f}, {f['d_ll_equipo_hi_aj']:+.4f}] → {'le gana' if supera_validacion(f) else 'NO le gana'} a las dos bases")


def probar() -> None:
    if PRUEBA_CSV.exists():
        sys.exit(f"{PRUEBA} ya se midió: {PRUEBA_CSV}. No se repite.")
    if not VALIDACION_CSV.exists():
        sys.exit("Primero: python src/conteos.py validar")
    t, res = correr(PRUEBA, {str(PRUEBA): [PRUEBA]})
    t.round(5).to_csv(PRUEBA_CSV, index=False)
    mostrar(t)
    v = pd.read_csv(VALIDACION_CSV)
    for e in VARIANTES:
        principal = lambda x: x[(x["estadistica"] == e) & (x["variante"] == "principal")].iloc[0]
        a, b = supera_validacion(principal(v)), supera_prueba(principal(t))
        print(f"{e}: validación {'sí' if a else 'no'}, {PRUEBA} {'sí' if b else 'no'} → {'SE PUEDE PUBLICAR' if a and b else 'queda como estadística'}"
              f" (opción de {PRUEBA}: {res[e, 'principal'].attrs['elegido'][PRUEBA]})")


def localia() -> None:
    """Razón local/visita con y sin público, hasta 2025."""
    d = cargar(PRUEBA - 1)
    for e in VARIANTES:
        filas, objetivo, _ = filas_de(d, e, {})
        g = filas.pivot(index=["partido_id", "dia", "sin_publico"], columns="lado", values=objetivo).dropna().reset_index()
        dias = g["dia"].unique()
        por_dia = g.groupby(["dia", "sin_publico"])[["local", "visita"]].sum().unstack(fill_value=0).reindex(dias).to_numpy()   # local con, sin; visita con, sin
        razon = lambda s: (s[..., 0] / s[..., 2], s[..., 1] / s[..., 3])
        con, sin = razon(por_dia.sum(0))
        i = np.random.default_rng(0).integers(0, len(dias), (10_000, len(dias)))
        bc, bs = razon(por_dia[i].sum(1))
        lo, hi = np.percentile(np.log(bs) - np.log(bc), [2.5, 97.5])
        print(f"{e}: local/visita con público {con:.3f} ({int((g['sin_publico'] == 0).sum())} partidos), sin público {sin:.3f} "
              f"({int((g['sin_publico'] == 1).sum())}); razón entre ambas {sin / con:.3f} [{np.exp(lo):.3f}, {np.exp(hi):.3f}]")


def _perdida(args) -> float:
    d, objetivo, vida, ridge = args
    p, dentro = predecir(d, objetivo, vida, ridge, DESDE), (d["temporada"] >= DESDE).to_numpy()
    return float(log_loss(d[objetivo], p["mu"], p["alfa"])[dentro].sum())


def elegir(anio: int) -> None:
    """La opción de REJILLA con menor log loss desde 2019 hasta el año anterior a `anio`: la misma regla de la validación."""
    d = cargar(anio - 1)
    with ProcessPoolExecutor(max(1, min(8, (os.cpu_count() or 2) - 2))) as pool:
        for e in ELEGIDO:
            f, objetivo, _ = filas_de(d, e, {})
            perdidas = list(pool.map(_perdida, [(f, objetivo, *g) for g in REJILLA]))
            print(f'"{e}": {{{anio}: {REJILLA[int(np.argmin(perdidas))]}}}')


if __name__ == "__main__":
    ordenes = {"validar": validar, "probar": probar, "localia": localia}
    if len(sys.argv) == 2 and sys.argv[1] in ordenes:
        ordenes[sys.argv[1]]()
    elif len(sys.argv) == 3 and sys.argv[1] == "elegir":
        elegir(int(sys.argv[2]))
    else:
        print(__doc__)
