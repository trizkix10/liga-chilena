"""La proyección de jugadores no usa datos futuros, y sus piezas hacen lo que dicen. Con una liga inventada, sin red ni base.

Uso:
    python tests/test_proyeccion.py
"""
import json
import unittest

import base_temporal  # noqa: F401  (ninguna prueba llega a la base real)
import numpy as np
import pandas as pd

import proyeccion as py
from proyeccion import Datos, Evaluacion, Receta

EQUIPOS = ["A", "B", "C", "D", "E", "F"]
RECETAS = [Receta(), Receta(kappa=5, vida=365), Receta(mezcla=0.5), Receta(edad=True), Receta(fuerza=0.5), Receta(epoca=True),
           Receta(vida=730, mezcla=0.5, edad=True, fuerza=1.0, epoca=True, freno=20)]


def liga(temporadas=range(2017, 2023), semilla=1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Seis equipos, todos contra todos, ocho jugadores por equipo; cada año un par cambia de club."""
    r, filas, partidos, pid = np.random.default_rng(semilla), [], [], 0
    posiciones = ["G", "CD-L", "CB", "CM", "DM", "F", "ST", "SUB"]
    for t in temporadas:
        plantel = {e: [f"{EQUIPOS[(i + (t - 2017) * (k == 5)) % 6]}{k}" for k in range(8)] for i, e in enumerate(EQUIPOS)}
        for n, (a, b) in enumerate((x, y) for x in EQUIPOS for y in EQUIPOS if x != y):
            pid += 1
            fecha = pd.Timestamp(f"{t}-02-01T20:00Z") + pd.Timedelta(days=10 * n)
            marcador = {}
            for lado, e, rival in (("local", a, b), ("visita", b, a)):
                nuevas = []
                for k, ident in enumerate(plantel[e]):
                    minutos = 25 if k == 7 else int(r.integers(60, 91))
                    goles = int(r.poisson([0, .03, .05, .1, .08, .4, .3, .1][k]))
                    nuevas.append({"partido_id": pid, "temporada": t, "fecha": fecha, "jugador_id": ident, "jugador": ident, "equipo": e, "rival": rival,
                                   "lado": lado, "titular": float(k != 7), "posicion": posiciones[k], "minutos": float(minutos), "goles": goles,
                                   "tiros_arco": float(goles + r.poisson(0.4)), "nacimiento": pd.Timestamp(f"{1985 + k * 2}-05-01", tz="UTC"),
                                   "puesto_ficha": "Medio"})
                marcador[lado] = sum(f["goles"] for f in nuevas)
                filas += [{**f, "goles_equipo": marcador[lado], "arco_equipo": sum(g["tiros_arco"] for g in nuevas) + 1} for f in nuevas]
            partidos.append({"id": pid, "temporada": t, "fecha": fecha, "local": a, "visita": b, "gl": marcador["local"], "gv": marcador["visita"]})
    return pd.DataFrame(filas), pd.DataFrame(partidos)


def por_nombre(D: Datos, valores: np.ndarray) -> pd.Series:
    return pd.Series(valores, index=D.ids)


class SinDatosFuturos(unittest.TestCase):
    """Cambiar los goles y los tiros de T en adelante, o borrar lo que viene después de T, no puede mover la proyección de T."""
    T = 2021

    @classmethod
    def setUpClass(cls):
        d, p = liga()
        cls.original = Datos(d.copy(), p.copy())
        futuro, pf, r = d["temporada"] >= cls.T, p["temporada"] >= cls.T, np.random.default_rng(9)
        d2, p2 = d.copy(), p.copy()
        for c in ("goles", "goles_equipo"):
            d2.loc[futuro, c] = r.integers(0, 9, futuro.sum())
        for c in ("tiros_arco", "arco_equipo"):
            d2.loc[futuro, c] = r.integers(0, 30, futuro.sum()).astype(float)
        for c in ("gl", "gv"):
            p2.loc[pf, c] = r.integers(0, 9, pf.sum())
        cls.otros = {"goles y tiros cambiados": Datos(d2, p2),
                     "sin lo posterior": Datos(d[d["temporada"] <= cls.T].copy(), p[p["temporada"] <= cls.T].copy())}

    def iguales(self, f):
        base = por_nombre(self.original, f(self.original))
        for nombre, D in self.otros.items():
            with self.subTest(nombre):
                np.testing.assert_allclose(por_nombre(D, f(D)).reindex(base.index), base, rtol=1e-9)

    def test_recetas(self):
        for r in RECETAS:
            with self.subTest(str(r)):
                self.iguales(lambda D: py.tasas(D, self.T, r))
                self.iguales(lambda D: py.esperados(D, self.T, r))

    def test_bases(self):
        for nombre, (f, opciones) in py.BASES.items():
            with self.subTest(nombre):
                self.iguales(lambda D: f(D, self.T, opciones[0]))

    def test_lo_que_se_elige(self):
        """κ, vida, piso y dispersión de T salen de las temporadas anteriores."""
        opciones = py.con_kappa([Receta(), Receta(vida=365), Receta(mezcla=0.5)])
        for f, lista in ((None, opciones), (py.base_historico, py.PISOS)):
            a = Evaluacion(self.original)
            x = a.elegir(self.T, f, lista)
            for nombre, D in self.otros.items():
                with self.subTest(nombre):
                    b = Evaluacion(D)
                    self.assertEqual(b.elegir(self.T, f, lista), x)
                    self.assertEqual(py.dispersion(b, self.T, f, x), py.dispersion(a, self.T, f, x))

    def test_rango_segun_historial(self):
        self.iguales(lambda D: py.falta_saber(D, self.T, Receta()))
        for D in self.otros.values():
            self.assertEqual(py.variacion_anual(Evaluacion(D), self.T, Receta()), py.variacion_anual(Evaluacion(self.original), self.T, Receta()))

    def test_minutos(self):
        def f(D):
            q, X = py.rasgos_minutos(D, self.T)
            sigue, partes = py.Minutos(D, self.T).predecir(X)
            v = np.full(D.n, -1.0)
            v[q] = sigue * partes.mean(1)
            return v
        self.iguales(f)

    def test_la_prueba_detectaria_una_fuga(self):
        """Lo mismo, pero mirando T + 1: ahí sí tiene que cambiar."""
        a, b = (por_nombre(D, py.tasas(D, self.T + 1, Receta())) for D in (self.original, self.otros["goles y tiros cambiados"]))
        self.assertGreater(float((a - b).abs().max()), 0.01)


class Piezas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.D = Datos(*liga())

    def test_con_pocos_minutos_queda_cerca_de_su_puesto(self):
        """κ enorme = promedio del puesto; κ casi 0 = promedio del jugador."""
        np.testing.assert_allclose(py.tasas(self.D, 2021, Receta(kappa=1e9)), py.base_puesto(self.D, 2021), rtol=1e-5)
        propio = py.base_historico(self.D, 2021, 0.0)
        np.testing.assert_allclose(py.tasas(self.D, 2021, Receta(kappa=1e-9)), propio, atol=1e-8)

    def test_rango_es_el_tramo_mas_corto(self):
        pmf = np.array([[0.05, 0.10, 0.60, 0.20, 0.05], [0.95, 0.05, 0, 0, 0], [0.45, 0.40, 0.10, 0.05, 0], [0.2, 0.2, 0.2, 0.2, 0.2]])
        bajo, alto = py.rango(pmf)
        self.assertEqual((bajo.tolist(), alto.tolist()), ([2, 0, 0, 0], [3, 0, 1, 3]))

    def test_con_mas_goles_en_su_historial_el_rango_se_angosta(self):
        h, G = py.falta_saber(self.D, 2021, Receta()), self.D.suma(self.D.g, self.D.t < 2021)
        f = (self.D.puestos(2021) == "Delantero")
        orden = np.argsort(G[f])
        self.assertTrue((np.diff(h[f][orden]) <= 1e-12).all())
        a = 1 / np.array([4.0, 30.0])
        np.testing.assert_allclose(py.juntar(a, 0.0), a)
        self.assertGreater(py.juntar(a, 0.1).min(), a.min() + 0.1 - 1e-12)

    def test_acierto_continuo_da_el_nivel_si_las_probabilidades_son_ciertas(self):
        for p in ([0.7, 0.2, 0.1], [0.3, 0.3, 0.2, 0.2]):
            p = np.array(p)
            valor = sum(q * py.acierto_continuo(p[None], np.array([k]))[0] for k, q in enumerate(p))
            self.assertAlmostEqual(valor, 0.8)

    def test_pmf_suma_uno_y_binomial_negativa_abre_el_rango(self):
        partes = np.full((1, 50), 0.8)
        a, b = (py.pmf_total(np.array([0.4]), partes, 30, alfa) for alfa in (0.0, 0.3))
        self.assertAlmostEqual(float(a.sum()), 1)
        self.assertAlmostEqual(float((a @ np.arange(a.shape[1]))[0]), 0.4 * 0.8 * 30, places=3)
        self.assertGreater(py.rango(b)[1][0] - py.rango(b)[0][0], py.rango(a)[1][0] - py.rango(a)[0][0])

    def test_los_que_se_van_cuentan_con_cero(self):
        d, p = liga()
        d = d[~((d["temporada"] == 2022) & d["jugador_id"].isin(["A3", "B4"]))]
        ev = Evaluacion(Datos(d, p))
        f = py.totales(ev, [2022], [Receta()])
        fuera = f[~f["siguio"]]
        self.assertEqual({ev.D.ids[k] for k in fuera["k"]}, {"A3", "B4"})
        self.assertEqual((fuera["y"].sum(), fuera["minutos"].sum()), (0, 0))

    def test_equipo_sin_alineacion_no_es_haberse_ido(self):
        """A pierde sus alineaciones en 2021: sus jugadores de 2022 que no aparecen ese año quedan "sin dato", no como idos."""
        d, p = liga()
        d = d[~((d["temporada"] == 2021) & (d["equipo"] == "A") & (d["jugador_id"] != "A1"))]
        d.loc[(d["temporada"] == 2021) & (d["equipo"] == "A"), "minutos"] = np.nan
        D = Datos(d, p)
        self.assertIn(("A1", 2021), D.sin_minutos)
        self.assertIn(("A3", 2021), D.sin_minutos)
        self.assertNotIn("A3", {D.ids[k] for k in py.totales(Evaluacion(D), [2021], [Receta()])["k"]})

    def test_la_regla(self):
        base = {"dif": -0.01, "bajo": -0.02, "alto": -0.001, "mejora_en": 4, "de": 6}
        self.assertTrue(py.pasa(base))
        for cambio in ({"alto": 0.001}, {"mejora_en": 3}, {"dif": 0.01}):
            self.assertFalse(py.pasa(base | cambio))


class Comparar(unittest.TestCase):
    """Lo que sale a la página en "Comparar jugadores"."""

    def test_probabilidad_contra_una_simulacion(self):
        r = np.random.default_rng(2027)
        for a, fa, b, fb in ((0.70, 17.6, 0.61, 13.5), (0.46, 11.4, 0.33, 14.0), (0.05, 2.4, 0.33, 14.0), (0.03, 1.0, 0.04, 1.8), (0.5, 9.0, 0.5, 9.0)):
            x, y = r.gamma(fa, a / fa, 400_000), r.gamma(fb, b / fb, 400_000)
            p = float(py.prob_mejor(a, fa, b, fb))
            self.assertAlmostEqual(p, float((x > y).mean()), delta=0.004)
            self.assertAlmostEqual(p + float(py.prob_mejor(b, fb, a, fa)), 1.0)
        self.assertAlmostEqual(float(py.prob_mejor(0.5, 9.0, 0.5, 9.0)), 0.5)

    def test_mejor_escrito_solo_cambia_tildes(self):
        self.assertEqual(py.mejor_escrito("Victor Campos", "Víctor Campos"), "Víctor Campos")
        self.assertEqual(py.mejor_escrito("Benjamín Pérez", "Benjamin Pérez"), "Benjamín Pérez")
        self.assertEqual(py.mejor_escrito("Juan Soto", "José Pérez"), "Juan Soto")

    def test_goles_raros_contra_una_simulacion(self):
        """El nivel sale de una Gamma y los goles del año, de un Poisson con ese nivel: la misma cuenta, por otro camino."""
        sorteo, vistos = np.random.default_rng(2027), set()
        for goles, minutos, tasa, forma in ((30, 2406, 0.70, 17), (1, 1386, 0.33, 14), (9, 1999, 0.51, 15), (0, 900, 0.03, 3), (3, 1047, 0.05, 2.5)):
            hechos = sorteo.poisson(sorteo.gamma(forma, tasa / forma, 400_000) * minutos / 90)
            esperado = int((hechos >= goles).mean() < py.RAREZA) - int((hechos <= goles).mean() < py.RAREZA)
            self.assertEqual(py.goles_raros(goles, minutos, tasa, forma), esperado, (goles, minutos))
            vistos.add(esperado)
        self.assertEqual(vistos, {1, 0, -1})
        self.assertEqual(py.goles_raros(0, 0, 0.1, 5), 0)                 # no jugó

    def test_archivo_publicado(self):
        """Sin arqueros ni fechas de nacimiento; con pocos datos no hay proyección; los pares de control están en la lista."""
        texto = py.SALIDA.read_text(encoding="utf-8")
        d = json.loads(texto[texto.index("{"):texto.rindex("}") + 1])
        self.assertEqual(d["columnas"], ["id", "jugador", "equipo", "puesto", "tasa", "bajo", "alto", "forma", "goles", "minutos", "antes", "raro"])
        filas = {f[0]: dict(zip(d["columnas"], f)) for f in d["jugadores"]}
        self.assertEqual(len(filas), len(d["jugadores"]))
        self.assertEqual({f["puesto"] for f in filas.values()}, {"Defensa", "Medio", "Delantero"})
        for f in filas.values():
            modelo = [f[c] for c in ("tasa", "bajo", "alto", "forma")]
            self.assertIn(modelo.count(None), (0, 4))
            self.assertEqual(f["goles"] is None, f["minutos"] is None)
            if f["tasa"] is not None:
                self.assertTrue(f["bajo"] < f["tasa"] < f["alto"])
                self.assertIsNotNone(f["minutos"])
                self.assertEqual(f["raro"], py.goles_raros(f["goles"], f["minutos"], f["tasa"], f["forma"]))
            else:
                self.assertEqual(f["raro"], 0)
        for a, b, p in d["control"]:
            x, y = filas[a], filas[b]
            self.assertAlmostEqual(float(py.prob_mejor(x["tasa"], x["forma"], y["tasa"], y["forma"])), p, places=4)


if __name__ == "__main__":
    unittest.main()
