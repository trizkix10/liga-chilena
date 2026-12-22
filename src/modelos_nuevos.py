"""Candidatos que se compararon con el modelo principal (src/modelo.py). No se usan en la página.

ModeloElo: ratings Elo con localía y margen de goles.
ModeloPi: pi-ratings de Constantinou y Fenton (2013), un rating de local y otro de visita por equipo.
Los dos pasan a probabilidades 1X2 con una regresión logística ordinal.
Los importan src/comparar.py y src/experimentos.py.
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize

from modelo import DEBILES_REF, temporadas_por_equipo


class ModeloElo:
    """Rating Elo con localía H y multiplicador por diferencia de goles.

    Antes de cada temporada: R ← promedio + arrastre · (R − promedio).
    Un ascendido entra con el rating promedio de los que bajaron.
    Probabilidades: logística ordinal sobre x = (R_local + H − R_visita) / 400.
    """

    def __init__(self, k: float = 20, h: float = 60, arrastre: float = 0.8):
        self.k, self.h, self.arrastre = k, h, arrastre

    @staticmethod
    def _multiplicador(dif: int) -> float:
        dif = abs(dif)
        return 1.0 if dif <= 1 else (1.5 if dif == 2 else (11 + dif) / 8)

    def _inicio_temporada(self, temporada: int, equipos: set[str]) -> None:
        if self.temporada_actual is None:
            for e in equipos:
                self.r.setdefault(e, 1500.0)
        else:
            previos = self.por_temporada.get(self.temporada_actual, set())
            bajaron = [e for e in previos if e not in equipos]
            ref = (np.mean([self.r[e] for e in bajaron]) if bajaron
                   else np.mean(sorted(self.r[e] for e in previos)[:DEBILES_REF]))
            for e in equipos:
                if e not in previos:
                    self.r[e] = ref
            prom = np.mean([self.r[e] for e in equipos])
            for e in equipos:
                self.r[e] = prom + self.arrastre * (self.r[e] - prom)
        self.temporada_actual = temporada

    def _x(self, local: str, visita: str) -> float:
        return (self.r[local] + self.h - self.r[visita]) / 400

    def entrenar(self, df: pd.DataFrame, temporada_siguiente: int | None = None,
                 equipos_siguiente: set[str] | None = None) -> "ModeloElo":
        """Recorre los partidos en orden. Si se da la temporada siguiente y sus
        equipos (conocidos al inicio, por el fixture), aplica el arrastre."""
        self.por_temporada = temporadas_por_equipo(df)
        self.r: dict[str, float] = {}
        self.temporada_actual = None
        xs, ys, temps = [], [], []
        for p in df.itertuples():
            if p.temporada != self.temporada_actual:
                self._inicio_temporada(int(p.temporada), self.por_temporada[int(p.temporada)])
            x = self._x(p.local, p.visita)
            xs.append(x)
            ys.append(0 if p.gl > p.gv else (1 if p.gl == p.gv else 2))
            temps.append(p.temporada)
            esperado = 1 / (1 + 10 ** (-x))
            real = 1.0 if p.gl > p.gv else (0.5 if p.gl == p.gv else 0.0)
            delta = self.k * self._multiplicador(p.gl - p.gv) * (real - esperado)
            self.r[p.local] += delta
            self.r[p.visita] -= delta

        # Logística ordinal (sin la primera temporada, que es de calentamiento)
        xs, ys, temps = np.array(xs), np.array(ys), np.array(temps)
        usar = temps > temps.min() if len(set(temps)) > 1 else np.ones(len(xs), bool)
        self.beta, self.c1, self.c2 = ajustar_ordinal(xs[usar], ys[usar])

        if temporada_siguiente is not None and temporada_siguiente != self.temporada_actual:
            self._inicio_temporada(temporada_siguiente, equipos_siguiente or set(self.r))
        return self

    def actualizar(self, df: pd.DataFrame) -> None:
        """Agrega partidos nuevos (de la misma temporada) sin reajustar la logística."""
        for p in df.itertuples():
            x = self._x(p.local, p.visita)
            esperado = 1 / (1 + 10 ** (-x))
            real = 1.0 if p.gl > p.gv else (0.5 if p.gl == p.gv else 0.0)
            delta = self.k * self._multiplicador(p.gl - p.gv) * (real - esperado)
            self.r[p.local] += delta
            self.r[p.visita] -= delta

    def probabilidades(self, local: str, visita: str, temporada: int | None = None) -> np.ndarray:
        x = self._x(local, visita)
        return probs_ordinal(x, self.beta, self.c1, self.c2)


class ModeloPi:
    """Pi-ratings: cada equipo tiene un rating de local y otro de visita, en escala de diferencia de goles.

    Diferencia esperada = g(R_local en casa) − g(R_visita fuera), con g(R) = signo(R) · (10^(|R|/3) − 1).
    El error e actualiza los ratings con ψ(e) = 3 · log10(1 + |e|), así una goleada pesa menos que
    proporcionalmente. lam: cuánto se aprende de cada partido; gamma: cuánto pasa al otro rating del equipo.
    Agregados al método original, iguales a los de ModeloElo: arrastre entre temporadas (1 = sin arrastre)
    y un ascendido entra con el promedio de los que bajaron.
    """
    B, C = 10.0, 3.0

    def __init__(self, lam: float = 0.035, gamma: float = 0.7, arrastre: float = 1.0):
        self.lam, self.gamma, self.arrastre = lam, gamma, arrastre

    def _g(self, r: float) -> float:
        return float(np.sign(r) * (self.B ** (abs(r) / self.C) - 1))

    def _inicio_temporada(self, temporada: int, equipos: set[str]) -> None:
        previos = self.por_temporada.get(self.temporada_actual, set())
        bajaron = sorted(previos - equipos)
        for r in (self.casa, self.fuera):
            ref = np.mean([r[e] for e in bajaron]) if bajaron else 0.0
            for e in equipos - previos:
                r[e] = ref
            prom = np.mean([r[e] for e in sorted(equipos)])
            for e in equipos:
                r[e] = prom + self.arrastre * (r[e] - prom)
        self.temporada_actual = temporada

    def _x(self, local: str, visita: str) -> float:
        return self._g(self.casa[local]) - self._g(self.fuera[visita])

    def _jugar(self, p) -> None:
        error = (p.gl - p.gv) - self._x(p.local, p.visita)
        cambio = self.lam * float(np.sign(error)) * self.C * np.log10(1 + abs(error))
        self.casa[p.local] += cambio
        self.fuera[p.local] += self.gamma * cambio
        self.fuera[p.visita] -= cambio
        self.casa[p.visita] -= self.gamma * cambio

    def entrenar(self, df: pd.DataFrame, temporada_siguiente: int | None = None,
                 equipos_siguiente: set[str] | None = None) -> "ModeloPi":
        """Recorre los partidos en orden. La regresión usa la diferencia esperada ANTES de cada partido."""
        self.por_temporada = temporadas_por_equipo(df)
        self.casa: dict[str, float] = {}
        self.fuera: dict[str, float] = {}
        self.temporada_actual = None
        xs, ys, temps = [], [], []
        for p in df.itertuples():
            if p.temporada != self.temporada_actual:
                self._inicio_temporada(int(p.temporada), self.por_temporada[int(p.temporada)])
            xs.append(self._x(p.local, p.visita))
            ys.append(0 if p.gl > p.gv else (1 if p.gl == p.gv else 2))
            temps.append(p.temporada)
            self._jugar(p)
        # Sin la primera temporada (calentamiento), si hay más de una.
        xs, ys, temps = np.array(xs), np.array(ys), np.array(temps)
        usar = temps > temps.min() if len(set(temps)) > 1 else np.ones(len(xs), bool)
        self.beta, self.c1, self.c2 = ajustar_ordinal(xs[usar], ys[usar])
        if temporada_siguiente is not None and temporada_siguiente != self.temporada_actual:
            self._inicio_temporada(temporada_siguiente, equipos_siguiente or set(self.casa))
        return self

    def actualizar(self, df: pd.DataFrame) -> None:
        """Agrega partidos nuevos (de la misma temporada) sin reajustar la regresión."""
        for p in df.itertuples():
            self._jugar(p)

    def probabilidades(self, local: str, visita: str, temporada: int | None = None) -> np.ndarray:
        return probs_ordinal(self._x(local, visita), self.beta, self.c1, self.c2)


def probs_ordinal(x, beta, c1, c2) -> np.ndarray:
    """Visita si z < c1, empate si c1 ≤ z < c2, local si z ≥ c2, con z = βx + ruido logístico."""
    s = lambda t: 1 / (1 + np.exp(-t))
    p_visita = s(c1 - beta * x)
    p_no_local = s(c2 - beta * x)
    return np.array([1 - p_no_local, p_no_local - p_visita, p_visita])


def ajustar_ordinal(xs: np.ndarray, ys: np.ndarray) -> tuple[float, float, float]:
    def nll(t):
        beta, c1, gap = t
        p = probs_ordinal(xs, beta, c1, c1 + np.exp(gap))
        return -np.sum(np.log(np.clip(p.T[np.arange(len(ys)), ys], 1e-12, 1)))
    r = minimize(nll, [1.0, -0.8, np.log(1.0)], method="Nelder-Mead", options={"maxiter": 4000, "xatol": 1e-6, "fatol": 1e-8})
    beta, c1, gap = r.x
    return float(beta), float(c1), float(c1 + np.exp(gap))
