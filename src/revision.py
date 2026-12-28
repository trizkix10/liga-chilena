"""Revisión del modelo v2: lo que anunció docs/plan-revision-modelo.md. Solo mide: no cambia el modelo ni escribe en la base.

Uso:
    python src/revision.py independiente   # a) el mismo Dixon-Coles programado aparte
    python src/revision.py simular         # b) 200 torneos con fuerzas conocidas
    python src/revision.py fugas           # c) resultados futuros absurdos y resultados mezclados
    python src/revision.py medir           # P1 a P5, d) supuestos, e) calibración (y docs/calibracion.svg), f) comparación, h) partidos que faltan
    python src/revision.py sensibilidad    # g) vida media, ridge, REGRESION y RUEDA, de a uno

Los resultados están en docs/revision.md. Todos usan torneos ya mirados: no demuestran una mejora ni sirven para elegir valores.
"""
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")   # el paralelismo es por proceso

import itertools
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize, minimize_scalar
from scipy.stats import chi2, norm

import modelo
from comparar import Actual, Elo, Frecuencias, Vigente, equipos_de, ic_bootstrap, metricas, movil, por_partido, resultado
from modelo import cargar_partidos, matriz_marcadores, modelo_torneo, resultado_1x2, sortear_marcadores
from simulacion import jugar

TEMPORADAS = [2023, 2024, 2025, 2026]
PROCESOS = max(1, min(8, (os.cpu_count() or 2) - 2))
SORTEOS = 10_000
GRAFICO = Path(__file__).resolve().parent.parent / "docs" / "calibracion.svg"


def datos(con_secretaria: bool = False) -> pd.DataFrame:
    df = cargar_partidos(con_secretaria)
    df["dia"] = df["fecha"].dt.tz_convert("America/Santiago").dt.date
    return df


def _iniciar(df):
    global _DF, _OFICIALES
    _DF, _OFICIALES = df, datos(con_secretaria=True)


def en_paralelo(funcion, tareas, df=None) -> list:
    with ProcessPoolExecutor(PROCESOS, initializer=_iniciar, initargs=(df,)) as pool:
        return list(pool.map(funcion, tareas))


# ---------------------------------------------------------------- a) Dixon-Coles aparte
class Aparte:
    """El modelo que describe docs/modelo.md, escrito sin usar src/modelo.py: matriz de diseño y Newton-Raphson en vez de
    L-BFGS, y la probabilidad de cada marcador sumada celda por celda."""

    def __init__(self, df, temporada, equipos, vida=365, ridge=3, debiles=4, regresion=0.7, rueda=15):
        todos = sorted({*df["local"], *df["visita"]})
        i, n, N = {e: k for k, e in enumerate(todos)}, len(todos), len(df)
        L, V = np.array([i[e] for e in df["local"]]), np.array([i[e] for e in df["visita"]])
        X = np.zeros((2 * N, 2 + 2 * n))   # base, localía, ataques, defensas
        f = np.arange(N)
        X[:, 0], X[:N, 1] = 1, 1
        X[f, 2 + L], X[f, 2 + n + V], X[N + f, 2 + V], X[N + f, 2 + n + L] = 1, 1, 1, 1
        y = np.concatenate([df["gl"], df["gv"]]).astype(float)
        dias = (df["fecha"].max() - df["fecha"]).dt.total_seconds().to_numpy() / 86400
        w1 = 2.0 ** (-dias / vida)
        w, P = np.tile(w1, 2), np.diag([0.0, 0.0] + [2.0 * ridge] * (2 * n))

        def newton(centro):
            b = np.zeros(X.shape[1])
            b[0] = np.log(y.mean())
            for _ in range(60):
                mu = np.exp(X @ b)
                paso = np.linalg.solve(X.T @ (X * (w * mu)[:, None]) + P, X.T @ (w * (y - mu)) - P @ (b - centro))
                b = b + paso
                if np.abs(paso).max() < 1e-12:
                    break
            return b

        b = newton(np.zeros(2 + 2 * n))
        antes = {*df.loc[df["temporada"] == temporada - 1, "local"], *df.loc[df["temporada"] == temporada - 1, "visita"]}
        peores = lambda b, grupo: sorted(grupo, key=lambda e: b[2 + i[e]] - b[2 + n + i[e]])[:debiles]
        malos = peores(b, antes)
        ref = np.mean([[b[2 + i[e]], b[2 + n + i[e]]] for e in malos], axis=0)
        nuevos = [e for e in equipos if e in i and e not in antes]
        if nuevos:
            c = np.zeros(2 + 2 * n)
            for e in nuevos:
                c[2 + i[e]], c[2 + n + i[e]] = ref
            b = newton(c)
        mu = np.exp(X @ b)
        ml, mv, gl, gv = mu[:N], mu[N:], y[:N], y[N:]

        def corrige(r):
            t = np.ones(N)
            for a, c, v in ((0, 0, 1 - ml * mv * r), (0, 1, 1 + ml * r), (1, 0, 1 + mv * r), (1, 1, np.full(N, 1 - r))):
                t = np.where((gl == a) & (gv == c), v, t)
            return -(w1 * np.log(t)).sum()
        self.rho = minimize_scalar(corrige, bounds=(-0.25, 0.25), method="bounded", options={"xatol": 1e-9}).x
        # Al torneo: centradas, por 0.7 al empezar y completas a los 15 partidos
        A, D = b[2:2 + n], b[2 + n:]
        self.base, self.localia = b[0] + A.mean() + D.mean(), b[1]
        propia = {e: np.array([A[i[e]] - A.mean(), D[i[e]] - D.mean()]) if e in i else ref - [A.mean(), D.mean()] for e in equipos}
        t = df[df["temporada"] == temporada]
        s = {e: min(((t["local"] == e) | (t["visita"] == e)).sum() / rueda, 1) for e in equipos}
        self.f = {e: (regresion + (1 - regresion) * s[e]) * propia[e] for e in equipos}
        siguen = sorted((e for e in equipos if e in antes), key=lambda e: self.f[e][0] - self.f[e][1])
        piso = np.mean([self.f[e] for e in siguen[:debiles]], axis=0)
        for e in equipos:
            if e not in antes:
                self.f[e] = (1 - s[e]) * piso + s[e] * self.f[e]

    def probabilidades(self, local, visita):
        a, c = np.exp(self.base + self.localia + self.f[local][0] + self.f[visita][1]), np.exp(self.base + self.f[visita][0] + self.f[local][1])
        p, pa, pc = [0.0, 0.0, 0.0], np.exp(-a), None
        for x in range(11):
            pc = np.exp(-c)
            for z in range(11):
                t = {(0, 0): 1 - a * c * self.rho, (0, 1): 1 + a * self.rho, (1, 0): 1 + c * self.rho, (1, 1): 1 - self.rho}.get((x, z), 1)
                p[0 if x > z else 1 if x == z else 2] += pa * pc * t
                pc *= c / (z + 1)
            pa *= a / (x + 1)
        return np.array(p) / sum(p)


