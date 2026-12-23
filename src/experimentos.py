"""Experimentos para mejorar el modelo, uno a la vez y sin mirar 2026 al elegir.

  1. Ascendidos: distintas fuerzas para un equipo recién ascendido.
  2. Vida media y ridge: grilla conjunta.
  3. Pi-ratings y Elo, con regresión logística ordinal.
  4. Combinación de Dixon-Coles con el mejor alternativo.

`validar` usa solo 2023–2025 (descarta la prueba antes de calcular) en modo móvil: antes de cada
día reentrena con lo anterior. `probar` compara en 2026 la línea base con la configuración FINAL.
Los intervalos remuestrean fechas completas (todos los partidos de un día juntos).

Uso:
    python src/experimentos.py validar
    python src/experimentos.py probar
    python src/experimentos.py historia          # ¿sirve entrenar también con 2017–2021? (src/historica.py)
    python src/experimentos.py historia-probar   # lo mismo en 2026, una sola vez
    python src/experimentos.py divisiones        # ¿sirve entrenar con Primera B y Copa Chile? (src/primera_b.py)
    python src/experimentos.py divisiones-probar # lo mismo en 2026, una sola vez
    python src/experimentos.py ascendidos        # efecto de acercar a los ascendidos a los 4 más débiles, no a 0
    python src/experimentos.py regresion         # ¿conviene REGRESION = 0.7 o 1.0 al proyectar un torneo completo?
    python src/experimentos.py regresion-probar  # lo mismo en 2026, una sola vez
"""
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")   # el paralelismo es por proceso, no dentro de cada ajuste

import itertools
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from comparar import PRUEBA, VALIDACION, Elo, Frecuencias, Goles, estatica, ic_bootstrap, metricas, movil, por_partido, resultado
from modelo import (DEBILES_REF, ModeloDixonColes, ModeloGoles, ajustar_rho, cargar_partidos, es_ascendido, fuerzas_torneo,
                    matriz_marcadores, pesos_temporales, resultado_1x2, temporadas_por_equipo)
from divisiones import ModeloDivisiones, cargar_otros
from modelos_nuevos import ModeloPi
from arranque import fuerzas_de
from prediccion_2027 import simular_2027
from simulacion import DESCENSOS, estadisticas

BASE = dict(vida_media_dias=365, ridge=3.0)   # el modelo antes de estos experimentos
# Elegido con `validar` y fijado antes de correr `probar`.
CANDIDATO = dict(vida_media_dias=90, ridge=8.0, centro_ascendido=0.15)
ELO = dict(k=2, h=150, arrastre=0.15)
PESO_DC = 0.6                                 # Dixon-Coles + Elo: solo informativo, no da marcadores
PROCESOS = max(1, min(8, (os.cpu_count() or 2) - 2))


