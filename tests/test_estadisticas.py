"""Pruebas de las estadísticas por partido y los planteles, con datos ficticios (sin red).

Uso:
    python tests/test_estadisticas.py
"""
import unittest
from unittest import mock

import base_temporal   # primero: aparta la base de .env y agrega src/ a la ruta

import pandas as pd
import requests

import db
import estadisticas
import planteles


def evento(id, local, visita, gl, gv, fecha="2018-03-03T21:00Z", año=2018):
    equipo = lambda lado, nombre, goles: {"homeAway": lado, "score": str(goles), "team": {"displayName": nombre}}
    return {"id": str(id), "date": fecha, "season": {"year": año, "slug": "regular-season"}, "competitions": [{
        "status": {"type": {"completed": True}}, "competitors": [equipo("home", local, gl), equipo("away", visita, gv)]}]}


def jugador(id, puesto="G", titular=True, **stats):
    return {"athlete": {"id": str(id), "displayName": f"Jugador {id}"}, "starter": titular, "subbedIn": not titular,
            "position": {"abbreviation": puesto}, "stats": [{"name": k, "value": v} for k, v in stats.items()]}


def detalle(local: dict, visita: dict, de_local=(), de_visita=(), publico=0, arbitros=()):
    base = {"yellowCards": 1, "redCards": 0, "wonCorners": 4, "saves": 3, "totalShots": 9, "shotsOnTarget": 4,
            "foulsCommitted": 12, "possessionPct": "50"}
    equipo = lambda id, cambios: {"team": {"id": id}, "statistics": [
        {"name": k, "displayValue": str(v)} for k, v in {**base, **cambios}.items() if v is not None]}
    return {"header": {"competitions": [{"competitors": [{"homeAway": "home", "team": {"id": "1"}},
                                                         {"homeAway": "away", "team": {"id": "2"}}]}]},
            "boxscore": {"teams": [equipo("1", local), equipo("2", visita)]},
            "rosters": [{"team": {"id": "1"}, "roster": list(de_local)}, {"team": {"id": "2"}, "roster": list(de_visita)}],
            "gameInfo": {"attendance": publico, "officials": [{"fullName": n, "order": k} for k, n in enumerate(arbitros, 1)]}}


class Enlaces(unittest.TestCase):
    def emparejar(self, *eventos, gl=2, gv=1):
        p = pd.DataFrame([(7, 2018, "2018-03-03T12:00:00+00:00", "Colo-Colo", "Huachipato", gl, gv)],
                         columns=["id", "temporada", "fecha", "local", "visita", "gl", "gv"])
        return estadisticas.emparejar(p, list(eventos))

    def test_calza(self):
        # De noche en Chile ya es el día siguiente en UTC: sigue siendo la misma fecha.
        enlaces, avisos = self.emparejar(evento(50, "Colo Colo", "Huachipato", 2, 1, "2018-03-04T00:30Z"))
        self.assertEqual([(e["partido_id"], e["evento_id"]) for e in enlaces], [(7, 50)])
        self.assertEqual(avisos, [])

    def test_otra_fecha_se_enlaza_y_avisa(self):
        enlaces, avisos = self.emparejar(evento(50, "Colo Colo", "Huachipato", 2, 1, "2018-03-05T21:00Z"))
        self.assertEqual((len(enlaces), len(avisos)), (1, 1))

    def test_otro_marcador_localia_o_temporada_no_se_enlaza(self):
        for e in (evento(50, "Colo Colo", "Huachipato", 0, 3), evento(50, "Huachipato", "Colo Colo", 2, 1),
                  evento(50, "Colo Colo", "Huachipato", 2, 1, año=2019)):
            enlaces, avisos = self.emparejar(e)
            self.assertEqual((enlaces, len(avisos)), ([], 1))

    def test_perdido_por_secretaria(self):
        id = next(iter(estadisticas.EN_CANCHA))
        enlaces, avisos = self.emparejar(evento(id, "Colo Colo", "Huachipato", 0, 3))
        self.assertEqual((len(enlaces), len(avisos)), (1, 1))