def _comparar_aparte(tarea):
    temporada, dia = tarea
    antes, equipos = _DF[_DF["dia"] < dia], sorted(equipos_de(_DF, temporada))
    m, o = modelo_torneo(antes, antes, temporada, equipos), Aparte(antes, temporada, equipos)
    cruces = list(itertools.permutations(equipos, 2))
    dp = max(np.abs(m.probabilidades(a, b) - o.probabilidades(a, b)).max() for a, b in cruces)
    return dp, max(np.abs(np.array([m.att[e], m.dfn[e]]) - o.f[e]).max() for e in equipos), abs(m.rho - o.rho), len(cruces)


def independiente() -> None:
    df = datos()
    tareas = [(t, d) for t in TEMPORADAS for d in sorted(df.loc[df["temporada"] == t, "dia"].unique())[::6]]
    r = np.array(en_paralelo(_comparar_aparte, tareas, df))
    print(f"{len(tareas)} días, {int(r[:, 3].sum())} cruces. Diferencia máxima: probabilidad {r[:, 0].max():.6f}, fuerza {r[:, 1].max():.6f}, ρ {r[:, 2].max():.6f}")
    print("PASA" if r[:, 0].max() <= 0.001 else "NO PASA", "(límite: 0,001 en probabilidad)")


# ---------------------------------------------------------------- b) fuerzas conocidas
def _torneo_simulado(tarea):
    semilla, cambian, sd, base, localia, rho = tarea
    rng, E, S = np.random.default_rng(semilla), [f"E{k:02d}" for k in range(16)], 2000
    cruces = np.array(list(itertools.permutations(range(16), 2)))
    f, filas, verdad = rng.multivariate_normal([0, 0], sd, 16), [], None
    for k, t in enumerate((2001, 2002, 2003, 2004)):
        if k and cambian:   # entre torneos cada fuerza conserva 0,7 y el resto es nuevo: la dispersión no cambia
            f = 0.7 * f + np.sqrt(1 - 0.7 ** 2) * rng.multivariate_normal([0, 0], sd, 16)
        f = f - f.mean(0)
        orden = cruces[rng.permutation(240)]
        lam = np.column_stack([np.exp(base + localia + f[orden[:, 0], 0] + f[orden[:, 1], 1]), np.exp(base + f[orden[:, 1], 0] + f[orden[:, 0], 1])])
        gl, gv = (x[0] for x in sortear_marcadores(lam, rho, 1, rng))
        fechas = pd.Timestamp(f"{t}-02-01", tz="UTC") + pd.to_timedelta(np.arange(240) // 8 * 10, unit="D")
        filas.append(pd.DataFrame({"temporada": t, "fecha": fechas, "local": [E[a] for a in orden[:, 0]], "visita": [E[b] for b in orden[:, 1]],
                                   "gl": gl, "gv": gv}))
        if t == 2004:
            verdad = f, lam, orden, gl, gv
    f, lam, orden, gl, gv = verdad
    previos, todo = pd.concat(filas[:3], ignore_index=True), pd.concat(filas, ignore_index=True)
    # Antes de empezar: rangos de puntos, campeón y descenso con las fuerzas de v2
    m = modelo_torneo(previos, previos, 2004, E)
    hat = np.array([m.goles_esperados(E[a], E[b]) for a, b in orden])
    sl, sv = sortear_marcadores(hat, m.rho, S, rng)
    pts, dif, gf = (np.zeros((S, 16)) for _ in range(3))
    jugar(pts, dif, gf, orden[:, 0], orden[:, 1], sl, sv)
    rp, rd, rg = (np.zeros((1, 16)) for _ in range(3))
    jugar(rp, rd, rg, orden[:, 0], orden[:, 1], gl[None, :], gv[None, :])
    lugar = lambda p, d, g: (-(p * 1e6 + d * 1e3 + g + rng.random(p.shape) * 1e-3)).argsort(1).argsort(1) + 1
    ps, pr = lugar(pts, dif, gf), lugar(rp, rd, rg)[0]
    # El rango del 80 % más angosto que acumula al menos 10 % por lado; con puntos enteros cubre algo más de 80 %
    lo, hi = np.percentile(pts, 10, axis=0, method="inverted_cdf"), np.percentile(pts, 90, axis=0, method="inverted_cdf")
    dentro = ((rp[0] >= lo) & (rp[0] <= hi)).mean()
    promete = ((pts >= lo) & (pts <= hi)).mean()
    # Al terminar: fuerzas recuperadas
    z = modelo_torneo(todo, todo, 2004, E)
    est = np.array([[z.att[e], z.dfn[e]] for e in E])
    return dict(dentro=dentro, promete=promete, error=np.abs(pts.mean(0) - rp[0]).mean(), campeon=(ps == 1).mean(0), es_campeon=pr == 1, baja=(ps > 14).mean(0), bajo=pr > 14, est=est, real=f,
                localia=z.local, rho=z.rho, base=z.fuerzas()[0], p_ant=np.array([resultado_1x2(matriz_marcadores(*h, m.rho)) for h in hat]),
                p_real=np.array([resultado_1x2(matriz_marcadores(*h, rho)) for h in lam]))


def simular(n: int = 200) -> None:
    df = datos()
    m = modelo_torneo(df, df, 2026, equipos_de(df, 2026))
    base, localia, f = m.fuerzas()
    g = f.loc[sorted(equipos_de(df, 2026))]
    sd = g.cov().to_numpy() * 1.25   # el ridge las achica: se agrandan un poco para que las simuladas se parezcan a las verdaderas
    print(f"Fuerzas simuladas: desviación del ataque {sd[0, 0] ** .5:.3f} y de la defensa {sd[1, 1] ** .5:.3f}; localía {localia:.3f}; ρ {m.rho:.3f}")
    for cambian in (False, True):
        r = en_paralelo(_torneo_simulado, [(s, cambian, sd, base, localia, m.rho) for s in range(n)])
        junta = lambda k: np.concatenate([x[k].ravel() for x in r])
        est, real = np.concatenate([x["est"] for x in r]), np.concatenate([x["real"] for x in r])
        print(f"\n== {n} torneos, fuerzas que {'cambian entre torneos' if cambian else 'no cambian'}")
        for k, nombre in enumerate(("ataque", "defensa")):
            b = np.polyfit(real[:, k], est[:, k], 1)[0]
            print(f"  {nombre}: error típico {np.sqrt(((est - real)[:, k] ** 2).mean()):.3f}, sesgo {(est - real)[:, k].mean():+.4f}, correlación {np.corrcoef(est[:, k], real[:, k])[0, 1]:.3f}, "
                  f"pendiente {b:.2f} (bajo 1: las acerca al promedio)")
        for k, v in (("localia", localia), ("rho", m.rho), ("base", base)):
            x = np.array([y[k] for y in r])
            print(f"  {k}: verdadero {v:.3f}, media estimada {x.mean():.3f} ± {1.96 * x.std() / n ** .5:.3f}, error típico {np.sqrt(((x - v) ** 2).mean()):.3f}")
        d = np.array([x["dentro"] for x in r])
        print(f"  rango del 80 % de los puntos: contiene {d.mean():.1%} (±{1.96 * d.std() / n ** .5:.1%}); el modelo le daba {np.mean([x['promete'] for x in r]):.1%} -> "
              f"{'PASA' if .75 <= d.mean() <= .85 else 'NO PASA'} (75 a 85 %); error medio {np.mean([x['error'] for x in r]):.1f} puntos por equipo")
        for a, b, nombre in (("campeon", "es_campeon", "campeón"), ("baja", "bajo", "descenso")):
            p, y = junta(a), junta(b).astype(float)
            t = pd.DataFrame({"p": p, "y": y, "t": pd.cut(p, [-1, .02, .05, .1, .2, .4, .6, 1.01], labels=["0-2", "2-5", "5-10", "10-20", "20-40", "40-60", "60-100"])}).groupby("t", observed=True)
            print(f"  {nombre}: " + "; ".join(f"{k} %: dijo {x.p.mean():.1%}, pasó {x.y.mean():.1%} (n={len(x)})" for k, x in t))
        print(f"  error medio de la probabilidad de cada partido antes de empezar: {np.abs(np.concatenate([x['p_ant'] - x['p_real'] for x in r])).mean():.3f}")


# ---------------------------------------------------------------- c) fugas
def _movil(tarea):
    df, temporada = tarea
    return movil(df, Vigente, temporada)


def _mezcla(semilla):
    df, rng = _DF.copy(), np.random.default_rng(semilla)
    df[["gl", "gv"]] = df[["gl", "gv"]].to_numpy()[rng.permutation(len(df))]
    d = pd.concat([df[df["temporada"] == t] for t in TEMPORADAS])
    y = resultado(d["gl"], d["gv"])
    a, b = (por_partido(np.vstack([movil(df, f, t) for t in TEMPORADAS]), y) for f in (Vigente, Frecuencias))
    return float((a - b).mean())


def fugas() -> None:
    df, dfs = datos(), []
    cortes = [(2024, "2024-06-01"), (2025, "2025-08-15"), (2026, "2026-09-01")]
    for t, c in cortes:
        malo = df.copy()
        malo.loc[malo["dia"] >= pd.Timestamp(c).date(), ["gl", "gv"]] = [15, 0]
        dfs += [(df, t), (malo, t)]
    r = en_paralelo(_movil, dfs)
    for k, (t, c) in enumerate(cortes):
        dia = df.loc[df["temporada"] == t, "dia"].to_numpy()
        antes = dia <= pd.Timestamp(c).date()   # lo del propio día se predice sin sus resultados
        a, b = r[2 * k], r[2 * k + 1]
        print(f"Corte {c}: {antes.sum()} predicciones hasta ese día, {'idénticas' if (a[antes] == b[antes]).all() else 'CAMBIARON'}; "
              f"después cambian {(~np.isclose(a[~antes], b[~antes])).any(1).mean():.0%} (la trampa sí llega)")
    d = np.array(en_paralelo(_mezcla, range(20), df))
    print(f"20 mezclas de resultados: modelo menos base {d.mean():+.4f} en promedio (de {d.min():+.4f} a {d.max():+.4f}) -> {'PASA' if d.mean() >= 0 else 'NO PASA'} (la ventaja desaparece)")


# ---------------------------------------------------------------- predicciones guardadas de una vez
class Completo(Vigente):
    """El vigente, que además entrega goles esperados y ρ: columnas p_local, p_empate, p_visita, λ_local, λ_visita, ρ."""
    def probabilidades(self, local, visita, temporada=None):
        return np.array([*self.m.goles_esperados(local, visita), self.m.rho])


MODELOS = {"v2": Completo, "Frecuencias": Frecuencias, "Elo": Elo, "Poisson simple": Actual}


def _predice(tarea):
    nombre, t, cfg = tarea
    if cfg:   # sensibilidad: se cambia el valor solo en este proceso
        antes = {k: getattr(modelo, k) for k in ("VIDA_MEDIA_DIAS", "RIDGE", "REGRESION", "RUEDA")}
        for k, v in {**antes, **cfg}.items():
            setattr(modelo, k, v)
        modelo.fuerzas_torneo.__defaults__ = (None, modelo.REGRESION)
        try:
            return movil(_DF, MODELOS[nombre], t, _OFICIALES)
        finally:
            for k, v in antes.items():
                setattr(modelo, k, v)
            modelo.fuerzas_torneo.__defaults__ = (None, modelo.REGRESION)
    # El vigente cuenta los partidos jugados con los oficiales, que incluyen los ganados por secretaría (igual que src/prueba.py)
    return movil(_DF, MODELOS[nombre], t, _OFICIALES if nombre == "v2" else None)


def de_lambdas(q: np.ndarray, con_rho: bool = True) -> np.ndarray:
    return np.array([resultado_1x2(matriz_marcadores(a, b, r if con_rho else 0.0)) for a, b, r in q])


def bootstrap(a, b, dias, semilla=0):
    """Diferencia media, intervalo del 95 % y valor p a dos lados, sorteando días completos."""
    g = pd.DataFrame({"d": a - b, "dia": list(dias)}).groupby("dia")["d"].agg(["sum", "size"]).to_numpy()
    i = np.random.default_rng(semilla).integers(0, len(g), (SORTEOS, len(g)))
    m = g[i, 0].sum(1) / g[i, 1].sum(1)
    lo, hi = np.percentile(m, [2.5, 97.5])
    return (a - b).mean(), lo, hi, min(1.0, 2 * (min((m <= 0).sum(), (m >= 0).sum()) + 1) / (SORTEOS + 1)), m.std()


def holm(p: dict) -> dict:
    orden, salida, previo = sorted(p, key=p.get), {}, 0.0
    for k, n in enumerate(orden):
        previo = salida[n] = max(previo, min(1.0, p[n] * (len(p) - k)))
    return salida


def wilson(k, n, z=1.96):
    p, d = k / n, 1 + z * z / n
    c, r = (p + z * z / (2 * n)) / d, z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - r, c + r


def recalibrar(p: np.ndarray, y: np.ndarray, w=None) -> np.ndarray:
    """Pendiente y dos interceptos de log p' ∝ a_k + b · log p_k. Calibrado: b = 1 y a = 0."""
    x, w = np.log(p), np.ones(len(y)) if w is None else w

    def menos(t):
        u = t[0] * x + np.array([0, t[1], t[2]])
        u = u - np.logaddexp.reduce(u, axis=1)[:, None]
        q, o = np.exp(u), np.eye(3)[y]
        g = (w[:, None] * (q - o))
        return -(w * u[np.arange(len(y)), y]).sum(), np.array([(g * x).sum(), g[:, 1].sum(), g[:, 2].sum()])
    return minimize(menos, np.array([1.0, 0, 0]), jac=True, method="BFGS").x


def dibujar(tabla: list[tuple], total: int) -> str:
    """docs/calibracion.svg: por cada tramo, lo que dijo el modelo contra lo que pasó. Sin los tramos de menos de 30 casos."""
    izq, abajo, lado, tope = 92, 452, 360, 0.8
    x, y = (lambda v: izq + v / tope * lado), (lambda v: abajo - v / tope * lado)
    por = lambda v: f"{v * 100:.0f} %"
    grandes = [f for f in tabla if f[2] >= 30]
    s = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 524" font-family="Helvetica, Arial, sans-serif" fill="#16110d" role="img" aria-labelledby="t">',
         '<title id="t">Lo que dijo el modelo y lo que pasó: ' + "; ".join(f"dijo {por(f[3])}, pasó {por(f[4])}, en {f[2]} casos" for f in grandes) + "</title>",
         '<rect width="760" height="524" fill="#fbf6ee"/>',
         '<text x="24" y="34" font-size="18" font-weight="700">Cuando el modelo dice 25 %, ¿pasa 1 de cada 4 veces?</text>',
         f'<text x="24" y="56" font-size="14">Local, empate y visita de {total} partidos, 2023–2026, con intervalo del 95 %</text>']
    for v in (0, 0.2, 0.4, 0.6, 0.8):
        s.append(f'<path d="M{izq} {y(v):.1f}H{izq + lado}" stroke="{"#16110d" if not v else "#d9cfc2"}"/>'
                 f'<text x="{izq - 10}" y="{y(v) + 5:.1f}" font-size="14" text-anchor="end">{por(v)}</text><text x="{x(v):.1f}" y="{abajo + 22}" font-size="14" text-anchor="middle">{por(v)}</text>')
    s += [f'<path d="M{x(0)} {y(0)}L{x(tope)} {y(tope)}" stroke="#5e5248" stroke-width="1.5" stroke-dasharray="6 4"/>',
          f'<text x="{izq + lado + 10}" y="{y(tope) + 5:.0f}" font-size="14" fill="#5e5248">Calibración perfecta</text>',
          f'<text x="{izq + lado / 2:.0f}" y="{abajo + 48}" font-size="14" text-anchor="middle">Lo que dijo el modelo</text>',
          f'<text x="24" y="{y(tope / 2):.0f}" font-size="14" text-anchor="middle" transform="rotate(-90 24 {y(tope / 2):.0f})">Lo que pasó</text>',
          '<text x="500" y="152" font-size="14" font-weight="700">Dijo</text><text x="572" y="152" font-size="14" font-weight="700">Pasó</text><text x="644" y="152" font-size="14" font-weight="700">Casos</text>']
    for i, (_, _, n, dijo, paso, lo, hi) in enumerate(grandes):
        s.append(f'<path d="M{x(dijo):.1f} {y(lo):.1f}V{y(hi):.1f}" stroke="#8a0f12" stroke-width="3" stroke-linecap="round"/>'
                 f'<circle cx="{x(dijo):.1f}" cy="{y(paso):.1f}" r="7" fill="#8a0f12" stroke="#fbf6ee" stroke-width="2"/>'
                 f'<text x="500" y="{178 + 26 * i}" font-size="14">{por(dijo)}</text><text x="572" y="{178 + 26 * i}" font-size="14">{por(paso)}</text><text x="644" y="{178 + 26 * i}" font-size="14">{n:,}</text>'.replace(f"{n:,}", f"{n:,}".replace(",", ".")))
    return "\n".join(s) + "\n</svg>\n"


