"""Dixon-Coles con Primera y Primera B juntas y un parámetro de diferencia de nivel.

Es el modelo del proyecto (src/modelo.py) con los mismos hiperparámetros y tres cambios:

  1. Entrena también con Primera B y con los cruces de Copa Chile (tabla otros_partidos). Cada equipo tiene un solo
     ataque y una sola defensa, en la escala de Primera, que conserva al subir o bajar.
  2. El ridge acerca a cada equipo al centro de su división, no al promedio de Primera. Con s = parte del peso de sus
     partidos que jugó estando en Primera B (de 0 a 1):
         ridge · Σ [(ataque + nivel·s)² + (defensa − nivel·s)²]
     `nivel` se estima junto con lo demás y no lleva penalización: si todos los equipos de Primera B son más débiles,
     baja su centro en vez de que el ridge los suba uno por uno. Dentro de la Primera B mover a todos por igual no
     cambia nada, así que el nivel sale de la Copa Chile y de los equipos que subieron o bajaron.
  3. En cancha neutral no hay localía.

No reemplazó al modelo del proyecto: en 2023–2025 empeoró en los partidos con ascendidos (mira docs/modelo.md).

Uso:
    python src/divisiones.py    # nivel estimado, fuerzas de los ascendidos y proyección 2027 con cada modelo
"""
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from db import leer
from modelo import (DEBILES_REF, ModeloDixonColes, ModeloGoles, ajustar_rho, cargar_partidos, es_ascendido, pesos_temporales,
                    temporadas_por_equipo, ultima_completa)
from simulacion import estadisticas


def cargar_otros() -> pd.DataFrame:
    """Primera B y Copa Chile, con la división de cada equipo. Solo para entrenar."""
    df = leer("SELECT * FROM otros_partidos ORDER BY fecha, id")
    df["fecha"] = pd.to_datetime(df["fecha"], utc=True, format="mixed")
    return df


class ModeloDivisiones(ModeloGoles):
    """Las opciones son variantes para comparar; sin ellas es la especificación principal.
    centro_comun: deja el ridge hacia un solo centro (nivel = 0), para ver qué pasa sin el punto 2.
    rho_primera: estima la corrección de Dixon-Coles solo con los partidos de Primera."""

    def __init__(self, centro_comun: bool = False, rho_primera: bool = False, **cfg):
        super().__init__(**cfg)
        self.centro_comun, self.rho_primera = centro_comun, rho_primera

    def entrenar(self, df: pd.DataFrame, otros: pd.DataFrame) -> "ModeloDivisiones":
        local = np.concatenate([df["local"].to_numpy(object), otros["local"].to_numpy(object)])
        visita = np.concatenate([df["visita"].to_numpy(object), otros["visita"].to_numpy(object)])
        yl, yv = (np.concatenate([df[c].to_numpy(float), otros[c].to_numpy(float)]) for c in ("gl", "gv"))
        w = pesos_temporales(pd.concat([df["fecha"], otros["fecha"]], ignore_index=True), self.vida_media_dias)
        cancha = np.concatenate([np.ones(len(df)), 1 - otros["neutral"].to_numpy(float)])   # 0 = neutral, sin localía

        self.equipos = sorted(set(local) | set(visita))
        n, idx = len(self.equipos), {e: i for i, e in enumerate(self.equipos)}
        il, iv = np.array([idx[e] for e in local]), np.array([idx[e] for e in visita])
        en_b = [np.concatenate([np.zeros(len(df)), otros[c].to_numpy() == 2]) for c in ("division_local", "division_visita")]
        peso = np.bincount(il, w, n) + np.bincount(iv, w, n)
        s = (np.bincount(il, w * en_b[0], n) + np.bincount(iv, w * en_b[1], n)) / peso
        self.en_b = dict(zip(self.equipos, s.tolist()))
        s_centro = np.zeros(n) if self.centro_comun else s

        # θ = [base, localía, nivel, ataque(n), defensa(n)]
        def objetivo(theta):
            base, loc, nivel = theta[:3]
            att, dfn = theta[3:3 + n], theta[3 + n:]
            log_l, log_v = base + loc * cancha + att[il] + dfn[iv], base + att[iv] + dfn[il]
            lam_l, lam_v = np.exp(log_l), np.exp(log_v)
            da, dd = att + nivel * s_centro, dfn - nivel * s_centro   # distancia al centro de su división
            valor = np.sum(w * (lam_l - yl * log_l + lam_v - yv * log_v)) + self.ridge * (da @ da + dd @ dd)
            el, ev = w * (lam_l - yl), w * (lam_v - yv)
            g = np.empty_like(theta)
            g[0], g[1] = el.sum() + ev.sum(), el @ cancha
            g[2] = 2 * self.ridge * (da - dd) @ s_centro
            g[3:3 + n] = np.bincount(il, el, n) + np.bincount(iv, ev, n) + 2 * self.ridge * da
            g[3 + n:] = np.bincount(iv, el, n) + np.bincount(il, ev, n) + 2 * self.ridge * dd
            return valor, g

        theta0 = np.zeros(3 + 2 * n)
        theta0[0] = np.log(max((yl.mean() + yv.mean()) / 2, 0.1))
        theta = minimize(objetivo, theta0, jac=True, method="L-BFGS-B", options={"maxiter": 2000, "ftol": 1e-12, "gtol": 1e-7}).x
        self.base, self.local, self.nivel = (float(x) for x in theta[:3])
        self.asc_att = self.asc_def = 0.0
        att, dfn = theta[3:3 + n], theta[3 + n:]
        self.att, self.dfn = dict(zip(self.equipos, att.tolist())), dict(zip(self.equipos, dfn.tolist()))

        # Equipo sin ningún partido en los datos: igual que en ModeloGoles, los más débiles de Primera.
        self.por_temporada = temporadas_por_equipo(df)
        i = np.array([idx[e] for e in self.por_temporada[ultima_completa(self.por_temporada)]])
        i = i[np.argsort(att[i] - dfn[i])[:DEBILES_REF]]
        self.att_nuevo, self.dfn_nuevo = float(att[i].mean()), float(dfn[i].mean())

        lam_l, lam_v = np.exp(self.base + self.local * cancha + att[il] + dfn[iv]), np.exp(self.base + att[iv] + dfn[il])
        k = len(df) if self.rho_primera else len(yl)   # los de Primera van primero
        self.rho = ajustar_rho(yl[:k], yv[:k], lam_l[:k], lam_v[:k], w[:k]) if self.dixon_coles else 0.0
        return self

    def nivel_en_goles(self) -> float:
        """Diferencia de goles esperada, en cancha neutral, entre el equipo medio de Primera y el de Primera B."""
        return float(np.exp(self.base) * (np.exp(self.nivel) - np.exp(-self.nivel)))


