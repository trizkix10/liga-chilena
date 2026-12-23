"""Compara el modelo actual con los candidatos de src/modelos_nuevos.py.

Sin datos del futuro:
  1. Los hiperparámetros (vida media, ridge, K de Elo, ...) se eligen SOLO con
     las temporadas 2023–2025, entrenando con lo anterior a cada día.
  2. Con esos valores fijos se prueba en 2026 de dos formas:
     - estática: entrena 2022–2025 y predice todo 2026 de una vez;
     - móvil: antes de cada día de partidos de 2026 se reentrena con todo lo
       jugado antes de ese día.

Métricas: log loss, Brier, RPS, acierto y error de calibración (ECE).

Uso:
    python src/comparar.py            # completo (unos minutos)
    python src/comparar.py --rapido   # grilla chica, para probar
"""
import itertools
import sys
import time

import numpy as np
import pandas as pd

from modelo import (DEBILES_REF, ModeloGoles, ModeloPoissonGLM, cargar_partidos, matriz_marcadores,
                    modelo_torneo, resultado_1x2, temporadas_por_equipo)
from modelos_nuevos import ModeloElo

VALIDACION, PRUEBA = [2023, 2024, 2025], 2026


# ---------------------------------------------------------------- métricas
def resultado(gl, gv) -> np.ndarray:
    gl, gv = np.asarray(gl), np.asarray(gv)
    return np.where(gl > gv, 0, np.where(gl == gv, 1, 2))


def ece(p: np.ndarray, y: np.ndarray, bins: int = 5) -> float:
    """Error de calibración: |probabilidad media − frecuencia real| por tramo, promediado en las 3 clases."""
    total = 0.0
    for k in range(3):
        pk, ok = p[:, k], (y == k).astype(float)
        tramo = np.minimum((pk * bins).astype(int), bins - 1)
        for b in range(bins):
            m = tramo == b
            if m.any():
                total += m.mean() * abs(pk[m].mean() - ok[m].mean())
    return total / 3


def metricas(p: np.ndarray, y: np.ndarray) -> dict:
    n = len(y)
    o = np.zeros_like(p)
    o[np.arange(n), y] = 1
    rps = 0.5 * (((p.cumsum(1) - o.cumsum(1))[:, :2]) ** 2).sum(1)
    return {
        "log loss": float(-np.log(np.clip(p[np.arange(n), y], 1e-12, 1)).mean()),
        "Brier": float(((p - o) ** 2).sum(1).mean()),
        "RPS": float(rps.mean()),
        "acierto": float((p.argmax(1) == y).mean()),
        "ECE": ece(p, y),
    }


