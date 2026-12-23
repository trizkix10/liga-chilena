"""Las fuerzas de un torneo (`fuerzas_torneo`, en src/modelo.py): las mismas en todas partes y sin saltos. Con partidos ficticios.

Uso:
    python tests/test_fuerzas.py
"""
import itertools
import unittest
from unittest import mock

import test_torneo as tt   # primero: aparta la base de .env y agrega src/ a la ruta

import numpy as np
import pandas as pd

import arranque
import db
import prediccion_2027
import predicciones
import simulacion
from modelo import (RUEDA, VERSION, ModeloDixonColes, cargar_partidos, fuerzas_torneo, matriz_marcadores, modelo_torneo, modelo_vigente,
                    resultado_1x2, sortear_marcadores)

EQUIPOS = tt.SIGUEN + tt.SUBEN
CRUCES = list(itertools.permutations(EQUIPOS, 2))
SIGUEN, SUBEN = [f"E{i}" for i in range(8)], ["Nuevo", "Otro"]
F = pd.DataFrame(np.random.default_rng(1).normal(0, 0.3, (10, 2)), index=SIGUEN + SUBEN, columns=["ataque", "defensa"])


def como_la_pagina(d, l, v):
    """(λ local, λ visita, 1X2) con los números redondeados de web/datos.js, igual que predecir() en web/index.html."""
    f = d["fuerzas"]
    a, b = np.exp(d["base"] + d["local"] + f[l]["a"] + f[v]["d"]), np.exp(d["base"] + f[v]["a"] + f[l]["d"])
    return a, b, resultado_1x2(matriz_marcadores(a, b, d["rho"]))


def lams_simulados(modulo, hacer):
    """Los λ con que `modulo` sortea los partidos al llamar a `hacer`."""
    with mock.patch.object(modulo, "sortear_marcadores", wraps=sortear_marcadores) as s:
        hacer()
    return s.call_args.args[0]


class Cuenta(unittest.TestCase):
    def test_igual_a_la_variante_que_se_midio(self):
        """Lo que se publica es lo que midió src/arranque.py: «sube», con los ascendidos como en la proyección."""
        rng = np.random.default_rng(2)
        for _ in range(20):
            n = {e: int(k) for e, k in zip(F.index, rng.integers(0, 31, len(F)))}
            pd.testing.assert_frame_equal(fuerzas_torneo(F, SIGUEN, SUBEN, n), arranque.ajustar_fuerzas(F, n, SIGUEN, SUBEN, "sube", "proyección"))

    def test_de_la_partida_a_la_fuerza_propia(self):
        inicio = fuerzas_torneo(F, SIGUEN, SUBEN)
        np.testing.assert_allclose(inicio.loc[SIGUEN], 0.7 * F.loc[SIGUEN])
        debiles = (inicio.loc[SIGUEN, "ataque"] - inicio.loc[SIGUEN, "defensa"]).nsmallest(4).index
        for e in SUBEN:
            np.testing.assert_allclose(inicio.loc[e], inicio.loc[debiles].mean())
        for n in (RUEDA, 30):
            np.testing.assert_allclose(fuerzas_torneo(F, SIGUEN, SUBEN, dict.fromkeys(F.index, n)), F)

    def test_cada_partido_es_un_paso_chico(self):
        """Con los mismos resultados, jugar un partido más mueve la fuerza de un equipo cerca de un quinceavo del camino."""
        camino = (fuerzas_torneo(F, SIGUEN, SUBEN, dict.fromkeys(F.index, RUEDA)) - fuerzas_torneo(F, SIGUEN, SUBEN)).abs()
        for e in F.index:
            pasos = [fuerzas_torneo(F, SIGUEN, SUBEN, {e: n}).loc[e] for n in range(RUEDA + 3)]
            for n, (a, b) in enumerate(zip(pasos, pasos[1:])):
                with self.subTest(equipo=e, partido=n + 1):
                    self.assertTrue(((b - a).abs() <= 2 * camino.loc[e] / RUEDA + 0.03).all())