class Detalle(unittest.TestCase):
    def test_equipos_y_faltantes(self):
        equipos, _ = estadisticas.leer_detalle(7, detalle({"wonCorners": 0}, {"saves": None, "possessionPct": "42.5"}))
        self.assertEqual([e["lado"] for e in equipos], ["local", "visita"])
        self.assertEqual((equipos[0]["corners"], equipos[1]["tapadas"], equipos[1]["posesion"]), (0, None, 42.5))

    def test_todo_en_cero_es_sin_dato(self):
        ceros = dict.fromkeys(estadisticas.CAMPOS, 0)
        self.assertEqual(estadisticas.leer_detalle(7, detalle(ceros, ceros)), ([], []))

    def test_un_equipo_sin_estadisticas_no_borra_al_otro(self):
        equipos, _ = estadisticas.leer_detalle(7, detalle(dict.fromkeys(estadisticas.CAMPOS), {}))
        self.assertEqual([e["lado"] for e in equipos], ["visita"])

    def test_tapadas_que_faltan(self):
        equipos, j = estadisticas.leer_detalle(7, detalle({"saves": 0}, {"saves": 0}, [jugador(1, saves=0)]))
        self.assertEqual([e["tapadas"] for e in equipos] + [j[0]["tapadas"]], [None] * 3)

    def test_menos_tiros_que_goles_es_sin_dato(self):
        d = detalle({"totalShots": 1}, {"totalShots": 0})
        for c in d["header"]["competitions"][0]["competitors"]:
            c["score"] = "2"
        self.assertEqual(estadisticas.leer_detalle(7, d), ([], []))

    def test_arqueros_y_tarjetas(self):
        equipos, j = estadisticas.leer_detalle(7, detalle(
            {"saves": 3}, {"saves": 5},
            [jugador(1, saves=3, goalsConceded=1), jugador(2, "D", yellowCards=1), jugador(3, "D", yellowCards=0)],
            [jugador(4, saves=0), jugador(5, "SUB", titular=False, saves=2)]))
        por_id = {x["jugador_id"]: x for x in j}
        self.assertEqual(sorted(por_id), ["1", "2", "4", "5"])
        self.assertEqual((por_id["1"]["tapadas"], por_id["1"]["deducida"], por_id["1"]["recibidos"]), (3, 0, 1))
        self.assertEqual((por_id["2"]["arquero"], por_id["2"]["tapadas"]), (0, None))
        self.assertIsNone(por_id["4"]["tapadas"])   # dos arqueros que no suman las 5 del equipo: no se sabe
        self.assertIsNone(por_id["5"]["tapadas"])

    def test_tarjetas_desde_las_jugadas_si_falta_la_planilla(self):
        jugada = lambda id, tipo: {"type": {"text": tipo}, "participants": [{"athlete": {"id": id}}]}
        d = detalle({}, {}, [jugador(2, "D"), jugador(3, "D")])
        d["keyEvents"] = [jugada("2", "Yellow Card"), jugada("3", "Yellow Card"), jugada("3", "Red Card")]
        _, j = estadisticas.leer_detalle(7, d)
        self.assertEqual([(x["jugador_id"], x["amarillas"], x["rojas"]) for x in j], [("2", 1, 0), ("3", 0, 1)])

    def test_un_solo_arquero_en_cero_toma_las_del_equipo(self):
        _, j = estadisticas.leer_detalle(7, detalle({"saves": 4}, {}, [jugador(1, saves=0)]))
        self.assertEqual((j[0]["tapadas"], j[0]["deducida"]), (4, 1))


