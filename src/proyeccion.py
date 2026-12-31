"""Proyección de la temporada siguiente de cada jugador: goles por 90 minutos, minutos y goles totales.

ESPECIFICACIÓN Y REGLA, escritas antes de medir (22 de diciembre de 2026)

Qué se predice. Con lo jugado hasta el final de la temporada T−1, para cada jugador en T: (a) sus goles por 90 minutos, (b) sus
minutos, aparte, y (c) sus goles totales, que salen de juntar los dos. Los goles de penal cuentan; los autogoles, no.

Parte simple. Tasa por 90 acercada al promedio de su puesto:
    tasa = (goles + κ · promedio del puesto) / (partidos de 90 minutos + κ)
Variables que se agregan de a una, en este orden, sobre lo que haya quedado antes:
    forma     cada partido pesa 0,5^(días / vida): los recientes cuentan más
    arco      los goles se mezclan con los que se esperan de sus tiros al arco. Los tiros al arco se corrigen por año, porque
              entre 2021 y 2024 ESPN deja varios sin jugador; un partido sin el dato usa solo los goles
    edad      factor según la edad, medido en los cambios de temporada anteriores a T
    equipo    los goles pasados se miden contra la fuerza de su equipo, y la tasa se lleva a la fuerza del equipo de T
    época     factor por trimestre del año para toda la liga; después, por jugador y muy acercado a 1

Bases. Promedio del puesto; promedio histórico del jugador; su última temporada; modelo de goleadores actual
(src/goleadores.py, llevado a goles por 90). Las dos del jugador usan un piso, porque una tasa de 0 daría una pérdida
infinita; el piso se elige con los mismos datos y del mismo modo que lo demás.

Validación. Móvil: para T de 2020 a 2025 todo (promedios, κ, vida, mezcla, curva de edad, piso) sale de temporadas anteriores
a T. Los valores de T se eligen con las temporadas de 2018 a T−1. Medida principal: log loss de Poisson por jugador y temporada,
dados sus minutos reales, sin arqueros. Además: binomial negativa y error absoluto. Intervalos del 95 %: bootstrap de jugadores.

Regla para una variable. Se queda solo si, en 2020–2025, (1) baja el log loss, (2) el intervalo completo de la diferencia queda
bajo 0 y (3) mejora en 4 o más de las 6 temporadas. Se prueban varias, así que alguna podría pasar por suerte: por eso no
basta con bajar el promedio.
Regla para el modelo. Se acepta solo si gana a las cuatro bases con (1) y (2). Si no, se informa que no las supera.
2026 se usa una vez, al final. Es una prueba ya mirada: sus goles se conocían y otros modelos del proyecto la usaron.

Tiros al arco, repetición. Además de corregir por año, la prueba se repite de dos formas: tratando 2021–2024 como "sin dato"
de tiros, y sacando esas cuatro temporadas completas (quedan 2019, 2020 y 2025 para medir). La conclusión vale solo si no cambia.

Minutos. Dos partes, medidas en las temporadas anteriores a T: probabilidad de seguir en Primera y parte de los minutos posibles
si sigue. Base: los mismos minutos de la temporada pasada, llevados a la cantidad de partidos de T. Medida: error absoluto.

Rango del 80 %. Sale de la dispersión de los goles y de la de los minutos. Como los goles son números enteros, un rango nunca
acierta exactamente 80 %: se informa también cuánto espera acertar el propio modelo.
    Cambio del mismo día, después de medir 2020–2025 y antes de usar 2026: el rango era el central (del 10 % al 90 %) y acertaba
    92 %, porque con pocos goles los bordes se llevan mucho. Ahora es el tramo más corto que junta 80 %. Además se mide el
    acierto repartiendo los bordes, que sí debe dar cerca de 80 %.

Rango de los goles por 90, segunda versión. Regla escrita antes de medirla (22 de diciembre de 2026). El actual usa la misma
dispersión para todos: su ancho relativo no depende de cuánto ha jugado cada uno. El nuevo la calcula por jugador:
    dispersión = h + v + h·v,   con h = 1 / (goles previos + κ · promedio del puesto)
h es lo que falta saber por su historial: la varianza relativa de una Gamma con esos goles más los que aporta el puesto. v es la
variación de un año a otro, igual para todos; se elige para cada T con las temporadas de 2018 a T−1, sobre los mismos casos y con
la misma medida (log loss de binomial negativa) con que se elige la dispersión actual. La tasa central no cambia.
Se adopta solo si en 2020–2025, en jugadores de campo con 900 minutos previos o más (a los demás no se les muestra rango):
    (1) baja el log loss de binomial negativa, con el intervalo completo bajo 0 y mejora en 4 de las 6 temporadas, y
    (2) la distancia media entre el acierto (repartiendo los bordes) y 80 %, en los seis grupos, no es mayor que la del actual.
Los grupos: 900–2.000, 2.000–5.000 y más de 5.000 minutos previos; defensas, medios y delanteros. Si no, queda el actual.
2026 solo se informa, como prueba ya mirada.
    Resultado: se adopta. −0,0108 [−0,0168, −0,0049], mejora en 6 de 6, y la distancia a 80 % baja de 2,6 a 2,1 puntos. En 2026
    el log loss queda igual: +0,0002 [−0,0158, +0,0172].

Quiénes. Tasa: los que juegan en T y tenían minutos antes en Primera; de los nuevos no hay historial y no se comparan. Totales:
todos los que jugaron en T−1, también los que dejaron la liga, que cuentan con 0 minutos y 0 goles; sin arqueros. Quien pasó a
un equipo sin alineaciones (Santiago Wanderers 2020) es "sin dato", no alguien que se fue.
El equipo de T se toma como conocido (el de su primer partido), igual que los minutos en (a): en la práctica sale de los fichajes.
El puesto de quien nunca fue titular sale de su ficha de hoy.

Uso:
    python src/proyeccion.py validar            # 2020–2025: bases, variables, tiros al arco sin 2021–2024 y minutos
    python src/proyeccion.py final              # 2026, una vez, con lo que quedó
    python src/proyeccion.py rango              # el rango de los goles por 90: igual para todos o según el historial
    python src/proyeccion.py proyectar [N]      # temporada siguiente
    python src/proyeccion.py exportar           # genera web/jugadores.js, para "Comparar jugadores"
"""
import json
import sys
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import betainc
from scipy.stats import gamma, nbinom, poisson

import jugadores
from db import RAIZ, leer
from goleadores import DURACION, Goleadores, puesto
from modelo import ModeloDixonColes, cargar_partidos
from nombres import OTROS_NOMBRES, clave_jugador, persona
from torneo import TEMPORADA, equipos_torneo

PRIMERA, VALIDAR, FINAL = 2018, range(2020, 2026), 2026     # primera temporada con historial, las de validación y la final
CAMPO = ["Defensa", "Medio", "Delantero"]
PUESTOS = ["Arquero", *CAMPO]
KAPPAS = [3, 5, 8, 12, 18, 27, 40]
VIDAS = [None, 1460, 730, 365, 180]
MEZCLAS = [0.0, 0.25, 0.5, 0.75, 1.0]
FUERZAS = [0.0, 0.25, 0.5, 0.75, 1.0]
PISOS = [0.005, 0.01, 0.02, 0.03, 0.05, 0.08]
DISPERSIONES = [0.0, 0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5]
VARIACIONES = [0.0, 0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5]    # de un año a otro, para el rango según el historial
PRIOR_EPOCA = 100          # goles con que el factor de cada trimestre se acerca a 1
FRENO_JUGADOR = [5, 10, 20, 50, 100]      # ídem por jugador, en goles esperados; sin factor también es una opción
PRIOR_EQUIPO = 10          # partidos con que la fuerza de un equipo se acerca al promedio
RIDGE_EDAD = 5.0
SUBCONTADOS = frozenset(range(2021, 2025))     # temporadas con tiros al arco sin jugador
PISO_GOLES = 0.1           # goles mínimos que se esperan con la base "los mismos goles", por lo mismo que PISOS
MINIMO = 900               # con menos minutos en las últimas RECIENTES temporadas se muestra "pocos datos"
RECIENTES = 3
REMUESTRAS = 4000
SALIDA = RAIZ / "web" / "jugadores.js"
RAREZA = 0.10              # los goles del último año llaman la atención si tantos, o tan pocos, eran menos probables que esto
# Los goles de un año, dados los minutos, que cayeron en su rango del 80 % en 2020–2025, repartiendo los bordes (`python src/proyeccion.py
# rango`). Ese rango suma el azar de un año al del nivel, que es el que dibuja la página: el nivel no se observa.
ACIERTO_RANGO = 0.794


