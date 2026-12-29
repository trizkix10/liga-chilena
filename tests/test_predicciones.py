"""Pruebas del registro de predicciones con partidos ficticios, en una base temporal (nunca la de .env).

Uso:
    python tests/test_predicciones.py
    PRUEBA_DATABASE_URL=postgresql+psycopg://... python tests/test_predicciones.py   # una base VACÍA de prueba
"""
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from base_temporal import BaseTemporal   # primero: aparta la base de .env y agrega src/ a la ruta

import numpy as np
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

import db
import espn
import predicciones as pr
import torneo

EQUIPOS = ["Colo-Colo", "Cobresal", "Everton", "Palestino", "Huachipato", "Limache"]
AHORA = datetime.now(timezone.utc)
FUTURO, EMPEZADO, POSTERGADO, SIN_FECHA = -9001, -9002, -9003, -9004


def partido(id, fecha, local, visita, gl=None, gv=None, estado="NS", temporada=2027):
    return (id, 265, temporada, fecha.strftime("%Y-%m-%dT%H:%MZ"), None, estado, local, visita, gl, gv)


def filas(id):
    r = pr.leer_registro()
    return r[r["partido_id"] == id]


def registrar():
    time.sleep(1.1)   # la hora se guarda en segundos
    return pr.registrar()


class Registro(BaseTemporal):
    url = os.environ.get("PRUEBA_DATABASE_URL")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.enterClassContext(mock.patch.multiple(torneo, DESCIENDEN=[], ASCIENDEN=[]))   # nadie baja ni sube
        rng, historia, k = np.random.default_rng(0), [], 0
        for vuelta in range(4):
            for l in EQUIPOS:
                for v in EQUIPOS:
                    if l != v:
                        k += 1
                        historia.append(partido(-k, AHORA - timedelta(days=200 - k), l, v,
                                                int(rng.poisson(1.5)), int(rng.poisson(1.1)), "FT", 2026))
        db.guardar(historia)

    def test_1_futuro_empezado_y_postergado(self):
        db.guardar([
            partido(FUTURO, AHORA + timedelta(days=3), "Colo-Colo", "Cobresal"),
            partido(EMPEZADO, AHORA - timedelta(minutes=20), "Everton", "Palestino"),
            partido(POSTERGADO, AHORA + timedelta(days=1), "Huachipato", "Limache"),
            partido(SIN_FECHA, AHORA - timedelta(days=2), "Limache", "Everton", estado="PST"),
        ])
        self.assertEqual(registrar(), 2)
        f = filas(FUTURO).iloc[0]
        self.assertAlmostEqual(f["p_local"] + f["p_empate"] + f["p_visita"], 1, places=3)
        self.assertLess(f["hecha_en"], f["fecha_partido"])
        self.assertEqual(f["temporada"], 2027)
        self.assertEqual(len(filas(EMPEZADO)), 0)     # ya empezó
        self.assertEqual(len(filas(SIN_FECHA)), 0)    # postergado, con la fecha vieja y sin una nueva
        self.assertEqual(registrar(), 0)              # nada cambió: no agrega filas

    def test_2_postergado_con_fecha_nueva(self):
        db.guardar([partido(POSTERGADO, AHORA + timedelta(days=30), "Huachipato", "Limache")])
        self.assertEqual(registrar(), 1)
        self.assertEqual(len(filas(POSTERGADO)), 2)   # la primera sigue ahí
        self.assertEqual(filas(POSTERGADO)["fecha_partido"].nunique(), 2)

    def test_3_prediccion_que_cambia(self):
        antes = filas(FUTURO).iloc[0].to_dict()
        db.guardar([partido(-8001, AHORA - timedelta(hours=5), "Colo-Colo", "Limache", 7, 0, "FT")])
        registrar()
        f = filas(FUTURO)
        self.assertEqual(len(f), 2)
        self.assertEqual(f.iloc[0].to_dict(), antes)
        self.assertGreater(f.iloc[1]["p_local"], antes["p_local"])

    def test_4_no_se_modifica_ni_se_borra(self):
        antes = pr.leer_registro()
        for sql in ("UPDATE predicciones SET p_local = 1", "DELETE FROM predicciones"):
            with self.assertRaises(DBAPIError), db.motor().begin() as con:
                con.execute(text(sql))
        fila = antes.iloc[0].to_dict()
        db.guardar_predicciones([{**fila, "p_local": 0.99}])                       # mismo partido y hora: se ignora
        with self.assertRaises(DBAPIError):                                        # hecha después del inicio
            db.guardar_predicciones([{**fila, "hecha_en": "2099-01-01T00:00:00+00:00"}])
        self.assertTrue(pr.leer_registro().equals(antes))

    def test_5_evalua_la_ultima_antes_del_inicio(self):
        self.assertEqual(pr.resumen()["evaluados"], 0)
        primera, segunda = (pr.pd.Timestamp(h) for h in filas(FUTURO)["hecha_en"])
        # Termina 2-0. Si empezó después de las dos, vale la segunda; si se adelantó y empezó entre ambas, la primera.
        for inicio, esperada in ((AHORA + timedelta(days=3), segunda), (segunda, primera)):
            fecha = inicio.strftime("%Y-%m-%dT%H:%M:%SZ")
            db.guardar([partido(FUTURO, AHORA, "Colo-Colo", "Cobresal", 2, 0, "FT")[:3] + (fecha, None, "FT", "Colo-Colo", "Cobresal", 2, 0)])
            d = pr.evaluables()
            self.assertEqual(len(d), 1)
            self.assertEqual(d.iloc[0]["hecha"], esperada)
        r = pr.resumen()
        self.assertAlmostEqual(r["modelo"]["log_loss"], -np.log(filas(FUTURO).iloc[0]["p_local"]), places=3)
        self.assertIsNone(r["ic"])                    # un solo partido: sin intervalo
        # Por secretaría no se evalúa, igual que no entrena al modelo.
        db.guardar([partido(POSTERGADO, AHORA + timedelta(days=30), "Huachipato", "Limache", 3, 0, "AWD")])
        self.assertEqual(pr.resumen()["evaluados"], 1)

    def test_6_csv(self):
        ruta, registro = self.carpeta / "predicciones.csv", pr.leer_registro()
        self.assertEqual(pr.exportar_csv(ruta), len(registro))
        original = ruta.read_text()
        lineas = original.splitlines()
        # Una fila que solo está en el CSV (base nueva) se recupera en vez de borrarse.
        extra = lineas[1].replace(registro.iloc[0]["hecha_en"], "2026-01-01T00:00:00+00:00")
        ruta.write_text(original + extra + "\n")
        self.assertEqual(pr.exportar_csv(ruta), len(registro) + 1)
        self.assertEqual(set(ruta.read_text().splitlines()), {*lineas, extra})
        # Una fila alterada en el CSV detiene todo.
        ruta.write_text(original.replace(f"{registro.iloc[0]['p_local']:.4f}", "0.9999", 1))
        with self.assertRaises(SystemExit):
            pr.exportar_csv(ruta)

    def test_7_torneo_no_es_el_anio_de_hoy(self):
        db.guardar([partido(-9100, AHORA + timedelta(days=40), "Everton", "Cobresal", temporada=2027),
                    partido(-9101, AHORA + timedelta(days=300), "Everton", "Cobresal", temporada=2028)])
        self.assertEqual(db.torneo_en_curso(), 2027)
        self.assertEqual(espn.torneos_por_descargar(), [2027])
        for id in (-9100, -9101):                     # quedan sin jugar y con fecha pasada: no bloquean el siguiente
            db.guardar([partido(id, AHORA - timedelta(days=9), "Everton", "Cobresal", temporada=2027)])
        self.assertEqual(espn.torneos_por_descargar(), [2027, 2028])


