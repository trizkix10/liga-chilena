"""Las cuentas de base: Dixon-Coles, peso temporal, ridge, tabla de puntos, desempates, resultados por secretaría y autogoles. Con
partidos ficticios, en una base temporal y sin red.

Uso:
    python tests/test_calculos.py
"""
import unittest

from base_temporal import BaseTemporal   # primero: aparta la base de .env y agrega src/ a la ruta

import numpy as np
import pandas as pd
from scipy.stats import poisson

import db
import espn
import exportar
from goleadores import cargar_detalle
from modelo import VIDA_MEDIA_DIAS, ModeloDixonColes, cargar_partidos, matriz_marcadores, pesos_temporales
from simulacion import estadisticas, partidos_pendientes, resumir
from torneo import TEMPORADA


def partido(id, fecha, local, visita, gl, gv, estado="FT", temporada=2026):
    return (id, 265, temporada, fecha, None, estado, local, visita, gl, gv)


class DixonColes(unittest.TestCase):
    def test_mueve_los_empates_sin_cambiar_los_goles_de_cada_equipo(self):
        """La corrección de Dixon y Coles (1997) deja igual la distribución de goles de cada equipo: solo cambia cómo se juntan.
        Con τ mal escrito, por ejemplo con los λ cambiados, esto no se cumple."""
        lam_l, lam_v, rho = 1.7, 0.8, 0.16
        m = matriz_marcadores(lam_l, lam_v, rho)
        goles = np.arange(len(m))
        np.testing.assert_allclose(m.sum(1), poisson.pmf(goles, lam_l), atol=1e-5)
        np.testing.assert_allclose(m.sum(0), poisson.pmf(goles, lam_v), atol=1e-5)
        sin = matriz_marcadores(lam_l, lam_v)
        self.assertAlmostEqual(m[0, 0] / sin[0, 0], 1 - lam_l * lam_v * rho)
        self.assertAlmostEqual(m[1, 1] / sin[1, 1], 1 - rho)
        self.assertGreater(m[1, 0], sin[1, 0])
        self.assertGreater(m[0, 1], sin[0, 1])

    def test_un_partido_de_hace_un_anio_pesa_la_mitad(self):
        fechas = pd.Series(pd.to_datetime(["2026-01-01", "2025-01-01", "2024-01-02"], utc=True))
        self.assertEqual(VIDA_MEDIA_DIAS, 365)
        np.testing.assert_allclose(pesos_temporales(fechas, VIDA_MEDIA_DIAS), [1, 0.5, 0.25])

    def test_un_ascendido_con_historia_antigua_parte_como_los_mas_debiles(self):
        """Sin acercar el ridge a los 4 más débiles, quien jugó hace muchos años quedaría como un equipo promedio."""
        equipos, filas = [f"E{i}" for i in range(8)], []
        for anio in (2025, 2026):
            for i, l in enumerate(equipos):
                for j, v in enumerate(equipos):
                    if l != v:   # los primeros ganan y los últimos pierden
                        filas.append((f"{anio}-{1 + (i + j) % 12:02d}-{1 + i * 3:02d}", anio, l, v, 2 if i < j else 0, 2 if j < i else 0))
        filas += [("2010-05-01", 2010, "Vuelve", "E0", 1, 1), ("2010-05-08", 2010, "E1", "Vuelve", 1, 1)]
        df = pd.DataFrame(filas, columns=["fecha", "temporada", "local", "visita", "gl", "gv"])
        df["fecha"] = pd.to_datetime(df["fecha"], utc=True)
        m = ModeloDixonColes().entrenar(df, 2027, equipos[:7] + ["Vuelve"])
        fuerza = pd.Series(m.att) - pd.Series(m.dfn)
        self.assertLess(fuerza["Vuelve"], fuerza[equipos].median())
        self.assertAlmostEqual(fuerza["Vuelve"], m.att_nuevo - m.dfn_nuevo, delta=0.05)


class TablaDePuntos(unittest.TestCase):
    def test_tres_por_ganar_uno_por_empatar(self):
        j = pd.DataFrame([("2026-01-01", "A", "B", 2, 0), ("2026-01-08", "B", "C", 1, 1), ("2026-01-15", "C", "A", 0, 3)],
                         columns=["fecha", "local", "visita", "gl", "gv"])
        t = estadisticas(j)
        self.assertEqual(t["pts"].to_dict(), {"A": 6, "B": 1, "C": 1})
        self.assertEqual(t["dif"].to_dict(), {"A": 5, "B": -2, "C": -3})
        self.assertEqual(t.loc["A", "forma"], "GG")

    def test_desempata_por_diferencia_y_despues_por_goles(self):
        equipos = ["Goles", "Diferencia", "Puntos", "Nada"]
        pts, dif, gf = (np.array([f], float) for f in ([40, 40, 41, 40], [5, 9, 0, 5], [60, 30, 10, 50]))
        t = resumir(pts, dif, gf, equipos, np.random.default_rng(0))
        self.assertEqual(list(t["pos_media"].sort_values().index), ["Puntos", "Diferencia", "Goles", "Nada"])