# ---------------------------------------------------------------- informe
def _iniciar(df, otros) -> None:
    global _DATOS
    _DATOS = df, otros


def _remuestra(semilla: int) -> tuple[float, float]:
    """Nivel y diferencia en goles con las fechas remuestreadas (los partidos de un día entran o salen juntos)."""
    rng, partes = np.random.default_rng(semilla), []
    dias = np.unique(np.concatenate([d["dia"].to_numpy() for d in _DATOS]))
    veces = pd.Series(rng.multinomial(len(dias), np.full(len(dias), 1 / len(dias))), index=dias)
    for d in _DATOS:
        partes.append(d.loc[d.index.repeat(veces.loc[d["dia"]].to_numpy())].reset_index(drop=True))
    m = ModeloDivisiones().entrenar(*partes)
    return m.nivel, m.nivel_en_goles()


def informe_nivel(df: pd.DataFrame, otros: pd.DataFrame, n: int = 2000) -> None:
    print("Diferencia de nivel, con todos los datos (equipo medio de Primera contra equipo medio de Primera B):")
    variantes = {"principal": {}, "variante: sin Copa Chile": None, "variante: ρ solo con Primera": dict(rho_primera=True)}
    for nombre, cfg in variantes.items():
        o = otros if cfg is not None else otros[otros["competencia"] != "Copa Chile"]
        m = ModeloDivisiones(**(cfg or {})).entrenar(df, o)
        print(f"  {nombre:<30} nivel {m.nivel:.3f}   {m.nivel_en_goles():+.2f} goles en cancha neutral   ρ {m.rho:+.3f}")
    with ProcessPoolExecutor(6, initializer=_iniciar, initargs=(df, otros)) as pool:
        r = np.percentile(np.array(list(pool.map(_remuestra, range(n), chunksize=25))), [2.5, 97.5], axis=0)
    print(f"  IC 95% de la principal ({n} remuestreos por fecha): nivel {r[0, 0]:.3f} a {r[1, 0]:.3f}, {r[0, 1]:+.2f} a {r[1, 1]:+.2f} goles")
    c = otros[otros["competencia"] == "Copa Chile"]
    print(f"  Copa Chile sin modelo: Primera ganó por {np.where(c['division_local'] == 1, c['gl'] - c['gv'], c['gv'] - c['gl']).mean():+.2f} "
          f"goles de promedio en {len(c)} cruces ({(c['division_local'] == 1).mean():.0%} con Primera de local)")