# ---------------------------------------------------------------- modelos
class ModeloVariante(ModeloGoles):
    """ModeloGoles con otras formas de tratar a los ascendidos (sin opciones, el modelo de antes de los experimentos).

    ref_completa: busca los 4 más débiles en la última temporada con todos sus equipos, como hace hoy
        ModeloGoles. Sin esto, en las primeras fechas de un torneo salen solo de los equipos que ya debutaron.
    centro_ascendido: hacia dónde acerca el ridge a los ascendidos (los demás, hacia 0).
        None = hacia 0; un número δ = hacia ataque −δ y defensa +δ; "debiles" = hacia los 4 más débiles.
    """

    def __init__(self, ref_completa: bool = False, centro_ascendido: float | str | None = None, **cfg):
        super().__init__(**cfg)
        self.ref_completa, self.centro_ascendido = ref_completa, centro_ascendido

    def entrenar(self, df: pd.DataFrame) -> "ModeloVariante":
        if self.ascenso:
            return super().entrenar(df)
        local, visita, temps = df["local"].tolist(), df["visita"].tolist(), df["temporada"].tolist()
        self.por_temporada = {}
        for t, e in {*zip(temps, local), *zip(temps, visita)}:
            self.por_temporada.setdefault(t, set()).add(e)
        self.equipos = sorted(set(local) | set(visita))
        n, idx = len(self.equipos), {e: i for i, e in enumerate(self.equipos)}
        il, iv = np.array([idx[e] for e in local]), np.array([idx[e] for e in visita])
        yl, yv = df["gl"].to_numpy(float), df["gv"].to_numpy(float)
        w = pesos_temporales(df["fecha"], self.vida_media_dias)
        ascendidos = {e for t, eqs in self.por_temporada.items() for e in eqs if es_ascendido(e, t, self.por_temporada)}
        es_asc = np.array([e in ascendidos for e in self.equipos], float)

        def ajustar(centro_att: float, centro_dfn: float) -> None:
            centro = np.concatenate([[0, 0], centro_att * es_asc, centro_dfn * es_asc])

            def objetivo(theta):   # el mismo de ModeloGoles, con el ridge medido desde `centro`
                att, dfn = theta[2:2 + n], theta[2 + n:]
                log_l, log_v = theta[0] + theta[1] + att[il] + dfn[iv], theta[0] + att[iv] + dfn[il]
                lam_l, lam_v = np.exp(log_l), np.exp(log_v)
                desvio = theta - centro
                desvio[:2] = 0
                el, ev = w * (lam_l - yl), w * (lam_v - yv)
                g = 2 * self.ridge * desvio
                g[0], g[1] = el.sum() + ev.sum(), el.sum()
                g[2:2 + n] += np.bincount(il, el, n) + np.bincount(iv, ev, n)
                g[2 + n:] += np.bincount(iv, el, n) + np.bincount(il, ev, n)
                return np.sum(w * (lam_l - yl * log_l + lam_v - yv * log_v)) + self.ridge * (desvio @ desvio), g

            theta0 = np.zeros(2 + 2 * n)
            theta0[0] = np.log(max((yl.mean() + yv.mean()) / 2, 0.1))
            theta = minimize(objetivo, theta0, jac=True, method="L-BFGS-B").x
            self.base, self.local, self.asc_att, self.asc_def = float(theta[0]), float(theta[1]), 0.0, 0.0
            self.v_att, self.v_dfn = theta[2:2 + n], theta[2 + n:]
            t = max(self.por_temporada)
            previa = self.por_temporada.get(t - 1, set())
            if self.ref_completa and len(self.por_temporada[t]) < len(previa):
                t -= 1
            i = np.array([idx[e] for e in self.por_temporada[t]])
            i = i[np.argsort(self.v_att[i] - self.v_dfn[i])[:DEBILES_REF]]
            self.att_nuevo, self.dfn_nuevo = float(self.v_att[i].mean()), float(self.v_dfn[i].mean())

        if self.centro_ascendido is None:
            ajustar(0.0, 0.0)
        elif self.centro_ascendido == "debiles":
            ajustar(0.0, 0.0)
            ajustar(self.att_nuevo, self.dfn_nuevo)
        else:
            ajustar(-self.centro_ascendido, self.centro_ascendido)
            self.att_nuevo, self.dfn_nuevo = -self.centro_ascendido, self.centro_ascendido

        self.att = dict(zip(self.equipos, self.v_att.tolist()))
        self.dfn = dict(zip(self.equipos, self.v_dfn.tolist()))
        lam_l = np.exp(self.base + self.local + self.v_att[il] + self.v_dfn[iv])
        lam_v = np.exp(self.base + self.v_att[iv] + self.v_dfn[il])
        self.rho = ajustar_rho(yl, yv, lam_l, lam_v, w) if self.dixon_coles else 0.0
        return self


class Variante(Goles):
    def entrenar(self, df, **_):
        self.m = ModeloVariante(**self.cfg).entrenar(df)
        return self