@dataclass(frozen=True)
class Receta:
    kappa: float = 12
    vida: int | None = None
    mezcla: float = 0.0
    edad: bool = False
    fuerza: float = 0.0
    club: str = "nuevo"        # "nuevo": la tasa se lleva al equipo de T; "ultimo": al de T−1
    epoca: bool = False
    freno: float | None = None  # época por jugador


# ---------------------------------------------------------------- datos
def sin_alineacion(d: pd.DataFrame) -> set[tuple[str, int]]:
    """(jugador, temporada) de quienes no aparecen en una temporada, pero a la siguiente juegan en un equipo que en ella no tenía
    alineaciones: pueden haber jugado, no se sabe."""
    con = d["minutos"].notna().groupby([d["temporada"], d["equipo"]]).mean()
    salida = set()
    for t, equipo in con[con < 0.5].index:
        despues = set(d.loc[(d["temporada"] == t + 1) & (d["equipo"] == equipo), "jugador_id"])
        salida |= {(i, t) for i in despues - set(d.loc[d["temporada"] == t, "jugador_id"])}
    return salida


class Datos:
    """Las filas de jugadores.cargar() en arreglos, y lo que se calcula una vez por temporada. Todo método que recibe `t` usa,
    de las temporadas `t` en adelante, solo quién jugó, cuántos minutos, cuándo y en qué equipo; nunca goles ni tiros."""

    def __init__(self, d: pd.DataFrame, partidos: pd.DataFrame, sin: frozenset = frozenset()):
        self.sin_minutos = {(i, t) for i, t in d.loc[d["minutos"].isna(), ["jugador_id", "temporada"]].itertuples(index=False)}
        self.sin_minutos |= sin_alineacion(d)
        d = d[d["minutos"].notna() & ~d["temporada"].isin(sin)].reset_index(drop=True)
        self.d, self.partidos, self.sin = d, partidos, sin
        self.ids = pd.Index(sorted(d["jugador_id"].unique()))
        self.n = len(self.ids)
        self.j = self.ids.get_indexer(d["jugador_id"])
        self.t = d["temporada"].to_numpy()
        self.e = d["minutos"].to_numpy(float) / 90
        self.g = d["goles"].to_numpy(float)
        self.dia = (d["fecha"] - pd.Timestamp("2017-01-01", tz="UTC")).dt.total_seconds().to_numpy() / 86400
        self.trimestre = (d["fecha"].dt.tz_convert("America/Santiago").dt.month.to_numpy() - 1) // 3
        self.arco = d["tiros_arco"].to_numpy(float)
        self.temporadas = [int(x) for x in sorted(d["temporada"].unique())]
        self.nombre = d.groupby("jugador_id")["jugador"].last().reindex(self.ids).to_numpy()
        nac = d.groupby("jugador_id")["nacimiento"].first().reindex(self.ids)
        self.nacimiento = ((nac - pd.Timestamp("2017-01-01", tz="UTC")).dt.total_seconds() / 86400).to_numpy(float)
        self.ficha = d.groupby("jugador_id")["puesto_ficha"].first().reindex(self.ids)
        self.equipos_siguientes: list[str] = []       # para proyectar una temporada que todavía no empieza
        self.club_siguiente: dict[str, str] = {}

    def suma(self, valores: np.ndarray, m: np.ndarray) -> np.ndarray:
        return np.bincount(self.j[m], weights=valores[m], minlength=self.n)

    @lru_cache(maxsize=None)
    def puestos(self, t: int) -> np.ndarray:
        """El puesto más frecuente como titular antes de `t`; si nunca fue titular, el de su ficha."""
        h = self.d[(self.t < t) & (self.d["titular"] == 1)]
        p = h.assign(p=h["posicion"].map(puesto)).dropna(subset=["p"]).groupby("jugador_id")["p"].agg(lambda s: s.value_counts().index[0])
        return p.reindex(self.ids).fillna(self.ficha).fillna("Medio").to_numpy(str)

    @lru_cache(maxsize=None)
    def club(self, t: int, cual: str) -> np.ndarray:
        """"nuevo": equipo de su primer partido en `t`; si no juega, el último que tuvo antes. "ultimo": siempre este."""
        ultimo = self.d[self.t < t].groupby("jugador_id")["equipo"].last().reindex(self.ids)
        if cual == "nuevo":
            ultimo = self.d[self.t == t].groupby("jugador_id")["equipo"].first().reindex(self.ids).fillna(ultimo)
            if t > self.temporadas[-1]:
                ultimo = pd.Series(self.club_siguiente, dtype=object).reindex(self.ids).fillna(ultimo)
        return ultimo.fillna("").to_numpy(str)

    @lru_cache(maxsize=None)
    def fuerza_pasada(self) -> np.ndarray:
        """Por fila: goles por partido de su equipo en esa temporada contra el promedio de la liga, acercado a 1."""
        e = self.d.drop_duplicates(["partido_id", "lado"])
        x = e.groupby(["temporada", "equipo"])["goles_equipo"].agg(["sum", "size"])
        liga = e.groupby("temporada")["goles_equipo"].mean()
        media = x.index.get_level_values("temporada").map(liga)
        f = (x["sum"] + PRIOR_EQUIPO * media) / (x["size"] + PRIOR_EQUIPO) / media
        return f.reindex(pd.MultiIndex.from_arrays([self.d["temporada"], self.d["equipo"]])).to_numpy(float)

    @lru_cache(maxsize=None)
    def dixon_coles(self, t: int) -> dict[str, float]:
        """{equipo de `t`: goles esperados por partido}, con el modelo de partidos entrenado solo con temporadas anteriores."""
        previos = self.partidos[(self.partidos["temporada"] < t) & ~self.partidos["temporada"].isin(self.sin)]
        torneo = self.partidos[self.partidos["temporada"] == t]
        equipos = sorted({*torneo["local"], *torneo["visita"]}) or self.equipos_siguientes
        m = ModeloDixonColes().entrenar(previos, t, equipos)
        return {e: float(np.mean([x for r in equipos if r != e for x in (m.goles_esperados(e, r)[0], m.goles_esperados(r, e)[1])])) for e in equipos}

    @lru_cache(maxsize=None)
    def correccion_arco(self) -> dict[int, float]:
        """Por temporada: tiros al arco de los equipos / los que tienen jugador."""
        con = self.d[self.d["tiros_arco"].notna() & self.d["arco_equipo"].notna()]
        equipo = con.drop_duplicates(["partido_id", "lado"]).groupby("temporada")["arco_equipo"].sum()
        return (equipo / con.groupby("temporada")["tiros_arco"].sum()).clip(lower=1).to_dict()

    @lru_cache(maxsize=None)
    def epoca(self, t: int) -> np.ndarray:
        """Factor de cada trimestre antes de `t`: goles por 90 contra los del año entero, acercado a 1."""
        m = self.t < t
        g, e = (np.bincount(self.trimestre[m], weights=x[m], minlength=4) for x in (self.g, self.e))
        return (g + PRIOR_EPOCA) / (e * g.sum() / e.sum() + PRIOR_EPOCA)

    @lru_cache(maxsize=None)
    def objetivo(self, t: int) -> np.ndarray:
        """Jugadores que se evalúan en `t`: con minutos en `t` y antes. Los arqueros se sacan al resumir."""
        return (self.suma(self.e, self.t == t) > 0) & (self.suma(self.e, self.t < t) > 0)


# ---------------------------------------------------------------- tasa por 90
@lru_cache(maxsize=None)
def _acumulado(D: Datos, t: int, vida, mezcla: float, fuerza: float, club: str, epoca: bool) -> tuple[np.ndarray, ...]:
    """Antes de `t`, por jugador: (goles, partidos de 90, promedio de su puesto, factor del equipo de `t`)."""
    m, pos = D.t < t, D.puestos(t)
    q = np.array([PUESTOS.index(p) for p in pos])
    w = np.ones(len(D.t)) if vida is None else 0.5 ** ((D.dia[m].max() - D.dia) / vida)
    g = D.g
    if mezcla:
        k = D.correccion_arco()
        arco = D.arco * np.array([k.get(x, 1.0) if x < t else np.nan for x in D.temporadas])[np.searchsorted(D.temporadas, D.t)]
        con, qf = m & ~np.isnan(arco), q[D.j]
        rinde = np.array([D.g[con & (qf == p)].sum() / max(arco[con & (qf == p)].sum(), 1.0) for p in range(len(PUESTOS))])
        g = np.where(con, (1 - mezcla) * D.g + mezcla * np.nan_to_num(arco) * rinde[qf], D.g)
    e = D.e
    if fuerza:
        e = e * D.fuerza_pasada() ** fuerza
    if epoca:
        e = e * D.epoca(t)[D.trimestre]
    G, E, puros = D.suma(w * g, m), D.suma(w * e, m), D.suma(w * D.g, m)
    media = np.array([puros[q == p].sum() / max(E[q == p].sum(), 1e-9) for p in range(len(PUESTOS))])
    factor = np.ones(D.n)
    if fuerza:
        f = D.dixon_coles(t)
        promedio = np.mean(list(f.values()))
        factor = np.array([f.get(c, promedio) / promedio for c in D.club(t, club)]) ** fuerza
    return G, E, media[q], factor