def informe_ascendidos(df: pd.DataFrame, otros: pd.DataFrame) -> pd.DataFrame:
    """Puntos esperados de cada ascendido antes de empezar el torneo contra los reales, ambos sin los partidos por
    secretaría. El lugar real es el de la tabla oficial: puntos, diferencia de gol y goles a favor."""
    pt, filas, oficiales = temporadas_por_equipo(df), [], cargar_partidos(con_secretaria=True)
    for t in (2023, 2024, 2025, 2026):
        torneo = df[df["temporada"] == t]
        previos, extra = df[df["temporada"] < t], otros[otros["dia"] < torneo["dia"].min()]
        modelos = {"actual": ModeloDixonColes().entrenar(previos), "dos div.": ModeloDivisiones().entrenar(previos, extra)}
        reales = {e: 0 for e in pt[t]}
        esperados = {m: dict(reales) for m in modelos}
        for p in torneo.itertuples():
            reales[p.local] += 3 * (p.gl > p.gv) + (p.gl == p.gv)
            reales[p.visita] += 3 * (p.gv > p.gl) + (p.gl == p.gv)
            for nombre, m in modelos.items():
                x = m.probabilidades(p.local, p.visita)
                esperados[nombre][p.local] += 3 * x[0] + x[1]
                esperados[nombre][p.visita] += 3 * x[2] + x[1]
        def lugar(puntos, e):   # son puntos esperados, con decimales: no hay empates
            return 1 + sum(v > puntos[e] for v in puntos.values())
        final = estadisticas(oficiales[oficiales["temporada"] == t]).sort_values(["pts", "dif", "gf"], ascending=False).index
        for e in sorted(e for e in pt[t] if es_ascendido(e, t, pt)):
            filas.append({"año": t, "ascendido": e, **{f"pts {m}": round(esperados[m][e], 1) for m in modelos}, "pts real": reales[e],
                          **{f"lugar {m}": lugar(esperados[m], e) for m in modelos}, "lugar real": final.get_loc(e) + 1})
    r = pd.DataFrame(filas)
    print("\nAscendidos, antes de la primera fecha (puntos esperados en sus partidos y lugar según esos puntos):")
    print(r.to_string(index=False))
    for m in ("actual", "dos div."):
        print(f"  Error absoluto medio en puntos, {m}: {(r[f'pts {m}'] - r['pts real']).abs().mean():.1f}")
    return r


def informe_2027(df: pd.DataFrame, otros: pd.DataFrame, suben: list[str]) -> None:
    """Proyección 2027 con el modelo actual y con este. Las fuerzas se acercan un 30 % (REGRESION) al centro: el de
    Primera para los que siguen y el de su división para los que suben."""
    from modelo import REGRESION
    from prediccion_2027 import proyectar_2027, simular_2027
    antes, bajan, _ = proyectar_2027(suben)
    siguen = [e for e in antes.index if e not in suben]
    actual, m = ModeloDixonColes().entrenar(df), ModeloDivisiones().entrenar(df, otros)
    print("\nFuerzas hoy en la escala de Primera (ataque − defensa; más alto es mejor):")
    ref = sorted(siguen, key=lambda e: m.att[e] - m.dfn[e])
    for e in suben + ref[:4]:
        print(f"  {e:<20} dos divisiones: ataque {m.att[e]:+.3f} defensa {m.dfn[e]:+.3f} total {m.att[e] - m.dfn[e]:+.3f}"
              f"   actual: total {actual.att[e] - actual.dfn[e]:+.3f}{' (solo sus años en Primera)' if e in suben else ''}")
    print(f"  Hoy la proyección les da a los que suben el promedio de los {DEBILES_REF} más débiles que siguen: "
          f"{np.mean(sorted(actual.att[e] - actual.dfn[e] for e in siguen)[:DEBILES_REF]):+.3f}")
    tablas = {"actual": antes}
    for nombre, al_centro in (("dos div.", True), ("dos div., centro de Primera", False)):
        f = {}
        for e in siguen + suben:
            c = m.nivel * m.en_b[e] if al_centro and e in suben else 0.0
            f[e] = (-c + REGRESION * (m.att[e] + c), c + REGRESION * (m.dfn[e] - c))
        f = pd.DataFrame(f, index=["ataque", "defensa"]).T
        tablas[nombre] = simular_2027(siguen + suben, f, m.base, m.local, m.rho)
    t = pd.concat({n: x[["pts_esperados", "campeon", "top3", "desciende"]] for n, x in tablas.items()}, axis=1)
    for n in tablas:
        t[[(n, c) for c in ("campeon", "top3", "desciende")]] *= 100
    print(f"\nProyección 2027 (bajan {', '.join(bajan)}; suben {', '.join(suben)}):")
    print(t.sort_values(("actual", "pts_esperados"), ascending=False).to_string(float_format=lambda x: f"{x:.1f}"))


if __name__ == "__main__":
    primera, otros = cargar_partidos(), cargar_otros()
    if otros.empty:
        sys.exit("Faltan Primera B y Copa Chile: python src/primera_b.py importar")
    for d in (primera, otros):
        d["dia"] = d["fecha"].dt.tz_convert("America/Santiago").dt.date
    informe_nivel(primera, otros)
    informe_ascendidos(primera, otros)
    informe_2027(primera, otros, ["Cobreloa", "San Luis"])
