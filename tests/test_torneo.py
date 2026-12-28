"""Pruebas del paso de un torneo al siguiente con partidos ficticios: lo que recibe la página en cada momento.

Uso:
    python tests/test_torneo.py
"""
import contextlib
import io
import itertools
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from base_temporal import BaseTemporal   # primero: aparta la base de .env y agrega src/ a la ruta

import numpy as np
import pandas as pd
from sqlalchemy import text

import db
import exportar
import goleadores
import simulacion
import torneo
from modelo import ModeloDixonColes, cargar_partidos, modelo_vigente

AHORA = datetime.now(timezone.utc)
SIGUEN = ["Audax Italiano", "Cobresal", "Colo-Colo", "Coquimbo Unido", "Deportes Concepción", "Everton", "Huachipato",
          "La Serena", "Limache", "O'Higgins", "Palestino", "U. Católica", "U. de Chile", "Ñublense"]
BAJAN, SUBEN = ["U. La Calera", "U. de Concepción"], ["Cobreloa", "San Luis"]
T, ANTES = torneo.TEMPORADA, torneo.ANTERIOR


def partido(id, dias, local, visita, goles=None, temporada=T):
    """Partido a `dias` de hoy (negativo = pasado); con `goles`, ya terminado."""
    gl, gv = goles or (None, None)
    return (-id, 265, temporada, (AHORA + timedelta(days=dias)).strftime("%Y-%m-%dT%H:%MZ"), None,
            "FT" if goles else "NS", local, visita, gl, gv)


