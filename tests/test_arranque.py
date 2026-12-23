"""Fuerzas al empezar un torneo (src/arranque.py): las variantes hacen lo que dice la regla. Con datos inventados.

Uso:
    python tests/test_arranque.py
"""
import unittest

import base_temporal  # noqa: F401  (apunta la base a una carpeta temporal)
import numpy as np
import pandas as pd

import arranque as a
from prediccion_2027 import REGRESION

SIGUEN, SUBEN = [f"E{i}" for i in range(8)], ["Nuevo", "Otro"]
F = pd.DataFrame(np.random.default_rng(1).normal(0, 0.3, (10, 2)), index=SIGUEN + SUBEN, columns=["ataque", "defensa"])


class Fuerzas(unittest.TestCase):
    def test_sin_partidos_es_la_proyeccion(self):
        """Con «sube» y los ascendidos como en la proyección, el primer día no hay salto: mismas cuentas que fuerzas_torneo."""
        g = a.ajustar_fuerzas(F, {}, SIGUEN, SUBEN, "sube", "proyección")
        f = F * REGRESION
        ref = f.loc[(f.loc[SIGUEN, "ataque"] - f.loc[SIGUEN, "defensa"]).nsmallest(4).index].mean()
        np.testing.assert_allclose(g.loc[SIGUEN], f.loc[SIGUEN])
        for e in SUBEN:
            np.testing.assert_allclose(g.loc[e], ref)

    def test_despues_de_la_rueda_es_el_modelo(self):
        n = {e: a.RUEDA + 3 for e in F.index}
        for trato in a.TRATOS:
            np.testing.assert_allclose(a.ajustar_fuerzas(F, n, SIGUEN, SUBEN, "sube", trato), F)
        np.testing.assert_allclose(a.ajustar_fuerzas(F, {}, SIGUEN, SUBEN, "actual", "hoy"), F)

    def test_cada_equipo_se_suelta_con_sus_partidos(self):
        g = a.ajustar_fuerzas(F, {"E0": 5}, SIGUEN, SUBEN, "sube", "hoy")
        np.testing.assert_allclose(g.loc["E0"], 0.8 * F.loc["E0"])
        np.testing.assert_allclose(g.loc["E1"], REGRESION * F.loc["E1"])
        np.testing.assert_allclose(g.loc[SUBEN], F.loc[SUBEN])


class Regla(unittest.TestCase):
    def datos(self, efecto):
        """240 partidos por año en 60 días; `efecto(fecha)` se suma al log loss de «sube»."""
        azar, filas = np.random.default_rng(3), []
        for t in (2023, 2024, 2025):
            for i in range(240):
                fecha, ll = i // 8 + 1, azar.normal(1, 0.3)
                for v in a.VARIANTES:
                    filas.append({"i": t * 1000 + i, "t": t, "dia": (t, i // 4), "v": v, "asc": i % 4 == 0, "fecha": fecha,
                                  "ll": ll + (efecto(fecha) + azar.normal(0, 0.01) if v[0] == "sube" else 0)})
        return pd.DataFrame(filas)

    def test_adopta_solo_si_mejora_y_no_empeora_un_tramo(self):
        self.assertEqual(a.etapa_1(self.datos(lambda f: -0.02)), "sube")
        self.assertEqual(a.etapa_1(self.datos(lambda f: 0)), "actual")
        self.assertEqual(a.etapa_1(self.datos(lambda f: 0.02 if f > 20 else -0.05)), "actual")


if __name__ == "__main__":
    unittest.main()
