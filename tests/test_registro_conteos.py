"""Pruebas del registro de córners y amarillas con partidos ficticios, en una base temporal (nunca la de .env).

Uso:
    python tests/test_registro_conteos.py
    PRUEBA_DATABASE_URL=postgresql+psycopg://... python tests/test_registro_conteos.py   # una base VACÍA de prueba
"""
import os
import time
import unittest
from datetime import datetime, timedelta, timezone

from base_temporal import BaseTemporal   # primero: aparta la base de .env y agrega src/ a la ruta

import numpy as np
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

import conteos
import db
import exportar
import registro_conteos as rc

EQUIPOS = ["Colo-Colo", "Cobresal", "Everton", "Palestino", "Huachipato", "Limache"]
AHORA = datetime.now(timezone.utc)
FUTURO, EMPEZADO, POSTERGADO = -9001, -9002, -9003


def partido(id, fecha, local, visita, gl=None, gv=None, estado="NS", temporada=2027):
    return (id, 265, temporada, fecha.strftime("%Y-%m-%dT%H:%M:%SZ"), None, estado, local, visita, gl, gv)


def estadisticas(id, corners, amarillas=(2, 2), previas=(0, 0)):
    db.reemplazar("estadisticas_equipo", [{"partido_id": id, "lado": l, "corners": c, "amarillas": a, "tapadas": 3, "tiros_arco": 4}
                                          for l, c, a in zip(("local", "visita"), corners, amarillas)], partido_id=id)
    db.reemplazar("amarillas_previas", [{"partido_id": id, "lado": l, "previas": x} for l, x in zip(("local", "visita"), previas)], partido_id=id)


def filas(id, estadistica="corners"):
    r = rc.leer_registro()
    return r[(r["partido_id"] == id) & (r["estadistica"] == estadistica)]


def registrar():
    time.sleep(1.1)   # la hora se guarda en segundos
    return rc.registrar()


