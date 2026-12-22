"""Prueba de data/correcciones.csv y de que volver a descargar no devuelve la fecha mala.

Uso:
    python tests/test_correcciones.py
"""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import base_temporal   # primero: aparta la base de .env y agrega src/ a la ruta

import correcciones
import db

UCH_UC = 983750   # U. de Chile–U. Católica, 2023


class Correcciones(base_temporal.BaseTemporal):
    def fila(self, fecha, visita="Universidad Catolica"):
        return (UCH_UC, 265, 2023, fecha, "Regular Season - 12", "FT", "Universidad de Chile", visita, 3, 0)

    def fecha(self):
        return db.leer("SELECT fecha FROM partidos")["fecha"].iloc[0]

    def test_volver_a_descargar_no_devuelve_la_mala(self):
        for _ in range(2):
            db.guardar([self.fila("2023-04-30T16:00:00+00:00")])
            self.assertEqual(self.fecha(), "2023-06-28T22:00:00+00:00")

    def test_respeta_otra_fecha_y_otros_equipos(self):
        db.guardar([self.fila("2023-06-28T21:30:00+00:00")])   # la fuente ya la arregló, con otra hora
        self.assertEqual(self.fecha(), "2023-06-28T21:30:00+00:00")
        db.guardar([self.fila("2023-04-30T16:00:00+00:00", "Palestino")])
        self.assertEqual(self.fecha(), "2023-04-30T16:00:00+00:00")

    def test_archivo(self):
        """Cada fila cambia el día en Chile (si no, sería solo la zona horaria) y tiene dos fuentes distintas."""
        dia = lambda f: datetime.fromisoformat(f).astimezone(ZoneInfo("America/Santiago")).date()
        filas = correcciones.leer_csv()
        self.assertEqual(len(filas), 7)
        for c in filas.values():
            self.assertNotEqual(dia(c["fecha_mala"]), dia(c["fecha"]))
            self.assertTrue(c["fuente_1"].startswith("https://") and c["fuente_2"].startswith("https://") and c["fuente_1"] != c["fuente_2"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