class Desde(Goles):
    """El modelo del proyecto, entrenado solo con las temporadas desde `desde`. No recibe a los participantes, así que
    acerca a todos los equipos a 0: es el modelo con el que se midieron estos experimentos."""

    def __init__(self, desde: int):
        super().__init__()
        self.desde = desde

    def entrenar(self, df, **_):
        return super().entrenar(df[df["temporada"] >= self.desde])


class Divisiones(Goles):
    """Primera y Primera B juntas (src/divisiones.py). copa=False deja fuera la Copa Chile."""

    def __init__(self, copa: bool = True, **cfg):
        super().__init__(**cfg)
        self.copa = copa

    def entrenar(self, df, otros, **_):
        self.m = ModeloDivisiones(**self.cfg).entrenar(df, otros if self.copa else otros[otros["competencia"] != "Copa Chile"])
        return self


class Pi(Elo):
    def entrenar(self, df, temporada=None, equipos=None):
        self.m = ModeloPi(**self.cfg).entrenar(df, temporada, equipos)
        return self


_CUPOS: dict = {}   # se repiten todos los días de una temporada


def cupos_de(df: pd.DataFrame, temporada: int, equipos: set[str]) -> dict[int, dict[str, str]]:
    """{temporada: {equipo: cupo}}. El que baja deja su cupo y el que sube lo toma. Los que bajan se ordenan
    por la tabla; el orden de los que suben no está en los datos, así que van por orden alfabético."""
    anteriores = df[df["temporada"] < temporada]
    llave = (temporada, len(anteriores), frozenset(equipos))
    if llave not in _CUPOS:
        por_temp = temporadas_por_equipo(anteriores) | {temporada: set(equipos)}
        orden = sorted(por_temp)
        cupos = {orden[0]: {e: f"cupo {i}" for i, e in enumerate(sorted(por_temp[orden[0]]))}}
        for previa, t in zip(orden, orden[1:]):
            tabla = estadisticas(anteriores[anteriores["temporada"] == previa]).sort_values(["pts", "dif", "gf"], ascending=False)
            bajan = [e for e in tabla.index if e not in por_temp[t]]
            suben = sorted(por_temp[t] - por_temp[previa])
            cupos[t] = {e: c for e, c in cupos[previa].items() if e in por_temp[t]}
            cupos[t] |= {e: cupos[previa][b] for e, b in zip(suben, bajan)}
        _CUPOS[llave] = cupos
    return _CUPOS[llave]


class Heredado(Variante):
    """Smit, Ravazzolo y Rossini (2020): cada ascendido sigue con los parámetros de un equipo que bajó."""

    def entrenar(self, df, temporada=None, equipos=None):
        cupos = cupos_de(df, temporada, equipos)
        self.cupo = cupos[temporada]
        nombres = {c: [cupos[t][e] for t, e in zip(df["temporada"], df[c])] for c in ("local", "visita")}
        return super().entrenar(df.assign(**nombres))

    def probabilidades(self, local, visita, temporada=None):
        return super().probabilidades(self.cupo[local], self.cupo[visita], temporada)


TIPOS = {"proyecto": Goles, "desde": Desde, "divisiones": Divisiones, "goles": Variante, "elo": Elo, "pi": Pi, "heredado": Heredado, "frecuencias": lambda **_: Frecuencias()}


# ---------------------------------------------------------------- cálculo en paralelo
def _iniciar(df: pd.DataFrame, otros: pd.DataFrame | None = None) -> None:
    global _DF, _OTROS
    _DF, _OTROS = df, otros


SMIT = "hereda de un descendido (Smit)"


def _tarea(args) -> np.ndarray:
    tipo, cfg, temporada, protocolo = args
    return protocolo(_DF, lambda: TIPOS[tipo](**cfg), temporada, _OTROS if tipo == "divisiones" else None)


def predecir(pool, tipo: str, configs: list[dict], temporadas: list[int], protocolo=movil) -> list[np.ndarray]:
    """Probabilidades de cada configuración, con las temporadas una tras otra."""
    tareas = [(tipo, c, t, protocolo) for c in configs for t in temporadas]
    r = list(pool.map(_tarea, tareas))
    k = len(temporadas)
    return [np.vstack(r[i * k:(i + 1) * k]) for i in range(len(configs))]