def rps(p, y):
    o = np.eye(3)[y]
    return 0.5 * ((p.cumsum(1) - o.cumsum(1))[:, :2] ** 2).sum(1)


def medir() -> None:
    df = datos()
    r = en_paralelo(_predice, [(n, t, None) for n in MODELOS for t in TEMPORADAS], df)
    crudo = {n: np.vstack(r[4 * k:4 * k + 4]) for k, n in enumerate(MODELOS)}
    q = crudo.pop("v2")
    P = {"v2": de_lambdas(q), **crudo, "v2 sin Dixon-Coles": de_lambdas(q, False)}
    d = pd.concat([df[df["temporada"] == t] for t in TEMPORADAS])
    y, dias, temp = resultado(d["gl"], d["gv"]), d["dia"].to_numpy(), d["temporada"].to_numpy()
    ll = {n: por_partido(p, y) for n, p in P.items()}
    print(f"{len(y)} partidos, {len(set(dias))} días\n\nf) Comparación completa")
    for n, p in P.items():
        m = metricas(p, y)
        print(f"  {n:<20} log loss {m['log loss']:.4f} · RPS {m['RPS']:.4f} · Brier {m['Brier']:.4f} · acierto {m['acierto']:.1%} · por torneo " + ", ".join(f"{t}: {ll[n][temp == t].mean():.4f}" for t in TEMPORADAS))
    otros = [n for n in P if n != "v2"]
    print("\nDiferencia de v2 contra cada uno (negativo: gana v2)")
    br = lambda p: ((p - np.eye(3)[y]) ** 2).sum(1)
    pes, faltan = {}, {}
    for k, n in zip(("P1", "P2", "P3", "P4"), otros):
        a = bootstrap(ll["v2"], ll[n], dias)
        pes[k], faltan[k] = a[3], a
        t = bootstrap(ll["v2"], ll[n], temp)
        c, e = bootstrap(rps(P["v2"], y), rps(P[n], y), dias), bootstrap(br(P["v2"]), br(P[n]), dias)
        print(f"  {k} {n:<20} log loss {a[0]:+.4f} [{a[1]:+.4f}, {a[2]:+.4f}] p={a[3]:.4f} · por temporada [{t[1]:+.4f}, {t[2]:+.4f}] · RPS {c[0]:+.4f} [{c[1]:+.4f}, {c[2]:+.4f}] · Brier {e[0]:+.4f} [{e[1]:+.4f}, {e[2]:+.4f}]")
    # P5: recalibración, con la covarianza del bootstrap por días
    b0 = recalibrar(P["v2"], y)
    cod = pd.factorize(dias)[0]
    rng = np.random.default_rng(0)
    bs = np.array([recalibrar(P["v2"], y, np.bincount(rng.integers(0, cod.max() + 1, cod.max() + 1), minlength=cod.max() + 1)[cod].astype(float)) for _ in range(1000)])
    dif = b0 - [1, 0, 0]
    pes["P5"] = float(chi2.sf(dif @ np.linalg.solve(np.cov(bs.T), dif), 3))
    ic = np.percentile(bs, [2.5, 97.5], axis=0)
    print(f"  P5 recalibración: pendiente {b0[0]:.2f} [{ic[0, 0]:.2f}, {ic[1, 0]:.2f}], empate {b0[1]:+.2f} [{ic[0, 1]:+.2f}, {ic[1, 1]:+.2f}], visita {b0[2]:+.2f} [{ic[0, 2]:+.2f}, {ic[1, 2]:+.2f}], p={pes['P5']:.4f}")
    h = holm(pes)
    print("  Con Holm: " + ", ".join(f"{k} p={h[k]:.4f} {('no se distingue de calibrado' if h[k] > .05 else 'MAL CALIBRADO') if k == 'P5' else ('demostrado' if h[k] <= .05 and faltan[k][0] < 0 else 'no demostrado')}" for k in sorted(h)))
    print("\nh) Para detectar esa ventaja con 80 % de potencia al 5 %")
    for k, n in zip(("P1", "P2", "P3", "P4"), otros):
        need = len(y) * ((norm.ppf(.975) + norm.ppf(.8)) * faltan[k][4] / abs(faltan[k][0])) ** 2
        print(f"  {k} {n}: {need:,.0f} partidos, {need / 240:.1f} torneos")

    print("\ne) Calibración por tramos de 0,1 (local, empate y visita juntos)")
    tabla = []
    for nombre, k in (("todas", None), ("local", 0), ("empate", 1), ("visita", 2)):
        p = P["v2"].ravel() if k is None else P["v2"][:, k]
        o = np.eye(3)[y].ravel() if k is None else (y == k).astype(float)
        for b in range(10):
            s = np.minimum((p * 10 + 1e-12).astype(int), 9) == b
            if s.any():
                lo, hi = wilson(o[s].sum(), s.sum())
                tabla.append((nombre, b, int(s.sum()), p[s].mean(), o[s].mean(), lo, hi))
    for f in tabla:
        print("  {:<7} {}0-{}0 %: n={:<5} dijo {:.3f} pasó {:.3f} [{:.3f}, {:.3f}]{}".format(f[0], f[1], f[1] + 1, *f[2:], "" if f[5] <= f[3] <= f[6] else "  <- fuera"))

    GRAFICO.write_text(dibujar([f for f in tabla if f[0] == "todas"], len(y)), encoding="utf-8")
    print(f"  Listo: {GRAFICO}")

    print("\nd) Supuestos, con los goles esperados antes de cada partido")
    gl, gv = d["gl"].to_numpy(), d["gv"].to_numpy()
    M = np.array([matriz_marcadores(*x) for x in q])
    M0 = np.array([matriz_marcadores(a, b) for a, b, _ in q])
    filas = {}

    def contra(nombre, obs, esp):
        filas[nombre] = obs.sum(), esp.sum(), 2 * norm.sf(abs(obs.sum() - esp.sum()) / np.sqrt((esp * (1 - esp)).sum())), np.nan
    for g in range(7):
        pl, pv = (M.sum(2)[:, g], M.sum(1)[:, g]) if g < 6 else (M.sum(2)[:, 6:].sum(1), M.sum(1)[:, 6:].sum(1))
        contra(f"equipos con {g if g < 6 else '6 o más'} goles", np.r_[(gl == g) if g < 6 else gl >= 6, (gv == g) if g < 6 else gv >= 6], np.r_[pl, pv])
    contra("empates", y == 1, P["v2"][:, 1])
    contra("0-0", (gl == 0) & (gv == 0), M[:, 0, 0])
    contra("1-1", (gl == 1) & (gv == 1), M[:, 1, 1])
    contra("1-0 y 0-1", (gl + gv == 1), M[:, 1, 0] + M[:, 0, 1])
    contra("gana el local", y == 0, P["v2"][:, 0])
    hs = holm({k: v[2] for k, v in filas.items()})
    for k, v in filas.items():
        print(f"  {k:<26} hubo {v[0]:>5.0f}, esperados {v[1]:7.1f}, p={v[2]:.3f}, con Holm {hs[k]:.3f}{'  <- se aleja' if hs[k] < .05 else ''}")
    print(f"  sin Dixon-Coles esperaba: empates {P['v2 sin Dixon-Coles'][:, 1].sum():.1f}, 0-0 {M0[:, 0, 0].sum():.1f}, 1-1 {M0[:, 1, 1].sum():.1f}, 1-0 y 0-1 {(M0[:, 1, 0] + M0[:, 0, 1]).sum():.1f}")
    lam, g = np.r_[q[:, 0], q[:, 1]], np.r_[gl, gv]
    disp = ((g - lam) ** 2 / lam)
    print(f"  varianza contra media (Poisson = 1): {disp.mean():.3f} ± {1.96 * disp.std() / len(disp) ** .5:.3f} · correlación de los errores local y visita {np.corrcoef(gl - q[:, 0], gv - q[:, 1])[0, 1]:+.3f}")
    print("  localía por año (goles del local por cada gol de la visita):")
    for t, a in df.groupby("temporada"):
        L, V = a["gl"].sum(), a["gv"].sum()
        e = 1.96 * np.sqrt(1 / L + 1 / V)
        print(f"    {t}: {L / V:.2f} [{L / V * np.exp(-e):.2f}, {L / V * np.exp(e):.2f}] · gana el local {(a['gl'] > a['gv']).mean():.0%} · empates {(a['gl'] == a['gv']).mean():.0%} · 0-0 {((a['gl'] == 0) & (a['gv'] == 0)).mean():.0%} · 1-1 {((a['gl'] == 1) & (a['gv'] == 1)).mean():.0%} · {len(a)} partidos")
    pt = modelo.temporadas_por_equipo(df)
    print("  ascendidos, puntos reales menos esperados antes de cada partido:")
    ep, rp = {}, {}
    for l, v, t, p, x in zip(d["local"], d["visita"], temp, P["v2"], y):
        for e, gana in ((l, 0), (v, 2)):
            if e not in pt[t - 1]:
                ep[t, e] = ep.get((t, e), 0) + 3 * p[gana] + p[1]
                rp[t, e] = rp.get((t, e), 0) + (3 if x == gana else 1 if x == 1 else 0)
    print("    " + ", ".join(f"{e} {t}: {rp[t, e]} ({rp[t, e] - ep[t, e]:+.1f})" for t, e in sorted(ep)) + f" · suma {sum(rp.values()) - sum(ep.values()):+.1f}")

    print("\ne) Campeón y descenso, proyectados antes de empezar cada torneo (solo cuatro: no se puede concluir)")
    oficiales = cargar_partidos(con_secretaria=True)
    from prediccion_2027 import simular_2027
    from simulacion import estadisticas
    dentro, errores = [], []
    for t in TEMPORADAS:
        antes, E = df[df["temporada"] < t], sorted(equipos_de(df, t))
        m = modelo_torneo(antes, antes, t, E)
        base, loc, f = m.fuerzas()
        s = simular_2027(E, f, base, loc, m.rho)
        cruces = np.array(list(itertools.permutations(range(len(E)), 2)))
        lam = np.array([m.goles_esperados(E[a], E[b]) for a, b in cruces])
        pts, dif, gf = (np.zeros((SORTEOS, len(E))) for _ in range(3))
        jugar(pts, dif, gf, cruces[:, 0], cruces[:, 1], *sortear_marcadores(lam, m.rho, SORTEOS, np.random.default_rng(0)))
        lo, hi = (np.percentile(pts, x, axis=0, method="inverted_cdf") for x in (10, 90))
        suyos = estadisticas(oficiales[oficiales["temporada"] == t], E)["pts"].reindex(E).to_numpy()
        dentro += list((suyos >= lo) & (suyos <= hi))
        errores += list(np.abs(pts.mean(0) - suyos))
        real = estadisticas(oficiales[oficiales["temporada"] == t], E).sort_values(["pts", "dif", "gf"], ascending=False)
        c, b = real.index[0], list(real.index[-2:])
        print(f"  {t}: campeón {c}, tenía {s.loc[c, 'campeon']:.0%} (lugar {int((s['campeon'] > s.loc[c, 'campeon']).sum()) + 1} de {len(E)}); últimos dos de la tabla: "
              + ", ".join(f"{e} {s.loc[e, 'desciende']:.0%}" for e in b) + f"; error medio en puntos {np.abs(s['pts_esperados'] - real['pts'].reindex(s.index)).mean():.1f}")
    a, b = wilson(sum(dentro), len(dentro))
    print(f"  [exploratorio] puntos reales dentro del rango del 80 % proyectado antes de empezar: {sum(dentro)} de {len(dentro)}, {np.mean(dentro):.0%} [{a:.0%}, {b:.0%}]; "
          f"error medio {np.mean(errores):.1f} puntos. Los equipos de un mismo torneo no son independientes: el intervalo real es más ancho.")