class DeLaBase(BaseTemporal):
    def test_secretaria_cuenta_en_la_tabla_y_no_en_el_modelo(self):
        def evento(id, gl, gv):
            lado = lambda l, equipo, goles: {"homeAway": l, "score": str(goles), "team": {"displayName": equipo}}
            return {"id": str(id), "date": "2026-05-01T20:00Z",
                    "competitions": [{"competitors": [lado("home", "Everton CD", gl), lado("away", "Unión La Calera", gv)],
                                      "status": {"type": {"completed": True}}}]}
        por_secretaria = next(iter(espn.SECRETARIA))
        db.guardar([espn.a_fila(evento(por_secretaria, 3, 0), 2026), espn.a_fila(evento(99, 1, 1), 2026)])
        self.assertEqual(cargar_partidos()["id"].tolist(), [-99])
        todos = cargar_partidos(con_secretaria=True)
        self.assertEqual(sorted(todos["id"]), sorted([-99, -por_secretaria]))
        self.assertEqual(estadisticas(todos)["pts"].to_dict(), {"Everton": 4, "U. La Calera": 1})

    def test_un_autogol_no_es_del_goleador(self):
        db.guardar([partido(-500, "2025-03-01T20:00Z", "Cobresal", "Palestino", 2, 0, temporada=2025)])
        gol = {"partido_id": -500, "minuto": 10, "minuto_texto": "10'", "penal": 0, "equipo": "Cobresal"}
        juega = {"partido_id": -500, "posicion": "F", "titular": 1}
        db.guardar_detalle(-500, [gol | {"orden": 1, "jugador_id": "1", "jugador": "Ana Uno", "autogol": 0},
                                  gol | {"orden": 2, "jugador_id": "2", "jugador": "Beto Dos", "autogol": 1}],
                           [juega | {"jugador_id": "1", "jugador": "Ana Uno", "equipo": "Cobresal"},
                            juega | {"jugador_id": "2", "jugador": "Beto Dos", "equipo": "Palestino"}], True, "2025-03-02T00:00:00+00:00")
        apariciones, por_equipo = cargar_detalle()
        self.assertEqual(apariciones.set_index("jugador")["goles"].to_dict(), {"Ana Uno": 1, "Beto Dos": 0})
        self.assertEqual(por_equipo.set_index("equipo")["gt"].to_dict(), {"Cobresal": 2, "Palestino": 0})


class PartidoRepetido(BaseTemporal):
    """ESPN a veces cancela un partido y lo publica de nuevo con otro número. En Primera un cruce se juega una vez de local y una de
    visita, así que el mismo cruce dos veces es el mismo partido."""
    T = TEMPORADA

    def guardar(self, *filas):
        db.guardar([(id, 265, self.T, fecha, None, estado, local, visita, gl, gv) for id, fecha, estado, local, visita, gl, gv in filas])

    def test_cuenta_una_vez(self):
        viejo, nuevo = "2099-03-01T20:00Z", "2099-04-01T20:00Z"
        self.guardar((-1, viejo, "NS", "Colo Colo", "Everton CD", None, None),
                     (-2, viejo, "NS", "Everton CD", "Colo Colo", None, None))
        self.assertEqual(len(partidos_pendientes(self.T)), 2)
        self.guardar((-9, nuevo, "NS", "Colo Colo", "Everton CD", None, None))   # el -1, con otro número
        self.assertEqual(sorted(zip(*(partidos_pendientes(self.T)[c] for c in ("local", "visita")))), [("Colo-Colo", "Everton"), ("Everton", "Colo-Colo")])
        p = exportar.pendientes_con_fecha(self.T)
        self.assertEqual(p[p["local"] == "Colo-Colo"]["fecha"].tolist(), ["2099-04-01"])   # manda el más nuevo
        self.guardar((-9, "2026-01-05T20:00Z", "FT", "Colo Colo", "Everton CD", 2, 0))
        self.assertEqual(list(partidos_pendientes(self.T)["local"]), ["Everton"])           # ya se jugó: el cancelado no queda por jugar


if __name__ == "__main__":
    unittest.main()
