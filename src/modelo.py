"""Modelo Dixon-Coles con ridge para predecir partidos.

Idea: los goles de cada equipo siguen una distribución de Poisson con media
    λ_local  = exp(base + localía + ataque_local  + defensa_visita)
    λ_visita = exp(base +           ataque_visita + defensa_local)
y se corrige la probabilidad de los marcadores bajos (0-0, 1-0, 0-1, 1-1)
con el factor τ de Dixon y Coles (1997).

Se ajusta maximizando la verosimilitud ponderada por antigüedad (vida media
de 1 año) menos una penalización ridge, que impide que un equipo con pocos
partidos quede con una fuerza infinita.

Uso:
    python src/modelo.py equipos
    python src/modelo.py predecir "Colo Colo" "Coquimbo"
    python src/modelo.py evaluar     # entrena con las temporadas anteriores a la última y prueba en la última

Al empezar un torneo las fuerzas parten acercadas al promedio y se sueltan con los partidos de cada equipo: mira
`fuerzas_torneo`, la única función que lo hace.
"""
import sys

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy.optimize import minimize, minimize_scalar
from scipy.stats import poisson

from db import leer
from nombres import canonico, clave
from torneo import TEMPORADA, equipos_torneo

MAX_GOLES = 10
VIDA_MEDIA_DIAS = 365
RIDGE = 3.0
DEBILES_REF = 4  # el ridge acerca a los ascendidos al promedio de los 4 más débiles del torneo anterior
EQUIPOS_MINIMO = 16   # ninguna temporada desde 2017 tuvo menos
REGRESION = 0.7       # al empezar un torneo cada fuerza vale esto de la suya: entre temporadas cambian los planteles
RUEDA = 15            # partidos en el torneo con que un equipo llega a su fuerza completa: ya jugó contra todos
VERSION = "2"         # queda en el registro. 1: las fuerzas tal cual en los partidos; 2: con `fuerzas_torneo`

ESTADOS_JUGADOS = ("FT", "AET", "PEN")
ESTADOS_SECRETARIA = ("AWD", "WO")      # resultado por secretaría: cuenta en la tabla, no en el modelo
ESTADOS_PENDIENTES = ("NS", "TBD", "PST")


def cargar_partidos(con_secretaria: bool = False) -> pd.DataFrame:
    """Partidos terminados, por fecha y hora y, si empatan, por id: PostgreSQL devuelve las filas en cualquier orden.
    Con con_secretaria=True incluye también los ganados por secretaría."""
    estados = ESTADOS_JUGADOS + (ESTADOS_SECRETARIA if con_secretaria else ())
    lista = ", ".join(f"'{e}'" for e in estados)
    df = leer(f"SELECT * FROM partidos WHERE estado IN ({lista}) AND gl IS NOT NULL")
    df["local"] = df["local"].map(canonico)
    df["visita"] = df["visita"].map(canonico)
    df["fecha"] = pd.to_datetime(df["fecha"], utc=True, format="mixed")
    return df.sort_values(["fecha", "id"]).reset_index(drop=True)


def cargar_pendientes(temporada: int | None = None) -> pd.DataFrame:
    """id, temporada, fecha, local y visita de los partidos por jugar (NS, TBD o PST), por fecha e id.
    En Primera un cruce se juega una vez de local y una de visita. Si ESPN cancela un partido y lo publica con otro número, el
    cancelado queda en la base como no jugado: aquí cuenta uno solo, el que ya se jugó o, si no, el último publicado."""
    p = leer("SELECT id, temporada, fecha, estado, local, visita FROM partidos" + ("" if temporada is None else " WHERE temporada = :t"),
             **({} if temporada is None else {"t": temporada}))
    p["local"], p["visita"] = p["local"].map(canonico), p["visita"].map(canonico)
    p["falta"], p["numero"] = p["estado"].isin(ESTADOS_PENDIENTES), p["id"].abs()
    p = p.sort_values(["falta", "numero"], ascending=[True, False], kind="stable").drop_duplicates(["temporada", "local", "visita"])
    return p[p["falta"]].sort_values(["fecha", "id"])[["id", "temporada", "fecha", "local", "visita"]].reset_index(drop=True)