class Descarga(base_temporal.BaseTemporal):
    def test_descarga_solo_lo_que_falta_y_no_toca_partidos(self):
        db.guardar([(-50, 265, 2026, "2026-03-03T21:00Z", None, "FT", "Colo Colo", "Huachipato", 2, 1),
                    (-51, 265, 2026, "2026-03-04T21:00Z", None, "FT", "Palestino", "Everton CD", 0, 0),
                    (-52, 265, 2026, "2026-12-30T21:00Z", None, "NS", "Palestino", "Colo Colo", None, None)])
        antes = db.leer("SELECT * FROM partidos ORDER BY id")
        estadisticas.enlazar(2026)
        pedidos = []

        def responder(url, params, timeout):
            pedidos.append(params["event"])
            if params["event"] == 51 and len(pedidos) < 3:
                raise requests.ConnectionError
            r = mock.Mock()
            r.json.return_value = detalle({}, {}, publico=0, arbitros=["Felipe González", "Cuarto Árbitro"])
            return r

        with mock.patch.object(estadisticas.espn.SESION, "get", responder), mock.patch.object(estadisticas.time, "sleep"):
            self.assertEqual(estadisticas.descargar(2026), 1)   # uno falla y no detiene al otro
            self.assertEqual(estadisticas.descargar(2026), 0)   # la segunda vez pide solo el que faltó
            self.assertEqual(estadisticas.descargar(2026), 0)
        self.assertEqual(pedidos, [50, 51, 51])
        self.assertEqual(len(db.leer("SELECT * FROM estadisticas_equipo")), 4)
        a = db.leer("SELECT * FROM arbitro_publico WHERE partido_id = -50").iloc[0]
        self.assertEqual((a["arbitro"], a["arbitro_fuente"]), ("Felipe González Alveal", "ESPN"))
        self.assertTrue(pd.isna(a["publico"]))   # el 0 de ESPN es "sin dato"
        pd.testing.assert_frame_equal(antes, db.leer("SELECT * FROM partidos ORDER BY id"))

    def test_sin_estadisticas_reciente_queda_pendiente(self):
        """En otra dirección ESPN tampoco las tiene (404): un partido de ayer se vuelve a pedir; uno antiguo, no."""
        ayer = (estadisticas.datetime.now(estadisticas.timezone.utc) - estadisticas.timedelta(days=1)).isoformat()
        db.guardar([(-60, 265, 2027, ayer, None, "FT", "Palestino", "Limache", 1, 0),
                    (-61, 265, 2027, "2026-01-30T21:00Z", None, "FT", "Limache", "Palestino", 1, 0)])
        estadisticas.enlazar(2027)

        def responder(url, params=None, timeout=None):
            return mock.Mock(status_code=200 if params else 404, json=lambda: detalle(*[dict.fromkeys(estadisticas.CAMPOS)] * 2))

        with mock.patch.object(estadisticas.espn.SESION, "get", responder), mock.patch.object(estadisticas.time, "sleep"):
            self.assertEqual(estadisticas.descargar(2027), 0)
        pendientes = db.leer("SELECT partido_id FROM enlaces_espn WHERE descargado IS NULL AND partido_id < -59")
        self.assertEqual(list(pendientes["partido_id"]), [-60])

    def test_arbitros_que_la_fuente_confunde(self):
        registro = {"cristian galaz": "Cristián Garay", "hector jona": "Héctor Jona"}
        self.assertEqual([estadisticas.arbitro(n, registro) for n in ("Cristian Galaz", "Hector Jona", "Nuevo Juez")],
                         ["Cristián Galaz", "Héctor Jona", "Nuevo Juez"])


class Planteles(base_temporal.BaseTemporal):
    ATLETA = {"id": "9", "displayName": "Juan Pérez", "jersey": "10", "position": {"abbreviation": "M"}, "height": 70.0,
              "dateOfBirth": "2009-10-14T07:00Z", "citizenship": "Brazil"}

    def test_filas(self):
        f, vacio = planteles.a_filas("Everton", {"athletes": [self.ATLETA, {"id": "8", "displayName": "X", "position": {}}]}, "Copa Chile", "hoy")
        self.assertEqual((f["numero"], f["puesto"], f["nacimiento"], f["estatura"], f["nacionalidad"]),
                         (10, "Medio", "2009-10-14", 1.78, "Brasil"))
        self.assertEqual([vacio[c] for c in ("numero", "puesto", "nacimiento", "estatura", "nacionalidad")], [None] * 5)

    def test_plantel_vacio_deja_el_anterior(self):
        db.reemplazar("planteles", planteles.a_filas("Everton", {"athletes": [self.ATLETA]}, "Primera División", "2026-01-01T00:00:00+00:00"),
                      equipo="Everton")
        respuesta = lambda liga, resto="": {"athletes": []} if resto else {"sports": [{"leagues": [{"teams": [
            {"team": {"id": "1", "displayName": "Everton CD"}}]}]}]}
        with mock.patch.object(planteles, "equipos_torneo", lambda: ["Everton"]), mock.patch.object(planteles, "pedir", respuesta), \
                mock.patch.object(planteles.time, "sleep"):
            self.assertEqual(planteles.descargar(), 1)
        self.assertEqual(list(db.leer("SELECT jugador FROM planteles")["jugador"]), ["Juan Pérez"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