# ---------------------------------------------------------------- medidas
class Partidos:
    """Los partidos de unas temporadas, con lo necesario para medir."""

    def __init__(self, df: pd.DataFrame, temporadas: list[int]):
        d = pd.concat([df[df["temporada"] == t] for t in temporadas])
        pt = temporadas_por_equipo(df)
        self.y, self.dias, self.temp = resultado(d["gl"], d["gv"]), d["dia"].to_numpy(), d["temporada"].to_numpy()
        self.asc = np.array([es_ascendido(l, t, pt) or es_ascendido(v, t, pt)
                             for l, v, t in zip(d["local"], d["visita"], d["temporada"])])

    def ll(self, p: np.ndarray) -> float:
        return metricas(p, self.y)["log loss"]

    def tabla(self, probs: dict[str, np.ndarray], ref: str) -> pd.DataFrame:
        base, filas = por_partido(probs[ref], self.y), {}
        for nombre, p in probs.items():
            perdida, a = por_partido(p, self.y), self.asc
            f = {**metricas(p, self.y), **{str(t): perdida[self.temp == t].mean() for t in sorted(set(self.temp))}}
            m = metricas(p[a], self.y[a])
            f |= {"asc LL": m["log loss"], "asc RPS": m["RPS"], "asc Brier": m["Brier"], "asc acierto": m["acierto"], "asc ECE": m["ECE"]}
            if nombre != ref:
                f["Δ LL [IC 95%]"] = "{:+.4f} [{:+.4f}, {:+.4f}]".format(*ic_bootstrap(perdida, base, self.dias))
                f["Δ LL asc [IC 95%]"] = "{:+.4f} [{:+.4f}, {:+.4f}]".format(*ic_bootstrap(perdida[a], base[a], self.dias[a]))
            filas[nombre] = f
        return pd.DataFrame(filas).T.fillna("—")


def mostrar(t: pd.DataFrame) -> None:
    print(t.to_string(float_format=lambda x: f"{x:.4f}"))


def hacia_adelante(v: Partidos, probs: list[np.ndarray], ref: np.ndarray) -> str:
    """¿Sirve elegir por validación? Elige con las temporadas previas y mide en la siguiente."""
    salida = []
    for t in VALIDACION[1:]:
        antes, ahora = v.temp < t, v.temp == t
        i = int(np.argmin([por_partido(p[antes], v.y[antes]).mean() for p in probs]))
        d = por_partido(probs[i][ahora], v.y[ahora]).mean() - por_partido(ref[ahora], v.y[ahora]).mean()
        salida.append(f"{t}: {d:+.4f}")
    return ", ".join(salida)


# ---------------------------------------------------------------- 2023–2025
ASCENDIDOS = {
    "actual": {},
    "4 débiles, temporada completa": dict(ref_completa=True),
    "parámetro ascenso": dict(ascenso=True),
    "ridge hacia los 4 débiles": dict(ref_completa=True, centro_ascendido="debiles"),
    **{f"ridge hacia δ={d}": dict(centro_ascendido=d) for d in (0.05, 0.1, 0.15, 0.2, 0.25, 0.3)},
}
VIDAS = [45, 60, 75, 90, 120, 180, 270, 365, 730, None]
RIDGES = [1, 3, 5, 8, 12, 20, 30]