class EnTodasPartes(tt.ConHistoria):
    def comparar(self, d, lams, cruces):
        """Cruce (los números de la página), Python y los λ de la simulación, en los 240 cruces."""
        m = modelo_vigente()
        self.assertEqual(sorted(cruces), sorted(CRUCES))
        for (l, v), lam in zip(cruces, lams):
            a, b, p = como_la_pagina(d, l, v)
            np.testing.assert_allclose([a, b], lam, atol=1e-3)
            np.testing.assert_allclose(m.goles_esperados(l, v), lam, atol=1e-9)
            np.testing.assert_allclose(p, m.probabilidades(l, v), atol=2e-4)

    def test_1_sin_fixture(self):
        d, tabla = tt.construir(), prediccion_2027.proyectar_2027(n=100)[0]
        orden = [e for e in simulacion.simular(tt.ANTES, 100).index if e not in tt.BAJAN] + tt.SUBEN
        self.assertEqual(len(tabla), 16)
        self.comparar(d, lams_simulados(prediccion_2027, lambda: prediccion_2027.proyectar_2027(n=10)), list(itertools.permutations(orden, 2)))

    def test_2_al_aparecer_el_fixture_no_hay_salto(self):
        n = 50_000   # con 10.000, el puro azar mueve hasta 1,5 puntos
        antes, d_antes = prediccion_2027.proyectar_2027(n=n)[0], tt.construir()
        db.guardar(tt.fixture())
        despues, d = simulacion.simular(tt.T, n), tt.construir()
        self.assertIsNone(d["proyeccion"])
        self.assertEqual(d["fuerzas"], d_antes["fuerzas"])
        for c in ("campeon", "desciende"):
            self.assertLess((despues[c] - antes[c]).abs().max(), 0.015)
        p = simulacion.partidos_pendientes(tt.T)
        self.comparar(d, lams_simulados(simulacion, lambda: simulacion.simular(tt.T, 10)), list(zip(p["local"], p["visita"])))

    def test_3_registro_y_api(self):
        import api
        api.recargar()
        predicciones.registrar()
        r, m = predicciones.leer_registro(), modelo_vigente()
        self.assertEqual(len(r), 240)
        self.assertTrue(r["version_modelo"].str.startswith(f"v{VERSION} ").all())
        for f in r.itertuples():
            p = m.probabilidades(f.local, f.visita)
            np.testing.assert_allclose([f.p_local, f.p_empate, f.p_visita], p, atol=1e-4)
            a = api.predecir(f.local, f.visita)
            np.testing.assert_allclose([a.p_local, a.p_empate, a.p_visita], p, atol=1e-4)

    def test_4_nadie_salta_al_jugar(self):
        """Un torneo entero, fecha por fecha: ninguna probabilidad de ganar se mueve más de 10 puntos por jugar un partido, y a los
        20 partidos quedan las fuerzas del modelo tal cual."""
        db.guardar(tt.fixture(jugados=160, desde=-150))
        df = cargar_partidos()
        torneo = df[df["temporada"] == tt.T].sort_values("fecha")
        dias, antes = sorted(torneo["fecha"].unique()), None
        for dia in [*dias, dias[-1] + pd.Timedelta(days=1)]:
            previos = df[df["fecha"] < dia]
            m = modelo_torneo(previos, previos, tt.T, EQUIPOS)
            p = np.array([m.probabilidades(l, v) for l, v in CRUCES])
            if antes is not None:
                self.assertLess(np.abs(p - antes).max(), 0.10)
            antes = p
        crudo = ModeloDixonColes().entrenar(df, tt.T, EQUIPOS)
        np.testing.assert_allclose(antes, [crudo.probabilidades(l, v) for l, v in CRUCES], atol=1e-9)


if __name__ == "__main__":
    unittest.main(verbosity=2)