# ---------------------------------------------------------------- piezas comunes
def temporadas_por_equipo(df: pd.DataFrame) -> dict[int, set[str]]:
    return {int(t): set(g["local"]) | set(g["visita"]) for t, g in df.groupby("temporada")}


def es_ascendido(equipo: str, temporada: int, por_temporada: dict[int, set[str]]) -> bool:
    """True si el equipo juega `temporada` y no jugó la anterior (y la anterior está en los datos)."""
    previa = por_temporada.get(temporada - 1)
    return previa is not None and equipo not in previa


def ultima_completa(por_temporada: dict[int, set[str]]) -> int:
    """Última temporada en la que ya jugaron todos los equipos. En las primeras fechas de un torneo es la
    anterior: con la actual, "los más débiles" saldrían solo de los pocos equipos que ya debutaron."""
    ultima = max(por_temporada)
    previa = por_temporada.get(ultima - 1, set())
    # El tope evita tomar por incompleto un torneo que solo tiene menos equipos (17 en 2021, 16 en 2022).
    return ultima - 1 if len(por_temporada[ultima]) < min(len(previa), EQUIPOS_MINIMO) else ultima


def pesos_temporales(fechas: pd.Series, vida_media_dias: float | None) -> np.ndarray:
    """1 para el partido más reciente; 0.5 para uno jugado `vida_media_dias` antes, y así."""
    if not vida_media_dias:
        return np.ones(len(fechas))
    dias = (fechas.max() - fechas).dt.total_seconds().to_numpy() / 86400
    return 0.5 ** (dias / vida_media_dias)


def matriz_marcadores(lam_l: float, lam_v: float, rho: float = 0.0) -> np.ndarray:
    """P(goles local = i, goles visita = j) para i, j = 0..MAX_GOLES, con la corrección τ."""
    goles = np.arange(MAX_GOLES + 1)
    m = np.outer(poisson.pmf(goles, lam_l), poisson.pmf(goles, lam_v))
    if rho:
        m[0, 0] *= 1 - lam_l * lam_v * rho
        m[0, 1] *= 1 + lam_l * rho
        m[1, 0] *= 1 + lam_v * rho
        m[1, 1] *= 1 - rho
    return m / m.sum()


def resultado_1x2(m: np.ndarray) -> np.ndarray:
    """(p_local, p_empate, p_visita) a partir de la matriz de marcadores."""
    return np.array([np.tril(m, -1).sum(), np.trace(m), np.triu(m, 1).sum()])


def ajustar_rho(yl, yv, lam_l, lam_v, w) -> float:
    """ρ de Dixon-Coles con las fuerzas fijas: maximiza Σ w · log τ(x, y).
    τ no cambia la suma total de la matriz (los cuatro ajustes se cancelan), así que no hace falta normalizar."""
    def menos_logvero(rho):
        tau = np.ones_like(lam_l)
        tau = np.where((yl == 0) & (yv == 0), 1 - lam_l * lam_v * rho, tau)
        tau = np.where((yl == 0) & (yv == 1), 1 + lam_l * rho, tau)
        tau = np.where((yl == 1) & (yv == 0), 1 + lam_v * rho, tau)
        tau = np.where((yl == 1) & (yv == 1), 1 - rho, tau)
        return -np.sum(w * np.log(np.clip(tau, 1e-9, None)))
    return float(minimize_scalar(menos_logvero, bounds=(-0.25, 0.25), method="bounded").x)


def fuerzas_torneo(f: pd.DataFrame, siguen: list[str], suben: list[str], jugados: dict[str, int] | None = None,
                   regresion: float = REGRESION) -> pd.DataFrame:
    """Las fuerzas con que se predice un torneo, según los partidos que cada equipo ya jugó en él (`jugados`). Es la única
    cuenta: la usan los partidos, la proyección, la simulación, los goleadores y el registro.

    `f`: ataque y defensa centrados en 0 (`ModeloGoles.fuerzas`), con una fila para cada uno de `siguen` y `suben`.
    Con s = min(jugados / RUEDA, 1), que sube de 0 a 1 en 15 partidos:
        los que siguen   (regresion + (1 − regresion) · s) · la suya
        los que suben    (1 − s) · promedio de los DEBILES_REF más débiles que siguen + s · lo anterior"""
    s = pd.Series({e: min((jugados or {}).get(e, 0) / RUEDA, 1.0) for e in f.index})
    g = f.mul(regresion + (1 - regresion) * s, axis=0)
    fuerza = g.loc[siguen, "ataque"] - g.loc[siguen, "defensa"]
    ref = g.loc[fuerza.nsmallest(DEBILES_REF).index].mean()
    for e in suben:
        g.loc[e] = (1 - s[e]) * ref + s[e] * g.loc[e]
    return g