def validar(df: pd.DataFrame) -> None:
    df = df[df["temporada"] <= max(VALIDACION)].copy()   # la prueba no entra ni por error
    df = df.astype({"local": object, "visita": object})  # texto de Python: se recorre mucho más rápido
    v = Partidos(df, VALIDACION)
    a, b = ModeloDixonColes().entrenar(df), ModeloVariante(**BASE).entrenar(df)
    assert max(abs(a.att[e] - b.att[e]) + abs(a.dfn[e] - b.dfn[e]) for e in a.att) < 1e-4, "la línea base no es la de src/modelo.py"
    print(f"Validación {VALIDACION}: {len(v.y)} partidos, {v.asc.sum()} con ascendidos, {len(set(v.dias))} fechas\n")
    with ProcessPoolExecutor(PROCESOS, initializer=_iniciar, initargs=(df,)) as pool:
        print("1) ASCENDIDOS (vida media 365, ridge 3)")
        ps = predecir(pool, "goles", [{**BASE, **c} for c in ASCENDIDOS.values()], VALIDACION)
        probs = dict(zip(ASCENDIDOS, ps))
        probs[SMIT] = predecir(pool, "heredado", [BASE], VALIDACION)[0]
        elegidas = {"actual": ("goles", BASE)}
        base = probs["actual"]
        mostrar(v.tabla(probs, "actual"))

        print("\n2) VIDA MEDIA × RIDGE (log loss)")
        grilla = [dict(vida_media_dias=a, ridge=float(r)) for a, r in itertools.product(VIDAS, RIDGES)]
        for nombre in ["actual", "ridge hacia los 4 débiles", "ridge hacia δ=0.15", SMIT]:
            tipo = "heredado" if nombre == SMIT else "goles"
            cfgs = [{**c, **ASCENDIDOS.get(nombre, {})} for c in grilla]
            ps = predecir(pool, tipo, cfgs, VALIDACION)
            lls = np.array([v.ll(p) for p in ps])
            i = int(lls.argmin())
            print(f"\nAscendidos: {nombre}. Mejor {cfgs[i]}")
            print(pd.DataFrame(lls.reshape(len(VIDAS), -1), index=[str(x) for x in VIDAS], columns=RIDGES).to_string(float_format=lambda x: f"{x:.4f}"))
            print("  elegir con el pasado y medir en la temporada siguiente:", hacia_adelante(v, ps, base))
            probs[f"grilla + {nombre}"] = ps[i]
            elegidas[f"grilla + {nombre}"] = (tipo, cfgs[i])
        mostrar(v.tabla({k: p for k, p in probs.items() if k == "actual" or k.startswith("grilla")}, "actual"))

        print("\nControl, modo estático (predice la temporada completa antes de que empiece, como la proyección)")
        ps = [predecir(pool, tipo, [c], VALIDACION, estatica)[0] for tipo, c in elegidas.values()]
        mostrar(v.tabla(dict(zip(elegidas, ps)), "actual"))

        print("\n3) RATINGS")
        alternativos = {}
        for tipo, cfgs in {
            "pi": [dict(lam=a, gamma=g, arrastre=r) for a, g, r in itertools.product(
                [0.035, 0.07, 0.1, 0.15, 0.2, 0.3], [0.1, 0.3, 0.5, 0.7], [0.0, 0.2, 0.4, 0.7, 1.0])],
            "elo": [dict(k=k, h=h, arrastre=r) for k, h, r in itertools.product(
                [2, 3, 5, 10, 20], [90, 110, 130, 150], [0.0, 0.15, 0.3, 0.5, 0.8, 1.0])],
        }.items():
            ps = predecir(pool, tipo, cfgs, VALIDACION)
            i = int(np.argmin([v.ll(p) for p in ps]))
            print(f"{tipo}: {len(cfgs)} configuraciones, mejor {cfgs[i]}; hacia adelante: {hacia_adelante(v, ps, base)}")
            alternativos[tipo] = ps[i]
        mostrar(v.tabla({"actual": base, **alternativos}, "actual"))

        print("\n4) COMBINACIÓN (peso de Dixon-Coles)")
        goles = min((k for k in elegidas), key=lambda k: v.ll(probs[k]))
        print(f"Dixon-Coles usado: {goles}")
        pesos = np.round(np.arange(0, 1.01, 0.1), 1)
        for tipo, p in alternativos.items():
            print(f"  con {tipo}: " + "  ".join(f"{w}: {v.ll(w * probs[goles] + (1 - w) * p):.4f}" for w in pesos))
            w = min(pesos, key=lambda w: v.ll(w * probs[goles] + (1 - w) * p))
            alternativos[tipo] = w * probs[goles] + (1 - w) * p
        mostrar(v.tabla({"actual": base, "solo Dixon-Coles": probs[goles],
                         **{f"DC + {t}": p for t, p in alternativos.items()}}, "solo Dixon-Coles"))