class SeDuermeAntesDeGuardar(BaseTemporal):
    """La hora se anota al calcular. Si el Mac se duerme justo ahí, al despertar puede haber partidos empezados: esos no se guardan nunca."""
    PRONTO, DESPUES = -9011, -9012

    def test_solo_se_guarda_antes_del_inicio(self):
        db.guardar([partido(self.PRONTO, AHORA + timedelta(hours=1), "Colo-Colo", "Everton"),
                    partido(self.DESPUES, AHORA + timedelta(hours=9), "Cobresal", "Limache")])
        dormido, guardar = [timedelta()], db.guardar_predicciones
        reloj = mock.Mock(wraps=datetime, now=lambda tz=None: datetime.now(tz) + dormido[0])
        modelo = mock.Mock(probabilidades=lambda l, v: (0.5, 0.3, 0.2), goles_esperados=lambda l, v: (1.5, 1.0))

        def dormirse_y_guardar(*a, **k):
            dormido[0] = timedelta(hours=2)   # PRONTO empezó hace una hora
            return guardar(*a, **k)

        with mock.patch.object(db, "datetime", reloj), mock.patch.object(pr, "datetime", reloj), mock.patch("builtins.print"), \
             mock.patch.object(pr, "modelo_vigente", lambda: modelo), mock.patch.object(pr, "guardar_predicciones", dormirse_y_guardar):
            with self.assertRaises(db.Atrasada):
                pr.registrar()
            self.assertEqual(len(pr.leer_registro()), 0)   # nada a medias
            dormido[0] = timedelta()
            self.assertEqual(db.registrar_a_tiempo(pr.registrar), 1)   # las calcula de nuevo, con la hora nueva
        r = pr.leer_registro()
        self.assertEqual(list(r["partido_id"]), [self.DESPUES])
        self.assertGreater(datetime.fromisoformat(r["hecha_en"][0]), AHORA + timedelta(hours=1, minutes=59))


if __name__ == "__main__":
    unittest.main(verbosity=2)