def _sin_edad(D: Datos, t: int, p: Receta) -> np.ndarray:
    """Tasa de cada jugador para `t`, sin el factor de edad ni el de época de `t`."""
    G, E, mu, factor = _acumulado(D, t, p.vida, p.mezcla, p.fuerza, p.club, p.epoca)
    return (G + p.kappa * mu) / (E + p.kappa) * factor


@lru_cache(maxsize=None)
def _edad(D: Datos, t: int) -> np.ndarray:
    """(edad al empezar `t` − 27) / 10; 0 si no se sabe."""
    en_t = D.dia[D.t == t]
    inicio = en_t.min() if len(en_t) else D.dia.max() + 60
    return np.nan_to_num(((inicio - D.nacimiento) / 365.25 - 27) / 10)


@lru_cache(maxsize=None)
def curva_edad(D: Datos, t: int, p: Receta) -> np.ndarray:
    """(b1, b2) del factor exp(b1·z + b2·z²), medidos en lo que pasó en las temporadas anteriores a `t`."""
    mu, y, z = [], [], []
    for s in (x for x in D.temporadas if PRIMERA <= x < t):
        o = D.objetivo(s) & (D.puestos(s) != "Arquero")
        mu.append((_sin_edad(D, s, p) * D.suma(D.e, D.t == s))[o]); y.append(D.suma(D.g, D.t == s)[o]); z.append(_edad(D, s)[o])
    if not mu:
        return np.zeros(2)
    mu, y, z = map(np.concatenate, (mu, y, z))
    X = np.column_stack([z, z ** 2])
    def perdida(b):
        m = mu * np.exp(X @ b)
        return (m - y * np.log(m)).sum() + RIDGE_EDAD * (b ** 2).sum(), X.T @ (m - y) + 2 * RIDGE_EDAD * b
    return minimize(perdida, np.zeros(2), jac=True, method="BFGS").x


def tasas(D: Datos, t: int, p: Receta) -> np.ndarray:
    tasa = _sin_edad(D, t, p)
    if p.edad:
        z = _edad(D, t)
        tasa = tasa * np.exp(np.column_stack([z, z ** 2]) @ curva_edad(D, t, p))
    return tasa


def esperados(D: Datos, t: int, p: Receta, bloques: bool = False) -> np.ndarray:
    """Goles esperados de cada jugador en `t` dados sus minutos; con `bloques`, una columna por trimestre."""
    m, tasa = D.t == t, tasas(D, t, p)
    E = np.column_stack([D.suma(D.e, m & (D.trimestre == b)) for b in range(4)])
    f = np.tile(D.epoca(t) if p.epoca else np.ones(4), (D.n, 1))
    if p.freno:
        # Lo que marcó de más o de menos en cada trimestre, contra lo esperado con su propia tasa, muy acercado a 1.
        h = D.t < t
        G, previo = (np.column_stack([D.suma(x, h & (D.trimestre == b)) for b in range(4)]) for x in (D.g, D.e))
        suyo = previo * f
        suyo = suyo * (G.sum(1) / np.maximum(suyo.sum(1), 1e-9))[:, None]
        f = f * (G + p.freno) / (suyo + p.freno)
    mu = tasa[:, None] * f * E
    return mu if bloques else mu.sum(1)


# ---------------------------------------------------------------- bases
def base_puesto(D: Datos, t: int, _=None) -> np.ndarray:
    m, pos = D.t < t, D.puestos(t)
    G, E = D.suma(D.g, m), D.suma(D.e, m)
    media = {q: G[pos == q].sum() / max(E[pos == q].sum(), 1e-9) for q in PUESTOS}
    return np.array([media[q] for q in pos])


def base_historico(D: Datos, t: int, piso: float) -> np.ndarray:
    m = D.t < t
    return np.maximum(D.suma(D.g, m) / np.maximum(D.suma(D.e, m), 1e-9), piso)


def base_ultima(D: Datos, t: int, piso: float) -> np.ndarray:
    """La última temporada en que jugó antes de `t`."""
    ultima = np.zeros(D.n)
    m = D.t < t
    np.maximum.at(ultima, D.j[m], D.t[m])
    m = m & (D.t == ultima[D.j])
    return np.maximum(D.suma(D.g, m) / np.maximum(D.suma(D.e, m), 1e-9), piso)


@lru_cache(maxsize=None)
def base_actual(D: Datos, t: int, _=None) -> np.ndarray:
    """El modelo de goleadores de la página: parte de los goles de su equipo × goles esperados del equipo por partido (con
    Dixon-Coles), llevado a 90 minutos con lo que suele estar en cancha. Quien cambia de equipo parte de lo típico de su puesto."""
    h = D.d[D.t < t]
    apar = h.assign(gt=h["goles_equipo"], titular=h["titular"].fillna(0))
    eqp = h.drop_duplicates(["partido_id", "lado"])[["partido_id", "equipo", "fecha"]].sort_values(["fecha", "partido_id"])
    g = Goleadores(apar, eqp).ajustar(h["fecha"].max() + DURACION + pd.Timedelta(seconds=1))
    parte = pd.Series(g.tasas(p_juega=None).to_numpy(), index=pd.MultiIndex.from_frame(g.jugadores[["jugador_id", "equipo"]]))
    club, pos, lam = D.club(t, "nuevo"), D.puestos(t), D.dixon_coles(t)
    suya = parte.reindex(pd.MultiIndex.from_arrays([D.ids, club])).to_numpy(float)
    suya = np.where(np.isnan(suya), pd.Series(pos).map(g.prior).fillna(0).to_numpy(float), suya)
    m = D.t < t
    por_partido = (D.suma(D.e, m) + 5 * D.e[m].mean()) / (D.suma(np.ones(len(D.e)), m) + 5)
    return np.maximum(suya * np.array([lam.get(c, np.mean(list(lam.values()))) for c in club]) / por_partido, 1e-3)


BASES = {"Promedio del puesto": (base_puesto, [None]), "Promedio histórico del jugador": (base_historico, PISOS),
         "Su última temporada": (base_ultima, PISOS), "Modelo de goleadores actual": (base_actual, [None])}


# ---------------------------------------------------------------- medidas
def ll_poisson(y: np.ndarray, mu: np.ndarray) -> np.ndarray:
    return -poisson.logpmf(y, np.maximum(mu, 1e-9))


def ll_nb(y: np.ndarray, mu: np.ndarray, alfa: float | np.ndarray) -> np.ndarray:
    """Varianza = media + alfa · media². `alfa`: una para todos o una por caso."""
    mu = np.maximum(mu, 1e-9)
    return ll_poisson(y, mu) if np.ndim(alfa) == 0 and alfa == 0 else -nbinom.logpmf(y, 1 / alfa, 1 / (1 + alfa * mu))


def intervalo(dif: np.ndarray, quien: np.ndarray, semilla: int = 2027) -> tuple[float, float]:
    """Intervalo del 95 % del promedio de `dif`, sorteando jugadores completos (con todas sus temporadas)."""
    _, k = np.unique(quien, return_inverse=True)
    s, n = np.bincount(k, weights=dif), np.bincount(k)
    veces = np.random.default_rng(semilla).multinomial(len(n), np.full(len(n), 1 / len(n)), size=REMUESTRAS)
    return tuple(float(x) for x in np.percentile(veces @ s / (veces @ n), [2.5, 97.5]))


def casos(D: Datos, t: int) -> pd.DataFrame:
    """Los jugadores evaluados en `t`, con lo que pasó de verdad. Solo aquí se leen los goles de `t`."""
    o, m = D.objetivo(t), D.t == t
    return pd.DataFrame({"k": np.flatnonzero(o), "t": t, "puesto": D.puestos(t)[o], "previos": 90 * D.suma(D.e, D.t < t)[o],
                         "e": D.suma(D.e, m)[o], "y": D.suma(D.g, m)[o]})