# ---------------------------------------------------------------- 2026
def probar(df: pd.DataFrame) -> None:
    """Se corre una vez, con todo fijado. Limitación: 2026 ya se había mirado al elegir la vida media de BASE."""
    df = df.astype({"local": object, "visita": object})
    v = Partidos(df, [PRUEBA])
    print(f"Prueba {PRUEBA}: {len(v.y)} partidos, {v.asc.sum()} con ascendidos, {len(set(v.dias))} fechas")
    modelos = {"línea base": ("goles", BASE), "candidato": ("goles", CANDIDATO), "elo": ("elo", ELO),
               "frecuencias": ("frecuencias", {})}
    with ProcessPoolExecutor(PROCESOS, initializer=_iniciar, initargs=(df,)) as pool:
        for modo, protocolo in [("móvil", movil), ("estático", estatica)]:
            futuros = {k: pool.submit(_tarea, (tipo, c, PRUEBA, protocolo)) for k, (tipo, c) in modelos.items()}
            probs = {k: f.result() for k, f in futuros.items()}
            probs["candidato + elo (info)"] = PESO_DC * probs["candidato"] + (1 - PESO_DC) * probs["elo"]
            print(f"\nModo {modo}")
            mostrar(v.tabla(probs, "línea base"))


# ---------------------------------------------------------------- historia 2017–2021
def historia(df: pd.DataFrame, temporadas: list[int]) -> None:
    """El mismo modelo con y sin las temporadas 2017–2021. No hay nada que elegir: solo cambian los datos."""
    df = df[df["temporada"] <= max(temporadas)].astype({"local": object, "visita": object})
    desde = int(df["temporada"].min())
    if desde >= 2022:
        sys.exit("La base no tiene 2017–2021: python src/historica.py importar")
    v = Partidos(df, temporadas)
    print(f"{temporadas}: {len(v.y)} partidos, {v.asc.sum()} con ascendidos, {len(set(v.dias))} fechas")
    with ProcessPoolExecutor(PROCESOS, initializer=_iniciar, initargs=(df,)) as pool:
        for modo, protocolo in [("móvil", movil), ("estático", estatica)]:
            ps = predecir(pool, "desde", [dict(desde=2022), dict(desde=desde)], temporadas, protocolo)
            print(f"\nModo {modo}")
            mostrar(v.tabla({"desde 2022": ps[0], f"desde {desde}": ps[1]}, "desde 2022"))


# ---------------------------------------------------------------- centro del ridge de los ascendidos
def ascendidos(df: pd.DataFrame, temporadas: list[int]) -> None:
    """El modelo del proyecto contra el mismo con todos acercados a 0, como era antes. Sin variantes ni nada que elegir:
    es una corrección de lógica y aquí solo se mide que no empeore."""
    df = df[df["temporada"] <= max(temporadas)].astype({"local": object, "visita": object})
    v = Partidos(df, temporadas)
    print(f"{temporadas}: {len(v.y)} partidos, {v.asc.sum()} con ascendidos, {len(set(v.dias))} fechas")
    with ProcessPoolExecutor(PROCESOS, initializer=_iniciar, initargs=(df,)) as pool:
        for modo, protocolo in [("móvil", movil), ("estático", estatica)]:
            probs = {"ascendidos hacia 0": predecir(pool, "desde", [dict(desde=2017)], temporadas, protocolo)[0],
                     "hacia los 4 débiles": predecir(pool, "proyecto", [{}], temporadas, protocolo)[0]}
            print(f"\nModo {modo}")
            mostrar(v.tabla(probs, "ascendidos hacia 0"))