class Registro(BaseTemporal):
    url = os.environ.get("PRUEBA_DATABASE_URL")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        rng, historia, k = np.random.default_rng(0), [], 0
        for vuelta in range(3):
            for l in EQUIPOS:
                for v in EQUIPOS:
                    if l != v:
                        k += 1
                        historia.append((partido(-k, AHORA - timedelta(days=200 - k), l, v, 1, 0, "FT", 2026),
                                         (int(rng.poisson(6)), int(rng.poisson(4))), tuple(int(x) for x in rng.poisson(2, 2))))
        db.guardar([h[0] for h in historia])
        for p, corners, amarillas in historia:
            estadisticas(p[0], corners, amarillas)

    def test_1_futuro_empezado_y_postergado(self):
        db.guardar([
            partido(FUTURO, AHORA + timedelta(days=3), "Colo-Colo", "Cobresal"),
            partido(EMPEZADO, AHORA - timedelta(minutes=20), "Everton", "Palestino"),
            partido(POSTERGADO, AHORA - timedelta(days=2), "Limache", "San Luis", estado="PST"),
        ])
        self.assertEqual(registrar(), 2)              # córners y amarillas del único que no ha empezado
        f = filas(FUTURO).iloc[0]
        self.assertLess(f["hecha_en"], f["fecha_partido"])
        self.assertTrue(f["minimo_local"] < f["esperado_local"] < f["maximo_local"])
        self.assertGreater(f["esperado_local"], f["esperado_visita"])
        self.assertEqual(len(filas(FUTURO, "amarillas")), 1)
        self.assertEqual(len(filas(EMPEZADO)) + len(filas(POSTERGADO)), 0)
        self.assertEqual(registrar(), 0)              # nada cambió: no agrega filas
        db.guardar([partido(POSTERGADO, AHORA + timedelta(days=20), "Limache", "San Luis", estado="PST")])
        self.assertEqual(registrar(), 2)              # ya tiene fecha nueva; San Luis no tiene datos
        g = filas(POSTERGADO).iloc[0]
        self.assertEqual(g["liga_visita"], g["equipo_visita"])

    def test_2_datos_nuevos_agregan_otra_fila(self):
        antes = filas(FUTURO).iloc[0].to_dict()
        db.guardar([partido(-8001, AHORA - timedelta(hours=5), "Colo-Colo", "Limache", 1, 0, "FT")])
        self.assertEqual(registrar(), 0)              # jugado, pero todavía sin estadísticas
        estadisticas(-8001, (18, 1))
        self.assertGreater(registrar(), 0)
        f = filas(FUTURO)
        self.assertEqual(len(f), 2)
        self.assertEqual(f.iloc[0].to_dict(), antes)
        self.assertGreater(f.iloc[1]["esperado_local"], antes["esperado_local"])

    def test_3_no_se_modifica_ni_se_borra(self):
        antes = rc.leer_registro()
        for sql in ("UPDATE predicciones_conteos SET esperado_local = 1", "DELETE FROM predicciones_conteos"):
            with self.assertRaises(DBAPIError), db.motor().begin() as con:
                con.execute(text(sql))
        fila = antes.iloc[0].to_dict()
        guardar = lambda f: db.guardar_predicciones([f], rc.TABLA, db.COLUMNAS_CONTEO)
        guardar({**fila, "esperado_local": 99.0})                                  # misma clave: se ignora
        with self.assertRaises(DBAPIError):                                        # hecha después del inicio
            guardar({**fila, "hecha_en": "2099-01-01T00:00:00+00:00"})
        self.assertTrue(rc.leer_registro().equals(antes))

    def test_4_la_pagina_recibe_lo_registrado(self):
        k, f = exportar.corners(["Colo-Colo", "Cobresal", "San Luis"], [("Colo-Colo", "Cobresal")]), filas(FUTURO).iloc[-1]
        self.assertEqual(k["pocos"], ["San Luis"])
        self.assertEqual(k["control"][0]["esperados"], [f["esperado_local"], f["esperado_visita"]])
        self.assertEqual(k["control"][0]["rangos"], [(f["minimo_local"], f["maximo_local"]), (f["minimo_visita"], f["maximo_visita"])])
        self.assertEqual(k["registro"], {"evaluados": 0})
        self.assertNotIn("amarillas", str(k))

    def test_5_evalua_la_ultima_antes_del_inicio(self):
        primera, segunda = filas(FUTURO)["hecha_en"]
        estadisticas(FUTURO, (7, 2), amarillas=(1, 3), previas=(1, 0))
        # Si empezó después de las dos, vale la segunda; si se adelantó y empezó entre ambas, la primera.
        for inicio, esperada in ((AHORA + timedelta(days=3), segunda), (datetime.fromisoformat(segunda), primera)):
            db.guardar([partido(FUTURO, inicio, "Colo-Colo", "Cobresal", 2, 0, "FT")])
            r = rc.evaluables("corners")
            self.assertEqual((list(r["lado"]), list(r["y"]), set(r["hecha_en"])), (["local", "visita"], [7, 2], {esperada}))
        f, s = filas(FUTURO).iloc[0], rc.resumen("corners")
        self.assertAlmostEqual(s["error"]["modelo"], (abs(7 - f["esperado_local"]) + abs(2 - f["esperado_visita"])) / 2, places=3)
        self.assertEqual((s["evaluados"], s["casos"], s["ic"]), (1, 2, None))      # un solo partido: sin intervalo
        self.assertEqual(list(rc.evaluables("amarillas")["y"]), [2, 3])            # con la que ya tenía el expulsado
        self.assertEqual(rc.evaluables("corners", 2028).shape[0], 0)
        db.guardar([partido(FUTURO, AHORA + timedelta(days=3), "Colo-Colo", "Cobresal", 3, 0, "AWD")])
        self.assertEqual(rc.resumen("corners"), {"evaluados": 0})                  # por secretaría no se evalúa

    def test_6_csv(self):
        ruta, registro = self.carpeta / "predicciones_conteos.csv", rc.leer_registro()
        self.assertEqual(rc.exportar_csv(ruta), len(registro))
        original = ruta.read_text()
        lineas = original.splitlines()
        extra = lineas[1].replace(registro.iloc[0]["hecha_en"], "2026-01-01T00:00:00+00:00")   # solo está en el CSV
        ruta.write_text(original + extra + "\n")
        self.assertEqual(rc.exportar_csv(ruta), len(registro) + 1)
        self.assertEqual(set(ruta.read_text().splitlines()), {*lineas, extra})
        ruta.write_text(original.replace(f"{registro.iloc[0]['esperado_local']:.4f}", "99.0000", 1))
        with self.assertRaises(SystemExit):
            rc.exportar_csv(ruta)

    def test_7_regla_de_las_amarillas(self):
        s = {"ic": {"liga": [-0.02, -0.001], "equipo": [-0.02, -0.001]}}
        self.assertTrue(rc.gana(s))
        self.assertFalse(rc.gana({"ic": s["ic"] | {"equipo": [-0.02, 0.0]}}))
        self.assertFalse(rc.gana({"ic": None}) or rc.gana({"evaluados": 0}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