class Evaluacion:
    """Elige y mide recetas y bases sin mirar adelante: lo de cada temporada se elige con las anteriores."""

    def __init__(self, D: Datos):
        self.D, self._mu, self._casos = D, {}, {}

    def casos(self, t: int) -> pd.DataFrame:
        if t not in self._casos:
            self._casos[t] = casos(self.D, t)
        return self._casos[t]

    def mu(self, t: int, f, x) -> np.ndarray:
        """Goles esperados en `t` de los casos evaluados: f = None para una Receta, o una base."""
        clave = t, f, x
        if clave not in self._mu:
            c = self.casos(t)
            self._mu[clave] = esperados(self.D, t, x)[c["k"]] if f is None else f(self.D, t, x)[c["k"]] * c["e"].to_numpy()
        return self._mu[clave]

    def perdida(self, t: int, f, x) -> float:
        c = self.casos(t)
        campo = (c["puesto"] != "Arquero").to_numpy()
        return float(ll_poisson(c["y"].to_numpy(), self.mu(t, f, x))[campo].sum())

    def elegir(self, t: int, f, opciones: list):
        """La opción con menos pérdida entre 2018 y `t` − 1."""
        antes = [s for s in self.D.temporadas if PRIMERA <= s < t]
        return opciones[0] if len(opciones) == 1 or not antes else min(opciones, key=lambda x: sum(self.perdida(s, f, x) for s in antes))

    def correr(self, temporadas, f, opciones) -> pd.DataFrame:
        """Predicciones de cada temporada con la opción elegida para ella. `opciones`: lista, o función de `t` que la da."""
        partes = []
        for t in temporadas:
            lista = opciones(t) if callable(opciones) else opciones
            x = self.elegir(t, f, lista)
            c = self.casos(t).assign(mu=self.mu(t, f, x), opcion=str(x))
            alfa = dispersion(self, t, f, x)
            partes.append(c.assign(pois=ll_poisson(c["y"].to_numpy(), c["mu"].to_numpy()), nb=ll_nb(c["y"].to_numpy(), c["mu"].to_numpy(), alfa), alfa=alfa,
                                   error=(c["y"] - c["mu"]).abs()))
        return pd.concat(partes, ignore_index=True)


def comparar(nuevo: pd.DataFrame, viejo: pd.DataFrame, medida: str = "pois") -> dict:
    campo = (nuevo["puesto"] != "Arquero").to_numpy()
    dif = (nuevo[medida] - viejo[medida]).to_numpy()[campo]
    n = nuevo[campo]
    anios = pd.Series(dif).groupby(n["t"].to_numpy()).mean()
    bajo, alto = intervalo(dif, n["k"].to_numpy())
    return {"dif": float(dif.mean()), "bajo": bajo, "alto": alto, "mejora_en": int((anios < 0).sum()), "de": len(anios), "por_anio": anios.round(4).to_dict()}


def pasa(c: dict) -> bool:
    """La regla escrita arriba."""
    return c["dif"] < 0 and c["alto"] < 0 and c["mejora_en"] >= round(c["de"] * 4 / 6)


# ---------------------------------------------------------------- selección de variables
def con_kappa(recetas) -> list[Receta]:
    return [replace(r, kappa=k) for r in recetas for k in KAPPAS]


ETAPAS = [
    ("Forma reciente", lambda r: [replace(r, vida=v) for v in VIDAS]),
    ("Tiros al arco", lambda r: [replace(r, mezcla=m) for m in MEZCLAS]),
    ("Edad", lambda r: [replace(r, edad=True)]),
    ("Fuerza del equipo", lambda r: [replace(r, fuerza=f) for f in FUERZAS]),
]


def seleccionar(ev: Evaluacion, temporadas=VALIDAR, etapas=ETAPAS) -> tuple[list, dict, list[dict]]:
    """Agrega las variables de a una. Devuelve (funciones que quedaron, resultados de cada paso, resumen)."""
    quedan: list = []

    def recetas(funciones):
        lista = [Receta()]
        for f in funciones:
            lista = [x for r in lista for x in f(r)]
        return con_kappa(dict.fromkeys(lista))
    actual = ev.correr(temporadas, None, recetas(quedan))
    pasos, resumen = {"Parte simple": actual}, []
    for nombre, f in etapas:
        prueba = ev.correr(temporadas, None, recetas([*quedan, f]))
        c = comparar(prueba, actual) | {"variable": nombre}
        c["queda"] = pasa(c)
        resumen.append(c)
        pasos[nombre] = prueba
        if c["queda"]:
            quedan, actual = [*quedan, f], prueba
    pasos["Elegido"] = actual
    return recetas(quedan), pasos, resumen


def probar_epoca(ev: Evaluacion, recetas: list[Receta], temporadas=VALIDAR) -> dict[str, dict]:
    """Época del año: primero para toda la liga y después por jugador. Aquí la unidad es jugador, temporada y trimestre."""
    D, salida = ev.D, {}

    def filas(t, r):
        c = ev.casos(t)
        o = c["puesto"].to_numpy() != "Arquero"
        y = np.column_stack([D.suma(D.g, (D.t == t) & (D.trimestre == b)) for b in range(4)])[c["k"]][o]
        e = np.column_stack([D.suma(D.e, (D.t == t) & (D.trimestre == b)) for b in range(4)])[c["k"]][o]
        ll = ll_poisson(y, esperados(D, t, r, bloques=True)[c["k"]][o])
        return pd.DataFrame({"k": np.repeat(c["k"].to_numpy()[o], 4), "t": t, "puesto": "x", "pois": ll.ravel()})[e.ravel() > 0]
    elegida = {t: ev.elegir(t, None, recetas) for t in temporadas}
    simple = pd.concat([filas(t, elegida[t]) for t in temporadas], ignore_index=True)
    liga = pd.concat([filas(t, replace(elegida[t], epoca=True)) for t in temporadas], ignore_index=True)
    salida["Época del año, toda la liga"] = comparar(liga, simple)
    base, con_liga = (liga, True) if pasa(salida["Época del año, toda la liga"]) else (simple, False)
    for k in FRENO_JUGADOR:
        x = pd.concat([filas(t, replace(elegida[t], epoca=con_liga, freno=k)) for t in temporadas], ignore_index=True)
        salida[f"Época del año por jugador, freno {k}"] = comparar(x, base)
    return salida


# ---------------------------------------------------------------- minutos
def _logit(X, y, ridge=1.0):
    def f(b):
        z = X @ b
        return np.logaddexp(0, z).sum() - y @ z + ridge * (b[1:] ** 2).sum(), X.T @ (1 / (1 + np.exp(-z)) - y) + 2 * ridge * np.r_[0, b[1:]]
    return minimize(f, np.zeros(X.shape[1]), jac=True, method="BFGS").x


def partidos_por_equipo(D: Datos, t: int) -> float:
    p = D.partidos[D.partidos["temporada"] == t]
    n = len({*p["local"], *p["visita"]})
    return 2 * len(p) / n if n else 2 * (len(D.equipos_siguientes) - 1)


def rasgos_minutos(D: Datos, t: int) -> tuple[np.ndarray, np.ndarray]:
    """(jugadores que jugaron en `t` − 1, rasgos): parte de los minutos posibles en t−1, en t−2 y en los últimos 10 partidos de
    su equipo, edad y puesto."""
    m1, m2 = D.t == t - 1, D.t == t - 2
    s1 = D.suma(D.e, m1) / partidos_por_equipo(D, t - 1)
    s2 = D.suma(D.e, m2) / partidos_por_equipo(D, t - 2) if m2.any() else np.zeros(D.n)
    jugo2 = D.suma(D.e, m2) > 0
    d1 = D.d[m1]
    ultimos = d1.drop_duplicates(["partido_id", "equipo"])[["partido_id", "equipo"]].groupby("equipo").tail(10)
    final = d1.merge(ultimos, on=["partido_id", "equipo"]).groupby("jugador_id")["minutos"].sum().reindex(D.ids).fillna(0).to_numpy() / 900
    z, pos = _edad(D, t), D.puestos(t)
    quien = np.flatnonzero(D.suma(np.ones(len(D.t)), m1) > 0)
    X = np.column_stack([np.ones(D.n), s1, s2, ~jugo2, final, z, z ** 2, pos == "Arquero", pos == "Delantero"]).astype(float)
    return quien, X[quien]