# ---------------------------------------------------------------- Primera B y Copa Chile
# Fijado antes de medir. Se adopta la especificación principal si, en 2023–2025, el log loss de los partidos con
# ascendidos baja en modo móvil y en estático, y el del total no sube en ninguno de los dos. Las variantes solo
# muestran de qué depende el resultado: no compiten por el puesto.
DIVISIONES = {
    "dos divisiones (principal)": {},
    "variante: ridge hacia un solo centro": dict(centro_comun=True),
    "variante: sin Copa Chile": dict(copa=False),
    "variante: ρ solo con Primera": dict(rho_primera=True),
}


def divisiones(df: pd.DataFrame, otros: pd.DataFrame, temporadas: list[int]) -> None:
    df = df[df["temporada"] <= max(temporadas)].astype({"local": object, "visita": object})
    otros = otros[otros["temporada"] <= max(temporadas)].astype({"local": object, "visita": object})
    v, ref = Partidos(df, temporadas), "actual (solo Primera)"
    print(f"{temporadas}: {len(v.y)} partidos, {v.asc.sum()} con ascendidos, {len(set(v.dias))} fechas")
    with ProcessPoolExecutor(PROCESOS, initializer=_iniciar, initargs=(df, otros)) as pool:
        for modo, protocolo in [("móvil", movil), ("estático", estatica)]:
            probs = {ref: predecir(pool, "desde", [dict(desde=2017)], temporadas, protocolo)[0]}
            probs |= dict(zip(DIVISIONES, predecir(pool, "divisiones", list(DIVISIONES.values()), temporadas, protocolo)))
            print(f"\nModo {modo}")
            mostrar(v.tabla(probs, ref))
            print("Log loss con ascendidos por año:")
            print(pd.DataFrame({n: {t: por_partido(p, v.y)[v.asc & (v.temp == t)].mean() for t in temporadas}
                                for n, p in probs.items()}).T.to_string(float_format=lambda x: f"{x:.4f}"))


# ---------------------------------------------------------------- REGRESION de la proyección
# Fijado antes de medir: solo estos dos valores, y 1.0 se adopta únicamente si en 2023–2025 baja el log loss
# estático y también el error medio en puntos de todos los equipos.
REGRESIONES = [0.7, 1.0]