def fechas(equipos):
    """Todos contra todos, ida y vuelta: 30 fechas de 8 partidos."""
    orden, ida = list(equipos), []
    for _ in range(len(orden) - 1):
        ida.append([(orden[k], orden[-1 - k]) for k in range(len(orden) // 2)])
        orden = [orden[0], orden[-1], *orden[1:-1]]
    return ida + [[(v, l) for l, v in f] for f in ida]


FIXTURE = [(k, l, v) for k, f in enumerate(fechas(SIGUEN + SUBEN)) for l, v in f]


def fixture(jugados=0, desde=7, publicados=240):
    """Fixture de T: una fecha por semana, la primera a `desde` días de hoy, con los primeros `jugados` terminados."""
    return [partido(9000 + i, desde + 7 * k, l, v, (1 + i % 2, i % 2) if i < jugados else None)
            for i, (k, l, v) in enumerate(FIXTURE[:publicados])]


def construir():
    with contextlib.redirect_stdout(io.StringIO()):   # avisa que no hay goles descargados
        return exportar.construir()


class ConHistoria(BaseTemporal):
    """Base con dos torneos terminados: el último, con los que siguen y los que bajaron (los dos últimos de la tabla)."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        rng, filas = np.random.default_rng(0), []
        for temporada, hace in ((ANTES - 1, 700), (ANTES, 330)):
            for l, v in itertools.permutations(SIGUEN + BAJAN, 2):
                lam = [0.4 if e in BAJAN else 1.5 for e in (l, v)]
                filas.append(partido(len(filas) + 1, len(filas) % 240 - hace, l, v, tuple(int(g) for g in rng.poisson(lam)), temporada))
        db.guardar(filas)


class SinFixture(ConHistoria):
    def test_proyeccion_y_tabla_final(self):
        d = construir()
        p = d["proyeccion"]
        self.assertEqual((d["temporada"], d["temporada_tabla"]), (T, ANTES))
        self.assertEqual((p["bajan"], p["suben"]), (BAJAN, SUBEN))
        self.assertIn("3 de 8", p["nota"])
        self.assertEqual({f["equipo"] for f in p["tabla"]}, {*SIGUEN, *SUBEN})
        self.assertEqual(set(d["fuerzas"]), {*SIGUEN, *SUBEN})                       # Cobreloa y San Luis no están en la base
        self.assertEqual({f["equipo"] for f in d["tabla"]}, {*SIGUEN, *BAJAN})
        self.assertEqual({f["equipo"] for f in d["tabla"] if f["desciende"]}, set(BAJAN))
        self.assertEqual((d["pendientes"], d["goleadores"], len(d["resultados"])), ([], None, 24))

    def test_cambia_quien_baja_por_secretaria(self):
        """Baja Cobresal y se salva U. La Calera: se edita solo DESCIENDEN y cambia todo, aunque la tabla sea la misma."""
        antes = construir()
        with mock.patch.object(torneo, "DESCIENDEN", ["Cobresal", "U. de Concepción"]):
            d = construir()
        self.assertEqual(d["proyeccion"]["bajan"], ["Cobresal", "U. de Concepción"])
        for equipos in ({f["equipo"] for f in d["proyeccion"]["tabla"]}, set(d["fuerzas"])):
            self.assertIn("U. La Calera", equipos)
            self.assertNotIn("Cobresal", equipos)
            self.assertEqual(len(equipos), 16)
        self.assertEqual({f["equipo"] for f in d["tabla"] if f["desciende"]}, {"Cobresal", "U. de Concepción"})
        self.assertEqual([(f["equipo"], f["pts"]) for f in d["tabla"]], [(f["equipo"], f["pts"]) for f in antes["tabla"]])

    def test_nombres_mal_escritos(self):
        for campo, valor in (("DESCIENDEN", ["Cobreloa", "U. de Concepción"]), ("DESCIENDEN", ["Cobresal", "Cobresal"]),
                             ("ASCIENDEN", ["Cobresal", "San Luis"]), ("ASCIENDEN", ["Cobreloa", "San Luis", "Rangers"])):
            with self.subTest(campo=campo, valor=valor), mock.patch.object(torneo, campo, valor), self.assertRaises(ValueError):
                torneo.confirmados()

    def test_un_ascendido_por_definir(self):
        with mock.patch.object(torneo, "ASCIENDEN", ["Cobreloa"]):
            self.assertEqual(torneo.ascendidos(), ["Cobreloa", "Ascendido 2"])
            self.assertEqual(len(torneo.equipos_torneo()), 16)


NOMBRES = ["Aldo", "Bruno", "Ciro", "Darío", "Elías", "Fabio", "Gino", "Hugo"]


class MismoOrden(ConHistoria):
    """La página no puede cambiar porque la base devuelva las mismas filas en otro orden (PostgreSQL lo hace después de
    cada actualización) ni porque pase el tiempo."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        db.guardar(fixture(jugados=100, desde=-100))
        for i, (_, l, v) in enumerate(FIXTURE[:100]):
            # Un gol por partido y jugador: muchos goleadores empatados en todo.
            p, marcan = -(9000 + i), [(e, k) for e, n in ((l, 1 + i % 2), (v, i % 2)) for k in range(n)]
            quien = lambda e, k: {"partido_id": p, "jugador_id": f"{e}{k}", "jugador": f"{NOMBRES[k]} Soto", "equipo": e}
            db.guardar_detalle(p, [quien(e, k) | {"orden": o, "minuto": 10, "minuto_texto": "10'", "penal": 0, "autogol": 0}
                                   for o, (e, k) in enumerate(marcan, 1)],
                               [quien(e, k) | {"posicion": "F", "titular": 1} for e in (l, v) for k in range(8)], True, "2027-01-01")

    def desordenar(self, semilla):
        for tabla in ("partidos", "goles", "apariciones", "detalle_partidos"):
            filas = db.leer(f"SELECT * FROM {tabla}").sample(frac=1, random_state=semilla)
            with db.motor().begin() as con:
                con.execute(text(f"DELETE FROM {tabla}"))
                filas.to_sql(tabla, con, if_exists="append", index=False)
        self.assertFalse(db.leer("SELECT * FROM partidos")["id"].is_monotonic_decreasing)

    def test_filas_en_otro_orden(self):
        antes = construir()
        self.assertLess(len({f["fecha"] for f in antes["resultados"]}), len(antes["resultados"]))   # hay partidos a la misma hora
        self.assertGreater(len(antes["goleadores"]["tabla"]), 16)
        for semilla in (1, 2):
            self.desordenar(semilla)
            despues = construir()
            for bloque in antes:
                with self.subTest(semilla=semilla, bloque=bloque):
                    self.assertEqual(antes[bloque], despues[bloque])

    def test_mismos_partidos_un_mes_despues(self):
        antes = construir()["goleadores"]
        with mock.patch.object(goleadores, "pd", wraps=pd) as reloj:
            reloj.Timestamp.now.return_value = pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=30)
            self.assertEqual(construir()["goleadores"], antes)


class ConFixture(ConHistoria):
    def revisar(self, jugados, faltan=0):
        d = construir()
        self.assertIsNone(d["proyeccion"])
        self.assertEqual(d["temporada_tabla"], T)
        self.assertEqual({f["equipo"] for f in d["tabla"]}, {*SIGUEN, *SUBEN})       # también los que no han debutado
        self.assertEqual(set(d["fuerzas"]), {*SIGUEN, *SUBEN})
        self.assertEqual(sum(f["pj"] for f in d["tabla"]), 2 * jugados)
        self.assertEqual((len(d["resultados"]), len(d["pendientes"])), (min(jugados, 24), 240 - faltan - jugados))
        self.assertEqual(d["sin_programar"], faltan)
        self.assertAlmostEqual(sum(f["campeon"] for f in d["tabla"]), 1, places=6)
        self.assertAlmostEqual(sum(f["desciende"] for f in d["tabla"]), torneo.DESCENSOS, places=6)
        self.assertEqual(torneo.avisos(), [])
        return d

    def test_1_sin_jugar(self):
        db.guardar(fixture())
        self.revisar(0)

    def test_2_primera_fecha_a_medias(self):
        db.guardar(fixture(jugados=5, desde=-1))
        d = self.revisar(5)
        self.assertEqual(sum(f["pj"] == 0 for f in d["tabla"]), 6)

    def test_3_en_curso(self):
        db.guardar(fixture(jugados=96, desde=-80))
        self.revisar(96)

    def test_4_equipo_que_no_esta_en_torneo_py(self):
        db.guardar(fixture())
        with mock.patch.object(torneo, "DESCIENDEN", ["Cobresal", "U. de Concepción"]):   # el fixture trae a Cobresal
            self.assertIn("Cobresal", torneo.equipos_torneo())
            self.assertIn("Solo en el fixture: Cobresal", torneo.avisos()[0])
            self.assertIn("Solo en el fixture: Cobresal", "".join(exportar.por_revisar()))

    def test_5_goles_descargados_pero_ninguno_del_torneo(self):
        db.guardar(fixture())
        id = int(db.leer("SELECT MIN(id) AS id FROM partidos WHERE temporada = :t", t=ANTES)["id"].iloc[0])
        p = db.leer("SELECT local FROM partidos WHERE id = :i", i=id)["local"].iloc[0]
        jugador = {"partido_id": id, "jugador_id": "1", "jugador": "Ada Ficticia", "equipo": p}
        db.guardar_detalle(id, [{**jugador, "orden": 1, "minuto": 3, "minuto_texto": "3'", "penal": 0, "autogol": 0}],
                           [{**jugador, "posicion": "F", "titular": 1}], True, AHORA.isoformat())
        self.assertEqual(construir()["goleadores"]["tabla"], [])


class FixturePorPartes(ConHistoria):
    def test_solo_la_primera_fecha(self):
        """ESPN publica 6 partidos: los otros 234 se simulan igual y los 4 equipos que faltan salen de torneo.py."""
        db.guardar(fixture(publicados=6))
        ConFixture.revisar(self, 0, faltan=234)
        self.assertEqual(simulacion.simular(T, 100).attrs["pendientes"], 240)


class AscendidoConHistoriaAntigua(ConHistoria):
    """San Luis jugó en Primera hace nueve años (y ganaba); Cobreloa no está en la base. Los partidos antiguos casi no
    pesan, así que los dos tienen que partir con casi la misma fuerza: la de los 4 más débiles del torneo anterior."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        db.guardar([partido(5000 + 2 * i + de_local, i - 3300, *(("San Luis", r, (3, 1)) if de_local else (r, "San Luis", (1, 1))), ANTES - 9)
                    for i, r in enumerate(SIGUEN) for de_local in (0, 1)])

    def fuerza(self, modelo, equipo):
        return np.array(modelo._fuerza(equipo, None))

    def test_1_parten_casi_iguales(self):
        m, sin_corregir = modelo_vigente(), ModeloDixonColes().entrenar(cargar_partidos())
        self.assertIn("San Luis", sin_corregir.att)
        self.assertNotIn("Cobreloa", sin_corregir.att)
        np.testing.assert_allclose(self.fuerza(m, "San Luis"), self.fuerza(m, "Cobreloa"), atol=0.02)
        a, b = (m.probabilidades(e, "Colo-Colo") for e in SUBEN)
        np.testing.assert_allclose(a, b, atol=0.005)
        a, b = (sin_corregir.probabilidades(e, "Colo-Colo") for e in SUBEN)
        self.assertGreater(np.abs(a - b).max(), 0.05)   # acercándolo a 0, San Luis partía como un equipo promedio

    def test_2_la_pagina_y_la_api_dicen_lo_mismo(self):
        import api
        api.recargar()
        d = construir()
        f = d["fuerzas"]
        self.assertAlmostEqual(f["San Luis"]["a"], f["Cobreloa"]["a"], delta=0.02)
        self.assertAlmostEqual(f["San Luis"]["d"], f["Cobreloa"]["d"], delta=0.02)
        for c in d["control"]:
            r = api.predecir(c["local"], c["visita"])
            np.testing.assert_allclose([r.p_local, r.p_empate, r.p_visita], c["p"], atol=1e-4)

    def test_3_siguen_casi_iguales_tras_debutar(self):
        """El mismo resultado para los dos en su debut: el ridge los acerca al mismo lugar, antes y después."""
        antes = modelo_vigente()
        db.guardar([partido(9500, -1, "San Luis", "Everton", (1, 1)), partido(9501, -1, "Cobreloa", "Palestino", (1, 1))])
        m = modelo_vigente()
        self.assertTrue({"San Luis", "Cobreloa"} <= set(m.att))
        np.testing.assert_allclose(self.fuerza(m, "San Luis"), self.fuerza(m, "Cobreloa"), atol=0.05)
        for e in SUBEN:
            np.testing.assert_allclose(self.fuerza(m, e), self.fuerza(antes, e), atol=0.12)   # un partido mueve poco


if __name__ == "__main__":
    unittest.main(verbosity=2)
