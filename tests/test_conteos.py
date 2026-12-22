"""Pruebas del modelo de córners, amarillas y tapadas, con datos inventados (sin red ni base).

Uso:
    python tests/test_conteos.py
"""
import unittest
from unittest import mock

import base_temporal   # noqa: F401  aparta la base de .env y agrega src/ a la ruta

import numpy as np
import pandas as pd
from scipy import stats

import conteos


def liga(temporadas=(2018, 2019, 2020), n=8, semilla=0):
    """Todos contra todos, un partido por día. El equipo E0 hace el doble de córners que los demás."""
    rng, filas, k = np.random.default_rng(semilla), [], 0
    for t in temporadas:
        for i in range(n):
            for j in range(n):
                if i != j:
                    k += 1
                    dia = pd.Timestamp(f"{t}-01-01") + pd.Timedelta(days=len(filas) // 2 % (n * (n - 1)))
                    for lado, a, b in (("local", i, j), ("visita", j, i)):
                        media = (6 if lado == "local" else 4) * (2 if a == 0 else 1)
                        tiros = rng.poisson(media)
                        filas.append({"partido_id": k, "temporada": t, "dia": dia, "lado": lado, "equipo": f"E{a}", "rival": f"E{b}",
                                      "loc": 0.5 if lado == "local" else -0.5, "corners": rng.poisson(media), "tiros_rival": tiros,
                                      "tapadas": rng.binomial(tiros, 0.7), "sin_publico": 0.0, "arbitro": f"A{k % 3}"})
    return pd.DataFrame(filas).sort_values(["dia", "partido_id", "lado"]).reset_index(drop=True)


class Modelo(unittest.TestCase):
    def test_recupera_equipo_y_localia(self):
        d = liga()
        p = conteos.predecir(d, "corners", None, 1, 2020)
        ultimo = d["dia"] == d["dia"].max()
        r = d[d["temporada"] == 2020].join(p)
        e0, resto = r[r["equipo"] == "E0"]["mu"].mean(), r[(r["equipo"] != "E0")]["mu"].mean()
        self.assertAlmostEqual(e0 / resto, 2, delta=0.25)
        self.assertAlmostEqual(r[r["lado"] == "local"]["mu"].mean() / r[r["lado"] == "visita"]["mu"].mean(), 1.5, delta=0.15)
        self.assertTrue(p[ultimo].notna().all().all())

    def test_no_mira_el_dia_ni_el_futuro(self):
        d = liga()
        corte = d[d["temporada"] == 2020]["dia"].iloc[40]
        otro = d.copy()
        desde = otro["dia"] >= corte
        otro.loc[desde, ["corners", "tapadas", "tiros_rival"]] = [30, 10, 40]
        for objetivo in ("corners", "tapadas"):
            a, b = (conteos.predecir(x, objetivo, 365, 30, 2020) for x in (d, otro))
            hasta = d["dia"] <= corte
            np.testing.assert_allclose(a[hasta], b[hasta])
            self.assertGreater(np.nanmax(np.abs((a - b)[~hasta].to_numpy())), 0.1)
        for simple in (False, True):
            a, b = (conteos.bases(x, "corners", 2020, simple) for x in (d, otro))
            for base in a:
                np.testing.assert_allclose(a[base][hasta], b[base][hasta])

    def test_mas_ridge_acerca_al_promedio(self):
        d = liga()
        ancho = [conteos.predecir(d, "corners", None, r, 2020)["mu"].std() for r in (1, 100, 1e5)]
        self.assertTrue(ancho[0] > ancho[1] > ancho[2])

    def test_equipo_nuevo_es_el_promedio(self):
        d = liga()
        d.loc[d["temporada"] == 2020, "equipo"] = d["equipo"].replace("E1", "Nuevo")
        p = d.join(conteos.predecir(d, "corners", None, 1, 2020))
        nuevo = p[p["equipo"] == "Nuevo"].iloc[0]
        self.assertTrue(3 < nuevo["mu"] < 9)

    def test_tapadas_a_partir_de_los_tiros(self):
        d = liga()
        r = d.join(conteos.predecir(d, "tapadas", None, 1, 2020)).dropna(subset=["mu"])
        self.assertAlmostEqual(r["mu"].mean() / r["tiros_rival"].mean(), 0.7, delta=0.05)


class Vigente(unittest.TestCase):
    """Lo que se registra y se muestra tiene que ser el mismo cálculo que se validó."""
    def setUp(self):
        d = liga()
        self.dia = d[d["temporada"] == 2020]["dia"].iloc[60]
        self.antes, self.hoy = d[d["dia"] < self.dia], d["dia"] == self.dia
        self.d = d
        with mock.patch.dict(conteos.ELEGIDO, {"corners": {2020: (365, 30)}}):
            self.m = conteos.Vigente(self.antes, "corners", 2020, hoy=self.dia)

    def test_igual_que_la_validacion(self):
        p, b = conteos.predecir(self.d, "corners", 365, 30, 2020)[self.hoy], conteos.bases(self.d, "corners", 2020)
        f = self.d[self.hoy].reset_index(drop=True)
        l, v = f[f["lado"] == "local"].iloc[0], f[f["lado"] == "visita"].iloc[0]
        np.testing.assert_allclose(self.m.esperados(l["equipo"], v["equipo"]), p["mu"], rtol=1e-4)
        np.testing.assert_allclose(self.m.alfa, p["alfa"], atol=1e-4)
        for nombre in ("liga", "equipo"):
            x = b[nombre][self.hoy]
            np.testing.assert_allclose(self.m.de_base(nombre, l["equipo"], v["equipo"]), [*x["mu"], x["alfa"].iloc[0]], rtol=1e-6)

    def test_equipo_sin_datos(self):
        a, b = self.m.esperados("Nuevo", "Otro"), self.m.de_base("liga", "Nuevo", "Otro")
        self.assertEqual(self.m.de_base("equipo", "Nuevo", "Otro")[:2], b[:2])
        self.assertTrue(a[0] > a[1] and abs(a[0] / b[0] - 1) < 0.25)
        self.assertNotIn("Nuevo", self.m.recientes)

    def test_rango(self):
        for mu, (lo, hi) in zip(self.m.esperados("E0", "E1"), self.m.rangos("E0", "E1")):
            d = conteos.distribucion(mu, self.m.alfa)
            self.assertTrue(d.cdf(lo) >= 0.1 > d.cdf(lo - 1) and d.cdf(hi) >= 0.9 > d.cdf(hi - 1))


class Distribucion(unittest.TestCase):
    def test_binomial_negativa_y_poisson(self):
        y = np.arange(200)
        d = conteos.distribucion(5, 0.2)
        self.assertAlmostEqual(d.mean(), 5)
        self.assertAlmostEqual(d.var(), 5 + 0.2 * 25)
        self.assertAlmostEqual(np.exp(-conteos.log_loss(y, 5.0, 0.2)).sum(), 1)
        np.testing.assert_allclose(conteos.log_loss(y[:20], 5.0, 0.0), -stats.poisson(5).logpmf(y[:20]))

    def test_dispersion(self):
        rng, mu, w = np.random.default_rng(1), np.full(200_000, 5.0), np.ones(200_000)
        self.assertAlmostEqual(conteos.dispersion(rng.negative_binomial(5, 0.5, 200_000), mu, w), 0.2, delta=0.02)
        self.assertEqual(conteos.dispersion(rng.binomial(10, 0.5, 200_000), mu, w), 0)   # varía menos que una Poisson

    def test_atajar_una_parte_conserva_la_dispersion(self):
        rng = np.random.default_rng(2)
        t = rng.binomial(rng.negative_binomial(5, 0.5, 400_000), 0.7)
        self.assertAlmostEqual(conteos.dispersion(t, np.full(len(t), 3.5), np.ones(len(t))), 0.2, delta=0.02)


class Medir(unittest.TestCase):
    def test_elige_solo_con_anios_anteriores(self):
        perdidas = np.array([[1, 2], [1, 2], [9, 1], [9, 1]], float)
        self.assertEqual(conteos.elegir_por_anio(perdidas, np.array([2019, 2020, 2021, 2022]), [2019, 2020, 2021, 2022], 1), {2019: 1, 2020: 0, 2021: 0, 2022: 1})

    def test_tapadas_sin_los_casos_raros(self):
        d = pd.DataFrame({"tapadas": [3, 5, None], "tiros_rival": [4, 4, 4]})
        self.assertEqual(len(conteos.filas_de(d, "tapadas", {})[0]), 1)
        self.assertEqual(len(conteos.filas_de(d, "tapadas", {"raros": True})[0]), 2)

    def test_contra_la_principal(self):
        r = pd.DataFrame({"partido_id": range(6), "lado": "local", "dia": range(6), "y": 3.0, "mu": 3.0, "alfa": 0.0})
        r.attrs["perdidas"] = np.zeros((6, 2))
        peor = r.assign(mu=5.0)
        self.assertGreater(conteos.contra_principal(peor, r.iloc[:4])["d_ll_principal_lo"], 0)   # solo filas en común
        self.assertEqual(conteos.contra_principal(r.assign(y=2.0), r), {})   # predicen otra cuenta: no se comparan

    def test_criterio(self):
        f = {"d_ll_liga_hi_aj": -0.001, "d_ll_equipo_hi_aj": 0.001}
        self.assertFalse(conteos.supera_validacion(f))
        self.assertTrue(conteos.supera_validacion(f | {"d_ll_equipo_hi_aj": -0.001}))
        g = {f"d_{m}_{b}": -0.01 for m in ("ll", "eam") for b in ("liga", "equipo")}
        self.assertTrue(conteos.supera_prueba(g))
        self.assertFalse(conteos.supera_prueba(g | {"d_eam_liga": 0.01}))

    def test_intervalo_ajustado_es_mas_ancho(self):
        x = np.random.default_rng(3).normal(size=300)
        dias = np.arange(300) // 3
        (_, a, b), (_, c, d) = conteos.bootstrap(x, dias), conteos.bootstrap(x, dias, conteos.NIVEL)
        self.assertTrue(c < a < b < d)


if __name__ == "__main__":
    unittest.main(verbosity=2)