def regresion(df: pd.DataFrame, temporadas: list[int]) -> None:
    """Proyecta cada torneo con lo jugado antes de empezar, igual que src/prediccion_2027.py. Los puntos se comparan
    en los mismos partidos (sin los resueltos por secretaría); quién bajó sale de la tabla oficial, que sí los cuenta."""
    pt, oficiales = temporadas_por_equipo(df), cargar_partidos(con_secretaria=True)
    test = pd.concat([df[df["temporada"] == t] for t in temporadas])
    y, dias = resultado(test["gl"], test["gv"]), test["dia"].to_numpy()
    perdidas, equipos = {}, []
    for r in REGRESIONES:
        probs = []
        for t in temporadas:
            modelo = ModeloDixonColes().entrenar(df[df["temporada"] < t], t, pt[t])
            suben = sorted(pt[t] - pt[t - 1])
            siguen = sorted(pt[t] & pt[t - 1])
            base, local, f = fuerzas_de(modelo, pt[t])
            f = fuerzas_torneo(f, siguen, suben, regresion=r)
            att, dfn = f["ataque"], f["defensa"]
            torneo = df[df["temporada"] == t]
            p = np.array([resultado_1x2(matriz_marcadores(np.exp(base + local + att[l] + dfn[v]), np.exp(base + att[v] + dfn[l]), modelo.rho))
                          for l, v in zip(torneo["local"], torneo["visita"])])
            probs.append(p)
            real = estadisticas(torneo)
            tabla = estadisticas(oficiales[oficiales["temporada"] == t]).sort_values(["pts", "dif", "gf"], ascending=False)
            esperados = pd.Series(np.concatenate([p @ [3, 1, 0], p @ [0, 1, 3]])).groupby(
                np.concatenate([torneo["local"], torneo["visita"]])).sum()
            baja = simular_2027(siguen + suben, f, base, local, modelo.rho)["desciende"]
            equipos += [{"regresion": r, "año": t, "equipo": e, "asciende": e in suben, "pts": esperados[e], "real": real.loc[e, "pts"],
                         "p_baja": baja[e], "bajo": e in tabla.index[-DESCENSOS:]} for e in sorted(pt[t])]
        perdidas[r] = por_partido(np.vstack(probs), y)
        m = metricas(np.vstack(probs), y)
        print(f"REGRESION {r}: log loss estático {m['log loss']:.4f}   RPS {m['RPS']:.4f}   por año "
              + "  ".join(f"{t} {perdidas[r][(test['temporada'] == t).to_numpy()].mean():.4f}" for t in temporadas))
    d, lo, hi = ic_bootstrap(perdidas[1.0], perdidas[0.7], dias)
    print(f"Diferencia (1.0 − 0.7): {d:+.4f} [{lo:+.4f}, {hi:+.4f}], {len(y)} partidos, {len(set(dias))} fechas")

    q = pd.DataFrame(equipos).assign(error=lambda x: (x["pts"] - x["real"]).abs())
    print("\nError absoluto medio en puntos:")
    print(pd.DataFrame({"todos": q.groupby("regresion")["error"].mean(),
                        "ascendidos": q[q["asciende"]].groupby("regresion")["error"].mean(),
                        **{str(t): q[q["año"] == t].groupby("regresion")["error"].mean() for t in temporadas}}).to_string(float_format=lambda x: f"{x:.2f}"))
    print(f"  ({len(q) // 2} equipos-torneo, {int(q['asciende'].sum() // 2)} ascendidos)")

    print("\nDescensos esperados contra reales:")
    print(q.groupby(["regresion", "asciende"]).agg(equipos=("bajo", "size"), esperados=("p_baja", "sum"), reales=("bajo", "sum"))
          .to_string(float_format=lambda x: f"{x:.2f}"))
    print("Brier de la probabilidad de descender: " + "   ".join(
        f"{r}: {((g['p_baja'] - g['bajo']) ** 2).mean():.4f}" for r, g in q.groupby("regresion")))
    print("Probabilidad que tenía cada equipo que bajó:")
    print(q[q["bajo"]].pivot(index=["año", "equipo", "asciende"], columns="regresion", values="p_baja").to_string(float_format=lambda x: f"{x:.1%}"))


if __name__ == "__main__":
    datos = cargar_partidos()
    datos["dia"] = datos["fecha"].dt.tz_convert("America/Santiago").dt.date
    desde_2022 = datos[datos["temporada"] >= 2022]   # estos experimentos se midieron sin 2017–2021
    if sys.argv[1:] == ["validar"]:
        validar(desde_2022)
    elif sys.argv[1:] == ["probar"]:
        probar(desde_2022)
    elif sys.argv[1:] == ["historia"]:
        historia(datos, VALIDACION)
    elif sys.argv[1:] == ["historia-probar"]:
        historia(datos, [PRUEBA])
    elif sys.argv[1:] == ["ascendidos"]:
        ascendidos(datos, VALIDACION)
    elif sys.argv[1:] in (["regresion"], ["regresion-probar"]):
        regresion(datos, VALIDACION if sys.argv[1] == "regresion" else [PRUEBA])
    elif sys.argv[1:] in (["divisiones"], ["divisiones-probar"]):
        otros = cargar_otros()
        if otros.empty:
            sys.exit("Faltan Primera B y Copa Chile: python src/primera_b.py importar")
        otros["dia"] = otros["fecha"].dt.tz_convert("America/Santiago").dt.date
        divisiones(datos, otros, VALIDACION if sys.argv[1] == "divisiones" else [PRUEBA])
    else:
        print(__doc__)