def sensibilidad() -> None:
    df = datos()
    d = pd.concat([df[df["temporada"] == t] for t in TEMPORADAS])
    y, dias = resultado(d["gl"], d["gv"]), d["dia"]
    casos = [{}] + [{k: v} for k, vs in {"VIDA_MEDIA_DIAS": (180, 270, 540, 730), "RIDGE": (1.0, 2.0, 5.0, 10.0),
                                         "REGRESION": (0.5, 0.6, 0.85, 1.0), "RUEDA": (5, 10, 20, 30)}.items() for v in vs]
    r = en_paralelo(_predice, [("v2", t, c) for c in casos for t in TEMPORADAS], df)
    ll = [por_partido(de_lambdas(np.vstack(r[4 * k:4 * k + 4])), y) for k in range(len(casos))]
    print(f"v2 (365 días, ridge 3, 0.7 y 15): log loss {ll[0].mean():.4f}. Diferencia al cambiar un solo valor (positivo: peor que v2):")
    for c, x in zip(casos[1:], ll[1:]):
        print("  {} = {}: {:+.4f} [{:+.4f}, {:+.4f}]".format(*list(c.items())[0], *ic_bootstrap(x, ll[0], dias)))
    print("Con 16 intervalos sin corregir, uno puede quedar fuera de 0 por azar. No se elige ningún valor.")


if __name__ == "__main__":
    que = {"independiente": independiente, "simular": simular, "fugas": fugas, "medir": medir, "sensibilidad": sensibilidad}
    if len(sys.argv) != 2 or sys.argv[1] not in que:
        sys.exit(__doc__)
    que[sys.argv[1]]()