def por_partido(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return -np.log(np.clip(p[np.arange(len(y)), y], 1e-12, 1))


def ic_bootstrap(a: np.ndarray, b: np.ndarray, dias, n: int = 10_000, semilla: int = 0) -> tuple[float, float, float]:
    """Diferencia media (a − b) con intervalo del 95 % por bootstrap pareado, remuestreando fechas completas:
    los partidos de un mismo día (`dias`, uno por partido) entran o salen juntos."""
    g = pd.DataFrame({"d": a - b, "dia": list(dias)}).groupby("dia")["d"].agg(["sum", "size"]).to_numpy()
    i = np.random.default_rng(semilla).integers(0, len(g), (n, len(g)))
    medias = g[i, 0].sum(1) / g[i, 1].sum(1)
    return float((a - b).mean()), float(np.percentile(medias, 2.5)), float(np.percentile(medias, 97.5))


# ---------------------------------------------------------------- modelos
class Frecuencias:
    def entrenar(self, df, **_):
        f = np.bincount(resultado(df["gl"], df["gv"]), minlength=3)
        self.p = f / f.sum()
        return self

    def probabilidades(self, *_):
        return self.p


class Actual:
    """El modelo anterior (GLM de Poisson), con un equipo nuevo = promedio de los 4 más débiles."""

    def entrenar(self, df, **_):
        m = ModeloPoissonGLM().entrenar(df)
        par = m.resultado.params
        att = pd.Series({e: par.get(f"C(equipo)[T.{e}]", 0.0) for e in m.equipos})
        dfn = pd.Series({e: par.get(f"C(rival)[T.{e}]", 0.0) for e in m.equipos})
        self.base, self.loc, self.att, self.dfn = par["Intercept"], par["es_local"], att, dfn
        ultima = temporadas_por_equipo(df)[int(df["temporada"].max())]
        debiles = (att[list(ultima)] - dfn[list(ultima)]).nsmallest(DEBILES_REF).index
        self.att_n, self.dfn_n = att[debiles].mean(), dfn[debiles].mean()
        return self

    def probabilidades(self, local, visita, temporada=None):
        al, dl = (self.att[local], self.dfn[local]) if local in self.att else (self.att_n, self.dfn_n)
        av, dv = (self.att[visita], self.dfn[visita]) if visita in self.att else (self.att_n, self.dfn_n)
        return resultado_1x2(matriz_marcadores(np.exp(self.base + self.loc + al + dv), np.exp(self.base + av + dl)))


class Goles:
    def __init__(self, **cfg):
        self.cfg = cfg

    def entrenar(self, df, temporada=None, equipos=None, **_):
        self.m = ModeloGoles(**self.cfg).entrenar(df, temporada, equipos)
        return self

    def probabilidades(self, local, visita, temporada=None):
        return self.m.probabilidades(local, visita, temporada)


class Vigente:
    """El que usa la página: `Goles` con las fuerzas de `fuerzas_torneo`. `otros`: los partidos oficiales jugados hasta
    ese día, para contar cuántos lleva cada equipo en el torneo; sin ellos se cuentan los de `df`."""

    def entrenar(self, df, temporada, equipos, otros=None):
        self.m = modelo_torneo(df, df if otros is None else otros, temporada, equipos)
        return self

    def probabilidades(self, local, visita, temporada=None):
        return self.m.probabilidades(local, visita)


class Elo:
    def __init__(self, **cfg):
        self.cfg = cfg

    def entrenar(self, df, temporada=None, equipos=None):
        self.m = ModeloElo(**self.cfg).entrenar(df, temporada, equipos)
        return self

    def actualizar(self, df):
        self.m.actualizar(df)

    def probabilidades(self, local, visita, temporada=None):
        return self.m.probabilidades(local, visita)


class Combinacion:
    def __init__(self, a, b, peso_a: float):
        self.a, self.b, self.w = a, b, peso_a

    def entrenar(self, df, temporada=None, equipos=None):
        self.a.entrenar(df, temporada=temporada, equipos=equipos)
        self.b.entrenar(df, temporada=temporada, equipos=equipos)
        return self

    def actualizar(self, df):
        for m in (self.a, self.b):
            if hasattr(m, "actualizar"):
                m.actualizar(df)

    def probabilidades(self, local, visita, temporada=None):
        return self.w * self.a.probabilidades(local, visita, temporada) + (1 - self.w) * self.b.probabilidades(local, visita, temporada)


# ---------------------------------------------------------------- protocolos
def equipos_de(df, temporada) -> set[str]:
    g = df[df["temporada"] == temporada]
    return set(g["local"]) | set(g["visita"])


def estatica(df, fabrica, temporada, otros=None) -> np.ndarray:
    """Entrena con todo lo anterior a `temporada` y la predice completa.
    otros: partidos de fuera de Primera para entrenar; solo se usan los jugados antes del primer día del torneo."""
    train, test = df[df["temporada"] < temporada], df[df["temporada"] == temporada]
    extra = {} if otros is None else {"otros": otros[otros["dia"] < test["dia"].min()]}
    m = fabrica().entrenar(train, temporada=temporada, equipos=equipos_de(df, temporada), **extra)
    return np.array([m.probabilidades(l, v, temporada) for l, v in zip(test["local"], test["visita"])])


def movil(df, fabrica, temporada, otros=None) -> np.ndarray:
    """Antes de cada día de partidos reentrena con todo lo jugado antes de ese día (también los de `otros`).
    Elo (y las combinaciones con Elo) se actualizan partido a partido, que es lo mismo."""
    test = df[df["temporada"] == temporada]
    dias = sorted(test["dia"].unique())
    salida = np.zeros((len(test), 3))
    pos = {i: k for k, i in enumerate(test.index)}
    m = fabrica()
    incremental = hasattr(m, "actualizar")
    if incremental:
        m.entrenar(df[df["temporada"] < temporada], temporada=temporada, equipos=equipos_de(df, temporada))
    for d in dias:
        hoy = test[test["dia"] == d]
        if not incremental:
            extra = {} if otros is None else {"otros": otros[otros["dia"] < d]}
            m = fabrica().entrenar(df[df["dia"] < d], temporada=temporada, equipos=equipos_de(df, temporada), **extra)
        for i, p in hoy.iterrows():
            salida[pos[i]] = m.probabilidades(p["local"], p["visita"], temporada)
        if incremental:
            m.actualizar(hoy)
    return salida


# ---------------------------------------------------------------- búsqueda en 2023–2025
def movil_varias(df, fabrica, temporadas) -> np.ndarray:
    return np.vstack([movil(df, fabrica, t) for t in temporadas])


def elegir(df, nombre, configs, fabrica_de, y_val) -> tuple[dict, dict, np.ndarray]:
    mejor, mejor_ll, mejor_p = None, np.inf, None
    t0 = time.time()
    for cfg in configs:
        p = movil_varias(df, lambda: fabrica_de(cfg), VALIDACION)
        ll = metricas(p, y_val)["log loss"]
        if ll < mejor_ll:
            mejor, mejor_ll, mejor_p = cfg, ll, p
    print(f"  {nombre:<28} {len(configs):>3} configuraciones, mejor {mejor} (log loss validación = {mejor_ll:.4f}) [{time.time() - t0:.0f}s]")
    return mejor, metricas(mejor_p, y_val), mejor_p


def main(rapido: bool = False) -> None:
    df = cargar_partidos()
    df["dia"] = df["fecha"].dt.tz_convert("America/Santiago").dt.date
    val = pd.concat([df[df.temporada == t] for t in VALIDACION])
    y_val = resultado(val["gl"], val["gv"])
    y_test = resultado(df.loc[df.temporada == PRUEBA, "gl"], df.loc[df.temporada == PRUEBA, "gv"])

    vidas = [180, 365, 730] if rapido else [120, 180, 270, 365, 540, 730, None]
    ridges = [0, 3] if rapido else [0, 1, 3, 10, 30]
    print(f"Validación (elegir hiperparámetros): temporadas {VALIDACION}, {len(y_val)} partidos, modo móvil")

    cfg_vm, _, _ = elegir(df, "Poisson, vida media", [dict(vida_media_dias=v, ridge=0, dixon_coles=False) for v in vidas],
                          lambda c: Goles(**c), y_val)
    grilla = [dict(vida_media_dias=v, ridge=r, ascenso=a, dixon_coles=False) for v, r, a in itertools.product(vidas, ridges, [False, True])]
    cfg_pr, _, p_pr = elegir(df, "Poisson ridge + ascenso", grilla, lambda c: Goles(**c), y_val)
    cfg_dc, _, p_dc = elegir(df, "Dixon-Coles", [dict(cfg_pr, dixon_coles=True)], lambda c: Goles(**c), y_val)
    ks = [15, 30] if rapido else [10, 15, 20, 25, 30, 40]
    hs = [50, 90] if rapido else [30, 50, 70, 90, 110]
    arr = [0.7, 1.0] if rapido else [0.5, 0.7, 0.85, 1.0]
    cfg_elo, _, p_elo = elegir(df, "Elo", [dict(k=k, h=h, arrastre=a) for k, h, a in itertools.product(ks, hs, arr)],
                               lambda c: Elo(**c), y_val)

    goles_cfg = cfg_dc if metricas(p_dc, y_val)["log loss"] < metricas(p_pr, y_val)["log loss"] else cfg_pr
    p_goles = p_dc if goles_cfg is cfg_dc else p_pr
    pesos = np.round(np.arange(0, 1.01, 0.1), 1)
    lls = [metricas(w * p_goles + (1 - w) * p_elo, y_val)["log loss"] for w in pesos]
    w = float(pesos[int(np.argmin(lls))])
    print(f"  {'Combinación':<28} peso del modelo de goles = {w} (log loss validación = {min(lls):.4f})")

    candidatos = {
        "Base (frecuencias)": lambda: Frecuencias(),
        "Actual (Poisson, vm 365 d)": lambda: Actual(),
        "Poisson, vida media ajustada": lambda: Goles(**cfg_vm),
        "Poisson ridge + ascenso": lambda: Goles(**cfg_pr),
        "Dixon-Coles": lambda: Goles(**cfg_dc),
        "Elo": lambda: Elo(**cfg_elo),
        "Combinación goles + Elo": lambda: Combinacion(Goles(**goles_cfg), Elo(**cfg_elo), w),
    }

    test = df[df["temporada"] == PRUEBA]
    antes = set(df.loc[df.temporada < PRUEBA, "local"]) | set(df.loc[df.temporada < PRUEBA, "visita"])
    conocidos = (test["local"].isin(antes) & test["visita"].isin(antes)).to_numpy()

    resultados = {}
    for modo, protocolo in [("estática", estatica), ("móvil", movil)]:
        print(f"\nPrueba {PRUEBA}, modo {modo}: {len(y_test)} partidos")
        filas, perdidas = [], {}
        for nombre, fab in candidatos.items():
            p = protocolo(df, fab, PRUEBA)
            perdidas[nombre] = por_partido(p, y_test)
            filas.append({"modelo": nombre, **metricas(p, y_test)})
            if modo == "estática":
                filas[-1]["log loss 164"] = metricas(p[conocidos], y_test[conocidos])["log loss"]
                filas[-1]["acierto 164"] = metricas(p[conocidos], y_test[conocidos])["acierto"]
            resultados[(modo, nombre)] = p
        tabla = pd.DataFrame(filas).set_index("modelo")
        ref = perdidas["Actual (Poisson, vm 365 d)"]
        tabla["Δ log loss vs actual [IC 95%]"] = [
            "—" if n.startswith("Actual") else "{:+.3f} [{:+.3f}, {:+.3f}]".format(*ic_bootstrap(perdidas[n], ref, test["dia"]))
            for n in tabla.index
        ]
        with pd.option_context("display.width", 200, "display.max_columns", 20):
            print(tabla.to_string(float_format=lambda x: f"{x:.3f}"))

    # Calibración del mejor candidato en modo móvil (tramos de probabilidad de victoria local)
    print("\nCalibración, modo móvil (probabilidad de que gane el local):")
    gana_local = (y_test == 0).astype(float)
    for nombre in ["Actual (Poisson, vm 365 d)", "Dixon-Coles", "Combinación goles + Elo"]:
        p = resultados[("móvil", nombre)][:, 0]
        tramos = pd.cut(p, [0, .3, .4, .5, .6, 1])
        t = pd.DataFrame({"tramo": tramos, "pred": p, "real": gana_local}).groupby("tramo", observed=True).agg(
            n=("pred", "size"), predicho=("pred", "mean"), real=("real", "mean"))
        print(f"  {nombre}\n" + t.to_string(float_format=lambda x: f"{x:.2f}"))


if __name__ == "__main__":
    main(rapido="--rapido" in sys.argv)