class Minutos:
    """P(seguir en la liga) y parte de los minutos posibles si sigue, con lo que pasó en las temporadas anteriores a `t`."""

    def __init__(self, D: Datos, t: int):
        X, y, sigue = [], [], []
        for s in (x for x in D.temporadas if PRIMERA <= x < t and x - 1 in D.temporadas):
            q, x = rasgos_minutos(D, s)
            conocido = np.array([(D.ids[k], s) not in D.sin_minutos for k in q])
            parte = (D.suma(D.e, D.t == s) / partidos_por_equipo(D, s))[q]
            X.append(x[conocido]); y.append(parte[conocido]); sigue.append((D.suma(np.ones(len(D.t)), D.t == s)[q] > 0)[conocido])
        X, y, sigue = np.vstack(X), np.concatenate(y), np.concatenate(sigue)
        self.b_sigue = _logit(X, sigue.astype(float))
        Xs, ys = X[sigue], y[sigue]
        self.b_parte = np.linalg.solve(Xs.T @ Xs + np.diag([0.0] + [1.0] * (X.shape[1] - 1)), Xs.T @ ys)
        prediccion = Xs @ self.b_parte
        self.cortes = np.quantile(prediccion, [0.25, 0.5, 0.75])
        grupo = np.searchsorted(self.cortes, prediccion)
        self.restos = [np.quantile((ys - prediccion)[grupo == k], np.linspace(0.01, 0.99, 50)) for k in range(4)]
        self.promedio = float(np.where(sigue, y, 0).mean())

    def predecir(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(P(seguir), 50 escenarios de la parte de los minutos si sigue)."""
        media = X @ self.b_parte
        r = np.array([self.restos[k] for k in np.searchsorted(self.cortes, media)])
        return 1 / (1 + np.exp(-X @ self.b_sigue)), np.clip(media[:, None] + r, 0.002, 1)


# ---------------------------------------------------------------- goles totales
def pmf_total(tasa: np.ndarray, partes: np.ndarray, partidos: float, alfa: float, tope: int = 60) -> np.ndarray:
    """P(0, 1, 2… goles) si sigue en la liga: promedio de binomiales negativas sobre los escenarios de minutos."""
    mu, y = np.maximum(tasa[:, None] * partes * partidos, 1e-9)[:, :, None], np.arange(tope + 1)
    p = poisson.pmf(y, mu) if alfa == 0 else nbinom.pmf(y, 1 / alfa, 1 / (1 + alfa * mu))
    p = p.mean(axis=1)
    return p / p.sum(axis=1, keepdims=True)


def rango(pmf: np.ndarray, nivel: float = 0.8) -> tuple[np.ndarray, np.ndarray]:
    """El tramo más corto de números seguidos que junta al menos `nivel`; si hay varios, el más probable."""
    n, k = pmf.shape
    F = np.concatenate([np.zeros((n, 1)), pmf.cumsum(axis=1)], axis=1)
    bajo, alto, listo = np.zeros(n, int), np.full(n, k - 1), np.zeros(n, bool)
    for largo in range(1, k + 1):
        masa = F[:, largo:] - F[:, :-largo]
        mejor = masa.argmax(axis=1)
        nuevo = ~listo & (masa[np.arange(n), mejor] >= nivel - 1e-12)
        bajo[nuevo], alto[nuevo] = mejor[nuevo], mejor[nuevo] + largo - 1
        listo |= nuevo
    return bajo, alto


def acierto_continuo(pmf: np.ndarray, y: np.ndarray, nivel: float = 0.8) -> np.ndarray:
    """Cuánto de cada resultado cae en el `nivel` central, repartiendo los números que quedan en el borde. Si las probabilidades
    están bien, su promedio es `nivel` aunque los goles sean enteros."""
    i, F = np.arange(len(y)), pmf.cumsum(axis=1)
    arriba, p = F[i, y], np.maximum(pmf[i, y], 1e-12)
    a, b = (1 - nivel) / 2, (1 + nivel) / 2
    return np.clip(np.minimum(arriba, b) - np.maximum(arriba - p, a), 0, None) / p


def historial_reciente(D: Datos, t: int) -> np.ndarray:
    """Minutos en las RECIENTES temporadas anteriores a `t`: con menos de MINIMO se muestra "pocos datos"."""
    return 90 * D.suma(D.e, (D.t < t) & (D.t >= t - RECIENTES))


def dispersion(ev: Evaluacion, t: int, f, x) -> float:
    antes = [s for s in ev.D.temporadas if PRIMERA <= s < t]
    return min(DISPERSIONES, key=lambda a: sum(ll_nb(ev.casos(s)["y"].to_numpy(), ev.mu(s, f, x), a).sum() for s in antes)) if antes else 0.0


def falta_saber(D: Datos, t: int, p: Receta) -> np.ndarray:
    """Varianza relativa de la tasa de cada jugador por su historial antes de `t`: la de una Gamma con sus goles más los del puesto."""
    G, _, mu, _ = _acumulado(D, t, p.vida, p.mezcla, p.fuerza, p.club, p.epoca)
    return 1 / np.maximum(G + p.kappa * mu, 1e-3)


def juntar(historial: np.ndarray, variacion: float) -> np.ndarray:
    """Varianza relativa del producto de dos factores independientes de media 1."""
    return historial + variacion + historial * variacion


def variacion_anual(ev: Evaluacion, t: int, x: Receta) -> float:
    """La variación de un año a otro que mejor explica las temporadas de 2018 a `t` − 1."""
    antes = [s for s in ev.D.temporadas if PRIMERA <= s < t]
    def perdida(v):
        return sum(ll_nb(ev.casos(s)["y"].to_numpy(), ev.mu(s, None, x), juntar(falta_saber(ev.D, s, x)[ev.casos(s)["k"]], v)).sum() for s in antes)
    return min(VARIACIONES, key=perdida)


def rangos_tasa(ev: Evaluacion, temporadas) -> pd.DataFrame:
    """Los casos de cada temporada con el rango actual (igual para todos) y el nuevo (según el historial)."""
    partes, y_max = [], np.arange(81)
    for t in temporadas:
        x = ev.elegir(t, None, QUEDARON)
        c = ev.casos(t).assign(mu=ev.mu(t, None, x))
        v = variacion_anual(ev, t, x)
        c = c.assign(variacion=v, alfa_actual=dispersion(ev, t, None, x), alfa_nuevo=juntar(falta_saber(ev.D, t, x)[c["k"]], v))
        y, mu = c["y"].to_numpy(int), np.maximum(c["mu"].to_numpy(), 1e-9)
        for n in ("actual", "nuevo"):
            a = np.maximum(c[f"alfa_{n}"].to_numpy(), 1e-6)
            pmf = nbinom.pmf(y_max, 1 / a[:, None], 1 / (1 + (a * mu)[:, None]))
            c = c.assign(**{f"ll_{n}": ll_nb(y, mu, a), f"acierto_{n}": acierto_continuo(pmf, y),
                            f"ancho_{n}": gamma.ppf(0.9, 1 / a, scale=a) - gamma.ppf(0.1, 1 / a, scale=a)})
        partes.append(c)
    return pd.concat(partes, ignore_index=True)


def grupos_rango(c: pd.DataFrame) -> dict[str, pd.Series]:
    return {"900–2.000 min previos": c["previos"] < 2000, "2.000–5.000 min previos": c["previos"].between(2000, 5000), "más de 5.000 min previos": c["previos"] > 5000,
            **{p: c["puesto"] == p for p in CAMPO}}


def comparar_rangos(c: pd.DataFrame) -> dict:
    """Aplica la regla a los casos que se muestran: jugadores de campo con MINIMO minutos previos o más."""
    c = c[(c["puesto"] != "Arquero") & (c["previos"] >= MINIMO)]
    r = comparar(c.assign(nb=c["ll_nuevo"]), c.assign(nb=c["ll_actual"]), "nb")
    for n in ("actual", "nuevo"):
        r[f"desvio_{n}"] = float(np.mean([abs(c.loc[m, f"acierto_{n}"].mean() - 0.8) for m in grupos_rango(c).values()]))
    return r | {"adopta": pasa(r) and r["desvio_nuevo"] <= r["desvio_actual"]}


def informe_rangos() -> None:
    ev = Evaluacion(cargar_datos())
    for titulo, temporadas in (("2020–2025", VALIDAR), (f"{FINAL}, prueba ya mirada", [FINAL])):
        c = rangos_tasa(ev, temporadas)
        print(f"\n{titulo}. Variación de un año a otro: {c.groupby('t')['variacion'].first().to_dict()}; dispersión actual: {c.groupby('t')['alfa_actual'].first().to_dict()}")
        r = comparar_rangos(c)
        print(linea("Rango nuevo − actual, log loss", r), {k: v for k, v in r["por_anio"].items()})
        print(f"Distancia media a 80 % en los seis grupos: actual {r['desvio_actual']:.2%}, nuevo {r['desvio_nuevo']:.2%}")
        c = c[c["puesto"] != "Arquero"]
        con = c[c["previos"] >= MINIMO]
        print(f"{'':28}{'casos':>6}{'log loss actual':>17}{'nuevo':>9}   {'nuevo − actual (IC 95 %)':32}{'acierto actual':>15}{'nuevo':>8}{'ancho actual':>14}{'nuevo':>7}")
        for n, x in {"900 min previos o más": con, **{n: con[m] for n, m in grupos_rango(con).items()}, "menos de 900 (sin rango)": c[c["previos"] < MINIMO]}.items():
            dif = (x["ll_nuevo"] - x["ll_actual"]).to_numpy()
            print(f"{n:28}{len(x):6}{x['ll_actual'].mean():17.4f}{x['ll_nuevo'].mean():9.4f}   " + "{:+.4f} [{:+.4f}, {:+.4f}]".format(dif.mean(), *intervalo(dif, x["k"].to_numpy())).ljust(32)
                  + f"{x['acierto_actual'].mean():15.1%}{x['acierto_nuevo'].mean():8.1%}{x['ancho_actual'].mean():14.2f}{x['ancho_nuevo'].mean():7.2f}")
        if temporadas is VALIDAR:
            print("SE ADOPTA el nuevo" if r["adopta"] else "NO se adopta: queda el actual")


def factor_epoca(D: Datos, t: int, p: Receta) -> float:
    """El factor de época de una temporada entera, con los minutos repartidos como en las anteriores."""
    m = D.t < t
    return float(np.average(D.epoca(t)[D.trimestre[m]], weights=D.e[m])) if p.epoca else 1.0


def totales(ev: Evaluacion, temporadas, recetas: list[Receta]) -> pd.DataFrame:
    """Todos los que jugaron en `t` − 1 (sin arqueros ni "sin dato"), hayan seguido o no: minutos y goles de verdad y proyectados."""
    D, partes = ev.D, []
    for t in temporadas:
        q, X = rasgos_minutos(D, t)
        ok = np.array([(D.ids[k], t) not in D.sin_minutos for k in q]) & (D.puestos(t)[q] != "Arquero")
        q, X, n = q[ok], X[ok], partidos_por_equipo(D, t)
        sigue, partes_min = Minutos(D, t).predecir(X)
        m = D.t == t
        y, minutos = D.suma(D.g, m)[q].astype(int), 90 * D.suma(D.e, m)[q]
        fila = {"k": q, "t": t, "puesto": D.puestos(t)[q], "previos": 90 * D.suma(D.e, D.t < t)[q], "recientes": historial_reciente(D, t)[q], "y": y,
                "minutos": minutos, "siguio": D.suma(np.ones(len(D.t)), m)[q] > 0, "p_sigue": sigue, "min_si_sigue": 90 * n * partes_min.mean(1),
                "min_base": 90 * D.suma(D.e, D.t == t - 1)[q] * n / partidos_por_equipo(D, t - 1)}
        a, b = np.quantile(partes_min, [0.1, 0.9], axis=1) * 90 * n
        fila |= {"min_bajo": a, "min_alto": b}
        for nombre, (f, opciones) in {"Modelo": (None, recetas), **BASES}.items():
            x = ev.elegir(t, f, opciones)
            tasa = (tasas(D, t, x) * factor_epoca(D, t, x) if f is None else f(D, t, x))[q]
            alfa = dispersion(ev, t, f, x)
            si = pmf_total(tasa, partes_min, n, alfa)
            todo = sigue[:, None] * si
            todo[:, 0] += 1 - sigue
            i = np.arange(len(q))
            fila |= {f"ll {nombre}": -np.log(np.maximum(todo[i, y], 1e-12)), f"ll si {nombre}": -np.log(np.maximum(si[i, y], 1e-12)),
                     f"ae {nombre}": np.abs(y - todo @ np.arange(todo.shape[1])), f"ae si {nombre}": np.abs(y - si @ np.arange(si.shape[1]))}
            if f is None:
                for nivel, p in (("", todo), (" si", si)):
                    a, b = rango(p)
                    fila |= {f"bajo{nivel}": a, f"alto{nivel}": b, f"masa{nivel}": [p[j, u:v + 1].sum() for j, (u, v) in enumerate(zip(a, b))],
                             f"continuo{nivel}": acierto_continuo(p, y)}
                fila["esperado"] = si @ np.arange(si.shape[1])
        mismos = np.maximum(D.suma(D.g, D.t == t - 1)[q] * n / partidos_por_equipo(D, t - 1), PISO_GOLES)
        fila |= {"ll Los mismos goles": ll_poisson(y, mismos), "ae Los mismos goles": np.abs(y - mismos),
                 "ll si Los mismos goles": ll_poisson(y, mismos), "ae si Los mismos goles": np.abs(y - mismos)}
        partes.append(pd.DataFrame(fila))
    return pd.concat(partes, ignore_index=True)


@lru_cache(maxsize=None)
def cargar_datos(sin: frozenset = frozenset(), sin_tiros: frozenset = frozenset()) -> Datos:
    """`sin`: temporadas que se sacan; `sin_tiros`: temporadas cuyos tiros al arco se tratan como "sin dato"."""
    d = jugadores.cargar()
    d.loc[d["temporada"].isin(sin_tiros), "tiros_arco"] = np.nan
    return Datos(d, cargar_partidos(), sin)


# ---------------------------------------------------------------- informes
def linea(nombre: str, c: dict) -> str:
    return (f"{nombre:44}{c['dif']:+.4f}  [{c['bajo']:+.4f}, {c['alto']:+.4f}]  mejora en {c['mejora_en']} de {c['de']}"
            f"  {'PASA' if pasa(c) else 'no pasa'}")


def tabla_bases(modelo: pd.DataFrame, bases: dict[str, pd.DataFrame]) -> None:
    campo = modelo["puesto"] != "Arquero"
    print(f"{'':34}{'Poisson':>9}{'bin. neg.':>10}{'error abs.':>11}   modelo − base en log loss de Poisson (IC 95 %)")
    for nombre, x in {"Modelo": modelo, **bases}.items():
        fin = "" if x is modelo else "   {dif:+.4f} [{bajo:+.4f}, {alto:+.4f}]".format(**comparar(modelo, x)) + f" mejora en {comparar(modelo, x)['mejora_en']}"
        print(f"{nombre:34}{x.loc[campo, 'pois'].mean():9.4f}{x.loc[campo, 'nb'].mean():10.4f}{x.loc[campo, 'error'].mean():11.4f}{fin}")
    for medida, titulo in (("nb", "binomial negativa"), ("error", "error absoluto")):
        print(f"  Diferencia en {titulo}: " + "; ".join("{} {dif:+.4f} [{bajo:+.4f}, {alto:+.4f}]".format(n, **comparar(modelo, x, medida)) for n, x in bases.items()))
    cortes = {**{p: modelo["puesto"] == p for p in CAMPO}, "menos de 900 min previos": campo & (modelo["previos"] < 900),
              "900 min previos o más": campo & (modelo["previos"] >= 900)}
    for corte, m in cortes.items():
        print(f"  {corte} ({int(m.sum())} casos): modelo {modelo.loc[m, 'pois'].mean():.4f}; " + "; ".join(
            "{} {:.4f} ({dif:+.4f} [{bajo:+.4f}, {alto:+.4f}])".format(n, x.loc[m, "pois"].mean(), **comparar(modelo[m], x[m])) for n, x in bases.items()))


def tabla_rangos_tasa(modelo: pd.DataFrame) -> None:
    """El rango de los goles por 90 se comprueba con los goles marcados en los minutos que jugó de verdad."""
    c = modelo[modelo["puesto"] != "Arquero"]
    p = np.vstack([nbinom.pmf(np.arange(61), 1 / max(a, 1e-6), 1 / (1 + max(a, 1e-6) * m))[None] for m, a in zip(c["mu"], c["alfa"])])
    y = c["y"].to_numpy(int)
    bajo, alto = rango(p)
    masa = np.array([x[u:v + 1].sum() for x, u, v in zip(p, bajo, alto)])
    print(f"Rango del 80 % de los goles dados sus minutos: acierta {((y >= bajo) & (y <= alto)).mean():.1%}, espera {masa.mean():.1%}, "
          f"repartiendo los bordes {acierto_continuo(p, y).mean():.1%}; dispersión {dict(c.groupby('t')['alfa'].first())}")


def tabla_totales(f: pd.DataFrame) -> None:
    g = f.groupby("t")["siguio"]
    print("Jugaron en T−1 / no volvieron en T: " + ", ".join(f"{t}: {len(x)} / {int((~x).sum())}" for t, x in g) + f"; total {len(f)} / {int((~f['siguio']).sum())}")
    s = f[f["siguio"]]
    p, y = f["p_sigue"], f["siguio"].astype(float)
    print(f"Seguir en Primera: esperados {p.sum():.0f}, siguieron {int(y.sum())}; log loss {-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean():.4f}, "
          f"base (misma probabilidad para todos) {-(y.mean() * np.log(y.mean()) + (1 - y.mean()) * np.log(1 - y.mean())):.4f}")
    for nombre, x, esperado in (("todos", f, f["p_sigue"] * f["min_si_sigue"]), ("los que siguieron", s, s["min_si_sigue"])):
        dif = ((x["minutos"] - esperado).abs() - (x["minutos"] - x["min_base"]).abs()).to_numpy()
        print(f"Minutos, {nombre}: error absoluto {(x['minutos'] - esperado).abs().mean():.0f}, base {(x['minutos'] - x['min_base']).abs().mean():.0f}; "
              "diferencia {:+.0f} [{:+.0f}, {:+.0f}]".format(dif.mean(), *intervalo(dif, x["k"].to_numpy())))
    print(f"Rango del 80 % de los minutos, los que siguieron: acierta {s['minutos'].between(s['min_bajo'], s['min_alto']).mean():.1%}")
    for pre, titulo, x in (("", "todos, los que se fueron cuentan con 0", f), ("si ", "solo los que siguieron", s)):
        print(f"Goles totales ({titulo}), log loss y error absoluto:")
        for n in ["Modelo", *BASES, "Los mismos goles"]:
            fin = ""
            if n != "Modelo":
                dif = (x[f"ll {pre}Modelo"] - x[f"ll {pre}{n}"]).to_numpy()
                fin = "   {:+.4f} [{:+.4f}, {:+.4f}]".format(dif.mean(), *intervalo(dif, x["k"].to_numpy()))
            print(f"  {n:34}{x[f'll {pre}{n}'].mean():8.4f}{x[f'ae {pre}{n}'].mean():8.3f}{fin}")
    con, varios = s["recientes"] >= MINIMO, s["esperado"] >= 3
    cortes = {"todos los que jugaron en T−1": (f, ""), "los que siguieron": (s, " si"), "siguieron, 900 min o más": (s[con], " si"),
              "siguieron, menos de 900 (pocos datos)": (s[~con], " si"),
              "siguieron, 900 o más y 3 goles o más": (s[con & varios], " si"), **{f"siguieron, {p}": (s[s["puesto"] == p], " si") for p in CAMPO}}
    print("Rango del 80 % de los goles totales: acierta / espera acertar / repartiendo los bordes / casos")
    for nombre, (x, n) in cortes.items():
        print(f"  {nombre:40}{x['y'].between(x['bajo' + n], x['alto' + n]).mean():7.1%}{x['masa' + n].mean():8.1%}{x['continuo' + n].mean():8.1%}{len(x):7}"
              f"   quedó bajo {(x['y'] < x['bajo' + n]).mean():.1%}, sobre {(x['y'] > x['alto' + n]).mean():.1%}")


def validar() -> None:
    D = cargar_datos()
    ev = Evaluacion(D)
    print("Jugadores evaluados (con minutos en T y antes, sin arqueros): " + ", ".join(
        f"{t}: {int((ev.casos(t)['puesto'] != 'Arquero').sum())}" for t in VALIDAR))
    recetas, pasos, resumen = seleccionar(ev)
    print("\nVariables, de a una sobre lo que ya quedó (diferencia de log loss, IC 95 %)")
    for c in resumen:
        print(linea(c["variable"], c), c["por_anio"])
        print("    elegido por temporada:", dict(pasos[c["variable"]].groupby("t")["opcion"].first()))
    for nombre, c in probar_epoca(ev, recetas).items():
        print(linea(nombre, c), c["por_anio"])
    print("\nTiros al arco sin 2021–2024")
    antes_arco = [e for e in ETAPAS[:1] if resumen[0]["queda"]]
    for titulo, otros, temporadas in (("2021–2024 como sin dato", cargar_datos(sin_tiros=SUBCONTADOS), VALIDAR),
                                      ("2021–2024 fuera por completo", cargar_datos(sin=SUBCONTADOS), (2019, 2020, 2025))):
        c = seleccionar(Evaluacion(otros), temporadas, [*antes_arco, ETAPAS[1]])[2][-1]
        print(linea(titulo, c), c["por_anio"])
    print("\nGoles dados sus minutos, 2020–2025")
    tabla_bases(pasos["Elegido"], {n: ev.correr(VALIDAR, f, o) for n, (f, o) in BASES.items()})
    tabla_rangos_tasa(pasos["Elegido"])
    print("\nMinutos y goles totales, 2020–2025")
    tabla_totales(totales(ev, VALIDAR, recetas))


QUEDARON: list[Receta] = con_kappa([Receta()])     # lo que pasó la regla en 2020–2025: solo la parte simple


def final() -> None:
    """2026 con lo elegido en 2020–2025. Es una prueba ya mirada: sus goles se conocían antes de escribir este modelo."""
    ev = Evaluacion(cargar_datos())
    modelo = ev.correr([FINAL], None, QUEDARON)
    print(f"{FINAL}, prueba ya mirada. Elegido: {modelo['opcion'].iloc[0]}; {int((modelo['puesto'] != 'Arquero').sum())} jugadores")
    tabla_bases(modelo, {n: ev.correr([FINAL], f, o) for n, (f, o) in BASES.items()})
    tabla_rangos_tasa(modelo)
    print()
    tabla_totales(totales(ev, [FINAL], QUEDARON))


# ---------------------------------------------------------------- temporada siguiente
def mejor_escrito(a: str, b: str) -> str:
    """De dos formas del mismo nombre que solo difieren en las tildes, la que tiene más."""
    return max(a, b, key=lambda s: sum(ord(c) > 127 for c in s)) if clave_jugador(a) == clave_jugador(b) else a


def planteles_actuales() -> dict[str, tuple[str, str]]:
    """{jugador: (equipo, nombre)} de la temporada que viene, con los fichajes aplicados. Quien aparece en dos planteles queda en el que lo
    ficha, antes que en el club al que vuelve de un préstamo; si no se sabe, en ninguno."""
    import fichajes
    import planteles
    movimientos, _, equipos = fichajes.cargar(con_red=False)
    p, w = (planteles._por_equipo(leer(f"SELECT * FROM {x} ORDER BY equipo, jugador")) for x in ("planteles", "plantillas_wiki"))
    correcciones, temporada = planteles.leer_correcciones(), fichajes.por_temporada(planteles.ANTERIOR)
    donde: dict[str, list[tuple[int, str, str]]] = {}
    for e in equipos:
        for j in planteles.armar_plantel(e, p, w.get(e, []), movimientos, correcciones, temporada, True)[0]:
            if j["jugador_id"]:
                donde.setdefault(persona(j["jugador_id"], e, planteles.ANTERIOR), []).append(({"nuevo": 2, "vuelve": 1}.get(j["llega"], 0), e, j["jugador"]))
    salida = {}
    for i, lista in donde.items():
        mejores = [(e, n) for llega, e, n in lista if llega == max(x[0] for x in lista)]
        if len(mejores) == 1:
            salida[i] = mejores[0]
    return salida


def proyectar(club: dict[str, tuple[str, str]] | None = None) -> pd.DataFrame:
    """Una fila por jugador de los planteles de la temporada siguiente que ya jugó en Primera: goles por 90, minutos y goles, con
    su rango del 80 %, suponiendo que juega en Primera. `pocos_datos`: sin proyección, menos de MINIMO minutos recientes o ninguno
    en la última temporada."""
    D, t = cargar_datos(), TEMPORADA       # lo ya jugado de TEMPORADA no se usa: es la proyección de antes de empezar
    club = planteles_actuales() if club is None else club
    D.equipos_siguientes, D.club_siguiente = equipos_torneo(), {i: e for i, (e, _) in club.items()}
    ev = Evaluacion(D)
    x = ev.elegir(t, None, QUEDARON)
    alfa = dispersion(ev, t, None, x)
    q, X = rasgos_minutos(D, t)
    partes, n = Minutos(D, t).predecir(X)[1], partidos_por_equipo(D, t)
    tasa, recientes = tasas(D, t, x), historial_reciente(D, t)
    variacion = variacion_anual(ev, t, x)
    ancho = juntar(falta_saber(D, t, x), variacion)     # varianza relativa de la tasa de cada jugador
    antes = D.d[D.t == t - 1].groupby("jugador_id")["equipo"].last()
    pmf = pmf_total(tasa[q], partes, n, alfa)
    bajo, alto = rango(pmf)
    f = pd.DataFrame({"k": q, "minutos": 90 * n * partes.mean(1), "min_bajo": 90 * n * np.quantile(partes, 0.1, axis=1),
                      "min_alto": 90 * n * np.quantile(partes, 0.9, axis=1), "goles": pmf @ np.arange(pmf.shape[1]), "bajo": bajo, "alto": alto})
    todos = pd.DataFrame({"k": np.arange(D.n), "jugador_id": D.ids, "jugador": [mejor_escrito(n, club[i][1]) if i in club else n for i, n in zip(D.ids, D.nombre)], "equipo": pd.Series(D.ids).map(D.club_siguiente), "puesto": D.puestos(t),
                          "edad": ((D.dia.max() + 60 - D.nacimiento) / 365.25), "recientes": recientes, "tasa": tasa,
                          "tasa_baja": gamma.ppf(0.1, 1 / ancho, scale=ancho * tasa), "tasa_alta": gamma.ppf(0.9, 1 / ancho, scale=ancho * tasa),
                          "forma": 1 / ancho, "equipo_antes": pd.Series(D.ids).map(antes),
                          "goles_antes": D.suma(D.g, D.t == t - 1), "min_antes": 90 * D.suma(D.e, D.t == t - 1),
                          "goles_total": D.suma(D.g, D.t < t), "min_total": 90 * D.suma(D.e, D.t < t)})
    todos = todos[todos["equipo"].notna() & (todos["puesto"] != "Arquero")].merge(f, on="k", how="left")
    todos["pocos_datos"] = (todos["recientes"] < MINIMO) | todos["minutos"].isna()
    todos.attrs = {"temporada": t, "kappa": x.kappa, "dispersion": alfa, "variacion": variacion}
    return todos.sort_values(["pocos_datos", "goles"], ascending=[True, False]).reset_index(drop=True)


def prob_mejor(tasa_a, forma_a, tasa_b, forma_b):
    """P(la tasa de A supere a la de B), con cada una Gamma de media `tasa` y varianza `tasa`²/`forma`, independientes. Sale de que
    X / (X + Y) es Beta si X e Y son Gamma de igual escala. La página hace la misma cuenta."""
    a, b = np.divide(tasa_a, forma_a), np.divide(tasa_b, forma_b)
    return betainc(forma_b, forma_a, a / (a + b))


def goles_raros(goles: float, minutos: float, tasa: float, forma: float) -> int:
    """1 si los goles de la última temporada fueron muchos para sus minutos, −1 si fueron pocos, 0 si no llaman la atención o no
    jugó. Con su nivel (Gamma de media `tasa` y esa `forma`) y el azar de un año, los goles son binomial negativa de media
    tasa × minutos / 90: son raros si la probabilidad de esos goles o más, o de esos o menos, es menor que RAREZA."""
    if not minutos:
        return 0
    p = forma / (forma + tasa * minutos / 90)
    return int(nbinom.sf(goles - 1, forma, p) < RAREZA) - int(nbinom.cdf(goles, forma, p) < RAREZA)


def exportar() -> None:
    """Escribe web/jugadores.js: los jugadores de campo de los planteles de TEMPORADA que ya jugaron en Primera. Con pocos datos va
    solo lo que hicieron. Sin edades ni fechas de nacimiento."""
    if leer("SELECT COUNT(*) AS n FROM jugadores_partido j JOIN partidos p ON p.id = j.partido_id WHERE p.temporada = :t", t=TEMPORADA - 1)["n"].iloc[0] == 0:
        sys.exit(f"Faltan los partidos por jugador de {TEMPORADA - 1}: python src/jugadores.py descargar {TEMPORADA - 1} y python src/jugadores.py fichas")
    f = proyectar()
    if f.empty:
        sys.exit("No hay jugadores que exportar: python src/planteles.py descargar")
    D = cargar_datos()
    hasta = D.d.loc[D.t < TEMPORADA, "fecha"].max().tz_convert("America/Santiago").strftime("%Y-%m-%d")
    actualizado = pd.to_datetime(leer("SELECT MAX(descargado) AS d FROM planteles")["d"].iloc[0], utc=True).tz_convert("America/Santiago").strftime("%Y-%m-%d")
    filas = []
    for j in f.itertuples():
        jugo = isinstance(j.equipo_antes, str)
        modelo = [None] * 4 if j.pocos_datos else [round(j.tasa, 4), round(j.tasa_baja, 3), round(j.tasa_alta, 3), round(j.forma, 3)]
        filas.append([j.jugador_id, j.jugador, j.equipo, j.puesto, *modelo, int(j.goles_antes) if jugo else None, round(j.min_antes) if jugo else None,
                      j.equipo_antes if jugo and j.equipo_antes != j.equipo else None,
                      0 if j.pocos_datos or not jugo else goles_raros(j.goles_antes, j.min_antes, j.tasa, j.forma)])
    filas.sort(key=lambda x: (-(x[4] or 0), x[1], x[0]))
    con = [x for x in filas if x[4] is not None]
    # Pares de control: la página avisa en la consola si su cuenta se aparta de esta.
    pares = [(con[i], con[k]) for i, k in ((0, 1), (0, len(con) - 1), (len(con) // 2, 5), (3, 4), (len(con) - 2, len(con) // 3))] if len(con) > 10 else []
    control = [[a[0], b[0], round(float(prob_mejor(a[4], a[7], b[4], b[7])), 5)] for a, b in pares]
    columnas = ["id", "jugador", "equipo", "puesto", "tasa", "bajo", "alto", "forma", "goles", "minutos", "antes", "raro"]
    compacto = dict(ensure_ascii=False, separators=(",", ":"))
    otros = {i: n for i, n in OTROS_NOMBRES.items() if any(x[0] == i for x in filas)}
    SALIDA.write_text("// Se genera con: python src/proyeccion.py exportar. Datos de ESPN y data/fichajes.csv.\n"
                      f'window.JUGADORES = {{"temporada": {TEMPORADA}, "anio": {TEMPORADA - 1}, "desde": {D.temporadas[0]}, "hasta": "{hasta}",\n'
                      f' "actualizado": "{actualizado}",\n'
                      f' "minimo": {MINIMO}, "recientes": {RECIENTES}, "acierto": {ACIERTO_RANGO},\n "control": {json.dumps(control, **compacto)},\n'
                      f' "otros": {json.dumps(otros, **compacto)},\n'
                      f' "columnas": {json.dumps(columnas)},\n "jugadores": [\n' + ",\n".join(json.dumps(x, **compacto) for x in filas) + "]};\n", encoding="utf-8")
    print(f"Listo: {SALIDA}. {len(filas)} jugadores, {len(filas) - len(con)} con pocos datos, "
          f"{sum(x[11] > 0 for x in con)} con más goles de lo normal y {sum(x[11] < 0 for x in con)} con menos en {TEMPORADA - 1}, {SALIDA.stat().st_size / 1024:.0f} KB.")


def imprimir_proyeccion(n: int) -> None:
    f = proyectar()
    print(f"{f.attrs}; {len(f)} jugadores de campo con historial en Primera, {int(f['pocos_datos'].sum())} con pocos datos")
    for j in f[~f["pocos_datos"]].head(n).itertuples():
        print(f"{j.jugador:26}{j.equipo:20}{j.puesto:10}{j.goles:5.1f} goles ({j.bajo:.0f} a {j.alto:.0f}) | {j.tasa:.2f} por 90 ({j.tasa_baja:.2f} a {j.tasa_alta:.2f})"
              f" | {j.minutos:.0f} min ({j.min_bajo:.0f} a {j.min_alto:.0f}) | antes: {j.goles_antes:.0f} en {j.min_antes:.0f} min")


if __name__ == "__main__":
    orden, resto = (sys.argv[1:2] or [""])[0], sys.argv[2:]
    if orden == "validar":
        validar()
    elif orden == "final":
        final()
    elif orden == "rango":
        informe_rangos()
    elif orden == "proyectar":
        imprimir_proyeccion(int(resto[0]) if resto else 30)
    elif orden == "exportar":
        exportar()
    else:
        print(__doc__)