def sortear_marcadores(lams: np.ndarray, rho: float, n: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Sortea n marcadores de cada partido. lams: (partidos, 2). Devuelve gl, gv de forma (n, partidos)."""
    lado = MAX_GOLES + 1
    gl = np.empty((n, len(lams)), dtype=int)
    gv = np.empty((n, len(lams)), dtype=int)
    for k, (lam_l, lam_v) in enumerate(lams):
        celdas = rng.choice(lado * lado, size=n, p=matriz_marcadores(lam_l, lam_v, rho).ravel())
        gl[:, k], gv[:, k] = np.divmod(celdas, lado)
    return gl, gv


# ---------------------------------------------------------------- modelo
class ModeloGoles:
    """Poisson con peso temporal y ridge; opcionalmente efecto "recién ascendido" y corrección de Dixon-Coles.

    Objetivo que se maximiza:
        Σ wᵢ · log P(goles del partido i)  −  ridge · Σ [(ataque − cₐ)² + (defensa − c_d)²]
    Los pesos wᵢ multiplican la log-verosimilitud de cada partido (lo mismo que var_weights en un GLM).
    El centro c es 0, salvo para los ascendidos: mira `entrenar`.
    """

    def __init__(self, vida_media_dias: float | None = VIDA_MEDIA_DIAS, ridge: float = RIDGE,
                 ascenso: bool = False, dixon_coles: bool = True):
        self.vida_media_dias = vida_media_dias
        self.ridge = ridge
        self.ascenso = ascenso
        self.dixon_coles = dixon_coles

    def entrenar(self, df: pd.DataFrame, temporada: int | None = None, equipos=None) -> "ModeloGoles":
        """Con `temporada` y sus participantes (`equipos`), el ridge acerca a los que no jugaron el torneo anterior al
        promedio de los DEBILES_REF más débiles de ese torneo, hayan debutado o no. Sin eso, uno con partidos muy
        antiguos, que casi no pesan, quedaría con la fuerza de un equipo promedio. Sin ellos, acerca a todos a 0."""
        self.por_temporada = temporadas_por_equipo(df)
        self.equipos = sorted(set(df["local"]) | set(df["visita"]))
        idx = {e: i for i, e in enumerate(self.equipos)}
        n = len(self.equipos)
        il = df["local"].map(idx).to_numpy()
        iv = df["visita"].map(idx).to_numpy()
        yl = df["gl"].to_numpy(float)
        yv = df["gv"].to_numpy(float)
        w = pesos_temporales(df["fecha"], self.vida_media_dias)
        temps = df["temporada"].to_numpy()
        asc_l = np.zeros(len(df))
        asc_v = np.zeros(len(df))
        if self.ascenso:
            asc_l = np.array([es_ascendido(e, t, self.por_temporada) for e, t in zip(df["local"], temps)], float)
            asc_v = np.array([es_ascendido(e, t, self.por_temporada) for e, t in zip(df["visita"], temps)], float)
        ridge = max(self.ridge, 1e-6)  # un mínimo para que la solución sea única

        # θ = [base, localía, asc_ataque, asc_defensa, ataque(n), defensa(n)]
        def objetivo(theta, centro):
            base, loc, aa, ad = theta[:4]
            att, dfn = theta[4:4 + n], theta[4 + n:]
            log_l = base + loc + att[il] + dfn[iv] + aa * asc_l + ad * asc_v
            log_v = base + att[iv] + dfn[il] + aa * asc_v + ad * asc_l
            lam_l, lam_v = np.exp(log_l), np.exp(log_v)
            # menos log-verosimilitud de Poisson (sin el término log(y!), que no depende de θ) + ridge
            desvio = theta[4:] - centro
            valor = np.sum(w * (lam_l - yl * log_l + lam_v - yv * log_v)) + ridge * (desvio @ desvio)
            # gradiente: cada partido empuja ataque y defensa según (esperado − real)
            el, ev = w * (lam_l - yl), w * (lam_v - yv)
            g = np.empty_like(theta)
            g[0] = el.sum() + ev.sum()
            g[1] = el.sum()
            g[2] = el @ asc_l + ev @ asc_v
            g[3] = el @ asc_v + ev @ asc_l
            g[4:4 + n] = np.bincount(il, el, n) + np.bincount(iv, ev, n) + 2 * ridge * desvio[:n]
            g[4 + n:] = np.bincount(iv, el, n) + np.bincount(il, ev, n) + 2 * ridge * desvio[n:]
            return valor, g

        theta0 = np.zeros(4 + 2 * n)
        theta0[0] = np.log(max((yl.mean() + yv.mean()) / 2, 0.1))
        centro = np.zeros(2 * n)
        theta = minimize(objetivo, theta0, args=(centro,), jac=True, method="L-BFGS-B").x

        # Los más débiles del torneo anterior. Su promedio es también la fuerza de un equipo sin historia.
        previa = None if temporada is None or equipos is None else self.por_temporada.get(temporada - 1)
        ref = previa or self.por_temporada[ultima_completa(self.por_temporada)]
        fuerza = pd.Series({e: theta[4 + idx[e]] - theta[4 + n + idx[e]] for e in ref})
        debiles = np.array([idx[e] for e in fuerza.nsmallest(DEBILES_REF).index])
        self.att_nuevo, self.dfn_nuevo = float(theta[4 + debiles].mean()), float(theta[4 + n + debiles].mean())

        suben = [idx[e] for e in equipos if e in idx and e not in previa] if previa and not self.ascenso else []
        if suben:
            suben = np.array(suben)
            centro[suben], centro[n + suben] = self.att_nuevo, self.dfn_nuevo
            theta = minimize(objetivo, theta, args=(centro,), jac=True, method="L-BFGS-B").x

        self.base, self.local, self.asc_att, self.asc_def = (float(x) for x in theta[:4])
        self.att = dict(zip(self.equipos, theta[4:4 + n].astype(float)))
        self.dfn = dict(zip(self.equipos, theta[4 + n:].astype(float)))

        self.rho = 0.0
        if self.dixon_coles:
            lams = np.array([self.goles_esperados(l, v, t) for l, v, t in zip(df["local"], df["visita"], temps)])
            self.rho = ajustar_rho(yl, yv, lams[:, 0], lams[:, 1], w)
        return self

    def _fuerza(self, equipo: str, temporada: int | None) -> tuple[float, float]:
        if equipo in self.att:
            a, d = self.att[equipo], self.dfn[equipo]
            asc = self.ascenso and temporada is not None and es_ascendido(equipo, temporada, self.por_temporada)
        elif self.ascenso:
            a, d, asc = 0.0, 0.0, True
        else:
            a, d, asc = self.att_nuevo, self.dfn_nuevo, False
        if asc:
            a, d = a + self.asc_att, d + self.asc_def
        return a, d

    def goles_esperados(self, local: str, visita: str, temporada: int | None = None) -> tuple[float, float]:
        al, dl = self._fuerza(local, temporada)
        av, dv = self._fuerza(visita, temporada)
        return float(np.exp(self.base + self.local + al + dv)), float(np.exp(self.base + av + dl))

    def matriz(self, local: str, visita: str, temporada: int | None = None) -> np.ndarray:
        return matriz_marcadores(*self.goles_esperados(local, visita, temporada), self.rho)

    def probabilidades(self, local: str, visita: str, temporada: int | None = None) -> np.ndarray:
        return resultado_1x2(self.matriz(local, visita, temporada))

    def predecir(self, local: str, visita: str) -> dict:
        lam_l, lam_v = self.goles_esperados(local, visita)
        m = self.matriz(local, visita)
        p = resultado_1x2(m)
        i, j = np.unravel_index(m.argmax(), m.shape)
        return {
            "local": local,
            "visita": visita,
            "goles_esperados": (round(lam_l, 2), round(lam_v, 2)),
            "p_local": float(p[0]),
            "p_empate": float(p[1]),
            "p_visita": float(p[2]),
            "marcador_probable": f"{i}-{j}",
        }

    def fuerzas(self) -> tuple[float, float, pd.DataFrame]:
        """(base, localía, ataque/defensa por equipo centrados en 0). Las predicciones no cambian al centrar."""
        f = pd.DataFrame({"ataque": self.att, "defensa": self.dfn})
        base = self.base + f["ataque"].mean() + f["defensa"].mean()
        return base, self.local, f - f.mean()


class ModeloDixonColes(ModeloGoles):
    """El modelo que usa el proyecto: vida media 365 días, ridge 3 y corrección de Dixon-Coles."""

    def __init__(self):
        super().__init__(vida_media_dias=VIDA_MEDIA_DIAS, ridge=RIDGE, ascenso=False, dixon_coles=True)

    def al_torneo(self, temporada: int, equipos, jugados: dict[str, int]) -> "ModeloDixonColes":
        """Cambia las fuerzas por las de `fuerzas_torneo`. Base, localía y ρ son los mismos. Se llama una vez, ya entrenado."""
        previa = self.por_temporada.get(temporada - 1) or set(equipos)
        nuevo = self.att_nuevo - np.mean(list(self.att.values())), self.dfn_nuevo - np.mean(list(self.dfn.values()))
        self.base, self.local, f = self.fuerzas()
        for e in equipos:
            if e not in f.index:   # sin partidos en la base
                f.loc[e] = nuevo
        g = fuerzas_torneo(f, [e for e in equipos if e in previa], [e for e in equipos if e not in previa], jugados)
        self.equipos, self.att, self.dfn = sorted(g.index), g["ataque"].to_dict(), g["defensa"].to_dict()
        self.att_nuevo, self.dfn_nuevo = (REGRESION * float(x) for x in nuevo)
        return self


def modelo_torneo(df: pd.DataFrame, oficiales: pd.DataFrame, temporada: int, equipos) -> ModeloDixonColes:
    """Entrena con `df` y deja las fuerzas listas para predecir `temporada`. Los partidos de cada equipo en el torneo se
    cuentan en `oficiales`, que incluye los ganados por secretaría."""
    t = oficiales[oficiales["temporada"] == temporada]
    jugados = pd.concat([t["local"], t["visita"]]).value_counts().to_dict()
    return ModeloDixonColes().entrenar(df, temporada, equipos).al_torneo(temporada, sorted(equipos), jugados)


def modelo_vigente(equipos: list[str] | None = None) -> ModeloDixonColes:
    """El modelo que usan la página, la API, Streamlit, la consola, la proyección, la simulación, el registro y los
    goleadores: entrenado con todo lo jugado, con los participantes de TEMPORADA (los de src/torneo.py, u otros en
    `equipos`) y con sus fuerzas de hoy."""
    return modelo_torneo(cargar_partidos(), cargar_partidos(con_secretaria=True), TEMPORADA, equipos_torneo() if equipos is None else equipos)


# ---------------------------------------------------------------- modelo anterior (solo para comparar)
def a_formato_largo(df: pd.DataFrame) -> pd.DataFrame:
    """Cada partido -> 2 filas: (equipo, rival, local?, goles)."""
    local = pd.DataFrame({"equipo": df["local"], "rival": df["visita"],
                          "es_local": 1, "goles": df["gl"], "fecha": df["fecha"]})
    visita = pd.DataFrame({"equipo": df["visita"], "rival": df["local"],
                           "es_local": 0, "goles": df["gv"], "fecha": df["fecha"]})
    return pd.concat([local, visita], ignore_index=True)


class ModeloPoissonGLM:
    """El modelo anterior: GLM de Poisson sin ridge ni Dixon-Coles. Se conserva solo para comparar."""

    def entrenar(self, df: pd.DataFrame) -> "ModeloPoissonGLM":
        largo = a_formato_largo(df)
        pesos = pesos_temporales(largo["fecha"], VIDA_MEDIA_DIAS)
        self.resultado = smf.glm(
            "goles ~ es_local + C(equipo) + C(rival)",
            data=largo,
            family=sm.families.Poisson(),
            var_weights=pesos,
        ).fit()
        self.equipos = sorted(set(largo["equipo"]))
        return self


# ---------------------------------------------------------------- utilidades de consola
def buscar_equipo(nombre: str, equipos: list[str]) -> str:
    """Permite escribir 'coquimbo' en vez de 'Coquimbo Unido'."""
    coincidencias = [e for e in equipos if clave(nombre) in clave(e)]
    if len(coincidencias) == 1:
        return coincidencias[0]
    if not coincidencias:
        sys.exit(f"No encontré '{nombre}'. Usa: python src/modelo.py equipos")
    sys.exit(f"'{nombre}' es ambiguo: {coincidencias}")


def resultado_real(gl: int, gv: int) -> int:
    """0 = gana local, 1 = empate, 2 = gana visita."""
    return 0 if gl > gv else (1 if gl == gv else 2)


def evaluar() -> None:
    """Prueba en la última temporada completa (todos los partidos, también los de los ascendidos)."""
    from comparar import Actual, Frecuencias, Goles, Vigente, estatica, ic_bootstrap, metricas, movil, por_partido, resultado

    df, oficiales = cargar_partidos(), cargar_partidos(con_secretaria=True)
    for d in (df, oficiales):
        d["dia"] = d["fecha"].dt.tz_convert("America/Santiago").dt.date
    ultima = int(df["temporada"].max())
    test = df[df["temporada"] == ultima]
    y = resultado(test["gl"], test["gv"])
    print(f"Entrena con {sorted(int(t) for t in df['temporada'].unique() if t < ultima)}, prueba en {ultima} ({len(test)} partidos)")
    print("Es una prueba hacia atrás en un torneo ya mirado al elegir el modelo.\n")

    modelos = {
        "Dixon-Coles + ridge": lambda: Vigente(),
        "— con fuerzas tal cual": lambda: Goles(),
        "Poisson anterior (GLM)": lambda: Actual(),
        "Base (frecuencias)": lambda: Frecuencias(),
    }
    for modo, protocolo, explicacion in [
        ("estática", estatica, "entrena una vez y predice toda la temporada"),
        ("móvil", movil, "antes de cada día de partidos reentrena con todo lo jugado"),
    ]:
        print(f"Modo {modo} ({explicacion}):")
        print(f"  {'':<24}{'log loss':>9}{'Brier':>8}{'RPS':>8}{'acierto':>9}{'ECE':>7}")
        perdidas = {}
        for nombre, fab in modelos.items():
            p = protocolo(df, fab, ultima, oficiales if nombre == "Dixon-Coles + ridge" else None)
            perdidas[nombre] = por_partido(p, y)
            m = metricas(p, y)
            print(f"  {nombre:<24}{m['log loss']:>9.3f}{m['Brier']:>8.3f}{m['RPS']:>8.3f}{m['acierto']:>9.1%}{m['ECE']:>7.3f}")
        for otro in list(modelos)[1:]:
            d, lo, hi = ic_bootstrap(perdidas["Dixon-Coles + ridge"], perdidas[otro], test["dia"])
            print(f"  Diferencia de log loss contra «{otro.removeprefix('— ')}»: {d:+.4f} (IC 95%: {lo:+.4f} a {hi:+.4f})")
        print()
    print("Más bajo = mejor (salvo acierto). Si el modelo no le gana a la base, algo anda mal.")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
    elif args[0] == "evaluar":
        evaluar()
    else:
        modelo = modelo_vigente()
        if args[0] == "equipos":
            print("\n".join(modelo.equipos))
        elif args[0] == "predecir" and len(args) == 3:
            local = buscar_equipo(args[1], modelo.equipos)
            visita = buscar_equipo(args[2], modelo.equipos)
            r = modelo.predecir(local, visita)
            print(f"{r['local']} vs {r['visita']}")
            print(f"  Goles esperados: {r['goles_esperados'][0]} - {r['goles_esperados'][1]}")
            from porcentajes import repartir
            pl, pe, pv = repartir([r["p_local"], r["p_empate"], r["p_visita"]], 1)
            print(f"  Local {pl:.1f}% | Empate {pe:.1f}% | Visita {pv:.1f}%")
            print(f"  Marcador más probable: {r['marcador_probable']}")
        else:
            print(__doc__)
