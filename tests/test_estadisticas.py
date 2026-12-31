"""Pruebas de las estadísticas por partido y los planteles, con datos ficticios (sin red).

Uso:
    python tests/test_estadisticas.py
"""
import unittest
from datetime import datetime
from unittest import mock

import base_temporal   # primero: aparta la base de .env y agrega src/ a la ruta

import pandas as pd
import requests

import db
import estadisticas
import planteles
import proyeccion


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

    def test_amarilla_previa_del_expulsado(self):
        jugada = lambda equipo, id, tipo: {"type": {"text": tipo}, "team": {"id": equipo}, "participants": [{"athlete": {"id": id}}]}
        previas = lambda d: [f["previas"] for f in estadisticas.amarillas_previas(7, d, estadisticas.leer_detalle(7, d)[0])]
        d = detalle({"yellowCards": 1, "redCards": 1}, {"yellowCards": 2, "redCards": 1})
        d["keyEvents"] = [jugada("1", "2", "Yellow Card"), jugada("1", "3", "Yellow Card"), jugada("1", "3", "Red Card"),
                          jugada("2", "4", "Yellow Card"), jugada("2", "5", "Yellow Card"), jugada("2", "5", "Red Card")]
        self.assertEqual(previas(d), [1, 0])   # la del local falta en la cuenta del equipo; la de la visita ya está
        d["keyEvents"] = [jugada("1", "2", "Yellow Card"), jugada("1", "3", "Yellow Card"), jugada("1", "9", "Red Card")]
        self.assertEqual(previas(d), [0, 0])   # roja directa: lo que sobra no es de un expulsado
        del d["keyEvents"]
        self.assertEqual(previas(d), [None, None])
        self.assertEqual(previas(detalle({}, {})), [0, 0])   # sin jugadas, pero sin expulsados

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
        # Con menos de 11 jugadores no es un plantel: la respuesta llegó cortada.
        cortado = {"athletes": [self.ATLETA | {"id": str(k), "displayName": f"Otro {k}"} for k in range(10)]}
        cortada = lambda liga, resto="": cortado if resto else {"sports": [{"leagues": [{"teams": [{"team": {"id": "1", "displayName": "Everton CD"}}]}]}]}
        with mock.patch.object(planteles, "equipos_torneo", lambda: ["Everton"]), mock.patch.object(planteles, "pedir", cortada), \
                mock.patch.object(planteles.time, "sleep"):
            self.assertEqual(planteles.descargar(), 1)
        self.assertEqual(list(db.leer("SELECT jugador FROM planteles")["jugador"]), ["Juan Pérez"])

    def test_los_numeros_nuevos_de_espn_no_reemplazan_a_los_del_anio_anterior(self):
        db.reemplazar("planteles", planteles.a_filas("Limache", {"athletes": [self.fila_atleta("1", "7"), self.fila_atleta("2", None)]}, "Primera División",
                                                     "2026-12-30T00:00:00+00:00"), equipo="Limache")
        self.addCleanup(db.reemplazar, "planteles", [], equipo="Limache")
        for anio, esperado in ((planteles.ANTERIOR, [10, 5, 8]), (planteles.TEMPORADA, [7, None, None])):
            filas = planteles.a_filas("Limache", {"athletes": [self.fila_atleta("1", "10"), self.fila_atleta("2", "5"), self.fila_atleta("3", "8")]}, "Primera División", "")
            planteles.conservar_numeros(filas, anio)
            self.assertEqual([f["numero"] for f in filas], esperado)

    @staticmethod
    def fila_atleta(id, numero):
        return {"id": id, "displayName": "Uno Pérez", "jersey": numero}


HOY = datetime(2026, 12, 22)
WIKI = """== Jugadores ==
=== Plantilla 2025 ===
{{Jugador de fútbol|no=9|nat=CHI|pos=DEL|name=Viejo Nombre}}
{{Equipo de fútbol fin}}
=== Plantilla 2026 ===
{{Jugador de fútbol|no=1|nat=CHI|pos=POR|name=[[Ana Soto (futbolista)|Ana Soto]]|other={{edad|5|2|1999}}}}
{{Jugador de fútbol|no=|nat=ZZZ|pos=XX|name=Luz Vera|other={{edad|33|3|2007}}}}
{{Equipo de fútbol fin}}"""


def de_espn(id, nombre, numero=None, nacimiento="2000-01-01", **otros):
    return {"jugador": nombre, "jugador_id": str(id), "numero": numero, "puesto": "Medio", "nacimiento": nacimiento, "estatura": 1.8,
            "nacionalidad": "Chile"} | otros


def pase(jugador, sale, llega, estado="oficial", tipo="compra", fecha="2026-12-20"):
    return {"jugador": jugador, "puesto": "", "sale_de": sale, "llega_a": llega, "tipo": tipo, "estado": estado, "fecha": fecha}


def dato(campo, valor="", id="", jugador="", **otros):
    return {"equipo": "Everton", "jugador_id": id, "jugador": jugador, "campo": campo, "valor": valor, "fuente": "https://club.cl/x",
            "revisado": "2026-12-20", "nota": "", "linea": 2} | otros


class PlantelDeLaPagina(unittest.TestCase):
    TEMPORADA = pd.DataFrame({"jugador_id": ["1"], "jugador": ["Uno Pérez"], "equipo": ["Everton"], "pj": [12], "goles": [3]})

    def armar(self, espn_, wiki=(), movimientos=(), correcciones=(), en_primera=True):
        with mock.patch.object(planteles.fichajes, "buscar_jugador", lambda m, t: (None, False)):
            lista, avisos = planteles.armar_plantel("Everton", {"Everton": espn_}, list(wiki), list(movimientos), list(correcciones),
                                                    self.TEMPORADA, en_primera)
        return {j["jugador"]: j for j in lista}, avisos

    def test_wikipedia(self):
        ana, luz = planteles.leer_wiki(WIKI)   # solo la última plantilla
        self.assertEqual((ana["jugador"], ana["numero"], ana["nacimiento"]), ("Ana Soto", 1, "1999-02-05"))
        self.assertEqual([luz[c] for c in ("numero", "puesto", "nacimiento", "nacionalidad")], [None] * 4)   # 33 de marzo no existe
        self.assertEqual(planteles.leer_wiki("sin plantilla"), [])

    def test_fichajes_aplicados(self):
        t, avisos = self.armar([de_espn(1, "Uno Pérez"), de_espn(2, "Dos Díaz"), de_espn(3, "Tres Lara")], movimientos=[
            pase("Uno Pérez", "Everton", "Otro"), pase("Dos Díaz", "Everton", "Otro", "por confirmar"), pase("Nadie Conocido", "Everton", "Otro"),
            pase("Cuatro Rey", "Otro", "Everton"), pase("Cinco Sol", "Otro", "Everton", "por confirmar", "retorno")])
        self.assertEqual(set(t), {"Dos Díaz", "Tres Lara", "Cuatro Rey", "Cinco Sol"})   # el que se fue no aparece
        marcas = {n: planteles.fila_publica(j, HOY)[-1] for n, j in t.items()}
        self.assertEqual(marcas, {"Dos Díaz": "s", "Tres Lara": "", "Cuatro Rey": "np", "Cinco Sol": "vc"})
        self.assertEqual(len(avisos), 1)

    def test_movimientos_en_orden_de_fecha(self):
        vuelve = pase("Uno Pérez", "Otro", "Everton", tipo="retorno", fecha="2026-12-10")
        casos = {"vuelve y se va": ([pase("Uno Pérez", "Everton", "Tercero", tipo="libre")], None),
                 "vuelve y se va el mismo día": ([pase("Uno Pérez", "Everton", "Tercero", fecha="2026-12-10")], None),
                 "vuelve y su salida está por confirmar": ([pase("Uno Pérez", "Everton", "Tercero", "por confirmar")], "vsp"),
                 "vuelve y su salida por confirmar no tiene fecha": ([pase("Uno Pérez", "Everton", "", "por confirmar", fecha="")], "vsp"),
                 "se va a préstamo tras volver": ([pase("Uno Pérez", "Everton", "Tercero", tipo="préstamo")], None),
                 "vuelve, se va y lo fichan de nuevo": ([pase("Uno Pérez", "Everton", "Tercero"), pase("Uno Pérez", "Tercero", "Everton", fecha="2026-12-21")], "np")}
        for caso, (despues, marcas) in casos.items():
            for orden in ([vuelve, *despues], [*despues[::-1], vuelve]):   # el orden de las filas del archivo no importa
                with self.subTest(caso):
                    t, avisos = self.armar([de_espn(2, "Dos Díaz")], movimientos=orden)
                    self.assertEqual({n: planteles.fila_publica(j | {"primero": j["llega"] == "nuevo" or n == "Uno Pérez"}, HOY)[-1] for n, j in t.items()},
                                     {"Dos Díaz": ""} | ({"Uno Pérez": marcas} if marcas else {}))
                    self.assertEqual(avisos, [])

    def test_comparar_jugadores_ubica_a_quien_vuelve_de_un_prestamo(self):
        """Cada uno en un solo equipo: el que lo ficha, antes que el club al que vuelve."""
        filas = lambda e, *j: [x | {"equipo": e, "descargado": "2026-12-20"} for x in j]
        tablas = {"planteles": pd.DataFrame(filas("Everton", de_espn(1, "Uno Pérez")) + filas("Cobresal", de_espn(2, "Dos Díaz"))),
                  "plantillas_wiki": pd.DataFrame(columns=["equipo", "numero"])}
        vuelve = pase("Uno Pérez", "Everton", "Colo-Colo", tipo="retorno", fecha="2026-12-10")
        casos = {"vuelve": ([], "Colo-Colo"), "vuelve y se va": ([pase("Uno Pérez", "Colo-Colo", "Cobresal")], "Cobresal"),
                 "vuelve y su salida está por confirmar": ([pase("Uno Pérez", "Colo-Colo", "Cobresal", "por confirmar")], "Cobresal"),
                 "se va a préstamo tras volver": ([pase("Uno Pérez", "Colo-Colo", "Everton", tipo="préstamo")], "Everton"),
                 "se va fuera de Primera": ([pase("Uno Pérez", "Colo-Colo", "Otro")], None)}
        for caso, (despues, equipo) in casos.items():
            with self.subTest(caso), mock.patch.object(proyeccion, "leer", lambda q: next(t for n, t in tablas.items() if n in q)), \
                    mock.patch.multiple(planteles.fichajes, por_temporada=lambda t: self.TEMPORADA,
                                        cargar=lambda con_red: ([vuelve, *despues], [], ["Cobresal", "Colo-Colo", "Everton"])), \
                    mock.patch.object(planteles, "leer_correcciones", list):
                self.assertEqual(proyeccion.planteles_actuales().get("1", (None,))[0], equipo)

    def test_primero_los_que_jugaron(self):
        t, _ = self.armar([de_espn(1, "Uno Pérez"), de_espn(2, "Dos Díaz")])
        self.assertEqual([(j["pj"], j["goles"], j["primero"]) for j in t.values()], [(12, 3, True), (None, None, False)])
        t, _ = self.armar([de_espn(2, "Dos Díaz"), de_espn(3, "Tres Lara")], [planteles.leer_wiki(WIKI)[0] | {"jugador": "Dos Díaz"}], en_primera=False)
        self.assertEqual([j["primero"] for j in t.values()], [True, False])   # el que sube: los de su plantilla de Wikipedia

    def test_numeros_repetidos(self):
        filas = [de_espn(1, "Uno Pérez", 7), de_espn(2, "Dos Díaz", 7), de_espn(3, "Tres Lara", 8)]
        self.assertEqual([j["numero"] for j in self.armar(filas)[0].values()], [None, None, 8])
        arreglo = [dato("numero", "7", "2")]
        self.assertEqual([j["numero"] for j in self.armar(filas, correcciones=arreglo)[0].values()], [None, 7, 8])

    def test_los_numeros_son_todos_del_mismo_anio(self):
        """Los del año anterior, solo de los que siguen; con uno confirmado para el torneo que viene, solo los confirmados."""
        filas = [de_espn(1, "Uno Pérez", 7), de_espn(2, "Dos Díaz", 9), de_espn(3, "Tres Lara", 11), de_espn(4, "Cuatro Paz")]
        pases = [pase("Seis Rey", "Otro", "Everton"), pase("Dos Díaz", "Otro", "Everton", tipo="retorno"), pase("Tres Lara", "Otro", "Everton")]
        numeros = lambda *c, espn_=filas: (lambda t: ({n: j["numero"] for n, j in t.items() if j["numero"] is not None}, planteles.anio_numeros(list(t.values()))))(
            self.armar(espn_, movimientos=pases, correcciones=c)[0])
        self.assertEqual(numeros(), ({"Uno Pérez": 7}, planteles.ANTERIOR))   # ni el que vuelve ni los refuerzos, aunque ESPN ya los traiga
        self.assertEqual(numeros(dato("camiseta", "10", "2")), ({"Dos Díaz": 10}, planteles.TEMPORADA))
        self.assertEqual(numeros(dato("camiseta", "7", "1"), dato("camiseta", "19", jugador="Seis Rey")), ({"Uno Pérez": 7, "Seis Rey": 19}, planteles.TEMPORADA))
        self.assertEqual(numeros(dato("camiseta", "5", "99")), ({"Uno Pérez": 7}, planteles.ANTERIOR))   # el confirmado ya no está
        self.assertEqual(numeros(espn_=filas[3:]), ({}, None))

    def test_completar_solo_lo_que_falta(self):
        c = [dato("nacimiento", "1999-05-05", "1"), dato("estatura", "1.75", "1"), dato("nacimiento", "2001-02-03", jugador="Dos Rey"),
             dato("nacionalidad", "Perú", jugador="Dos Rey"), dato("nacionalidad", "Perú", jugador="Otro Rey")]
        t, avisos = self.armar([de_espn(1, "Uno Pérez", estatura=None)], movimientos=[pase("Dos Rey", "Otro", "Everton")], correcciones=c)
        self.assertEqual((t["Uno Pérez"]["nacimiento"], t["Uno Pérez"]["estatura"]), ("2000-01-01", 1.75))   # lo de ESPN no cambia
        self.assertEqual([t["Dos Rey"][x] for x in planteles.DATOS], ["2001-02-03", None, "Perú", None])
        self.assertEqual(len(avisos), 1)   # Otro Rey no está: sin id se une solo por el nombre completo

    def test_revisar_el_archivo(self):
        revisar = lambda *filas: planteles.revisar_correcciones([dato(**{"jugador": "Uno Pérez"} | f) for f in filas], ["Everton"], HOY)
        self.assertEqual(revisar({"campo": "nacimiento", "valor": "2008-12-22"}, {"campo": "estatura", "valor": "1.78"}, {"campo": "nacionalidad", "valor": "Chile"},
                                 {"campo": "puesto", "valor": "Medio"}, {"campo": "camiseta", "valor": "10"}, {"campo": "quitar", "id": "3"}), [])
        menor, = revisar({"campo": "nacimiento", "valor": "2008-12-23"})
        self.assertIn("es menor de 18", menor)
        self.assertNotIn("2008", menor)   # el error no repite la fecha
        for mala in ({"campo": "nacimiento", "valor": "5/5/1999"}, {"campo": "estatura", "valor": "178"}, {"campo": "nacionalidad", "valor": "Chilena"},
                     {"campo": "puesto", "valor": "Lateral"}, {"campo": "camiseta", "valor": "0"}, {"campo": "peso", "valor": "80"}, {"campo": "quitar"},
                     {"campo": "puesto", "valor": "Medio", "equipo": "Otro"}, {"campo": "puesto", "valor": "Medio", "fuente": ""},
                     {"campo": "puesto", "valor": "Medio", "fuente": "https://www.transfermarkt.es/x"}, {"campo": "puesto", "valor": "Medio", "fuente": "https://x.com/a/status/1"},
                     {"campo": "puesto", "valor": "Medio", "revisado": "2026-12-23"}):
            with self.subTest(mala):
                self.assertEqual(len(revisar(mala)), 1)
        self.assertEqual(len(revisar({"campo": "puesto", "valor": "Medio"}, {"campo": "puesto", "valor": "Defensa"})), 1)   # repetido

    def test_el_archivo_del_proyecto(self):
        filas = planteles.leer_correcciones()
        self.assertEqual(planteles.revisar_correcciones(filas, sorted({c["equipo"] for c in filas})), [])
        self.assertLessEqual({c["equipo"] for c in filas}, set(planteles.fichajes.NOMBRES.values()))

    def test_nacimientos_distintos_quedan_sin_dato(self):
        w = {"jugador": "Uno Pérez", "numero": 5, "puesto": "Defensa", "nacimiento": "2007-03-03", "nacionalidad": "Chile"}
        j = self.armar([de_espn(1, "Uno Pérez")], [w])[0]["Uno Pérez"]
        self.assertEqual((j["nacimiento"], j["numero"], j["puesto"]), (None, None, "Medio"))   # Wikipedia solo completa lo que falta, y nunca el número
        j = self.armar([de_espn(1, "Uno Pérez", nacimiento=None)], [w])[0]["Uno Pérez"]
        self.assertEqual(j["nacimiento"], "2007-03-03")

    def test_quitar_y_homonimo(self):
        c = [dato("quitar", id="2"), dato("homonimo", "Defensa", "3", "Tres Lara")]
        t, _ = self.armar([de_espn(1, "Uno Pérez"), de_espn(2, "Dos Díaz"), de_espn(3, "Tres Lara")], correcciones=c)
        self.assertEqual(set(t), {"Uno Pérez", "Tres Lara"})
        self.assertEqual([t["Tres Lara"][x] for x in ("nacimiento", "estatura", "nacionalidad")], [None] * 3)
        self.assertEqual(t["Tres Lara"]["puesto"], "Defensa")   # el del arreglo, no el que trae ESPN
        t, _ = self.armar([de_espn(3, "Tres Lara")], correcciones=[*c[1:], dato("nacimiento", "1998-01-02", "3")])
        self.assertEqual([t["Tres Lara"][x] for x in ("nacimiento", "estatura")], ["1998-01-02", None])   # el comprobado sí

    def test_menores_y_sin_edad_no_llevan_datos_personales(self):
        publica = lambda nacimiento: planteles.fila_publica(self.armar([de_espn(1, "Uno Pérez", 7, nacimiento)])[0]["Uno Pérez"], HOY)[3:6]
        self.assertEqual(publica("2008-12-22"), ["2008-12-22", 1.8, "Chile"])   # cumple 18 hoy
        self.assertEqual(publica("2008-12-23"), [17, None, None])
        self.assertEqual(publica(None), [None, None, None])


class EstadisticasDeLaPagina(unittest.TestCase):
    def test_por_equipo_cuenta_solo_partidos_con_los_dos_datos(self):
        fila = lambda partido, equipo, lado, v: {"partido_id": partido, "equipo": equipo, "lado": lado, **dict.fromkeys(estadisticas.METRICAS, v)}
        t = estadisticas.por_equipo(pd.DataFrame([fila(1, "A", "local", 4), fila(1, "B", "visita", 0), fila(2, "A", "local", 9), fila(2, "B", "visita", None),
                                                  fila(3, "B", "local", 2), fila(3, "A", "visita", 1)]))
        self.assertEqual(t["A"]["corners"], [1, 4.0, 0.0, 1, 1.0, 2.0])   # el 0 es un dato; el partido 2, sin dato del rival, no cuenta
        self.assertEqual(t["B"]["corners"], [1, 2.0, 1.0, 1, 0.0, 4.0])

    def test_arqueros(self):
        def filas(id, n, tapadas, recibidos, deducida=0):
            return [{"jugador_id": id, "jugador": id, "equipo": "A", "tapadas": tapadas, "recibidos": recibidos, "deducida": deducida}] * n
        t = estadisticas.arqueros(pd.DataFrame(filas("muchas", 10, 6, 4) + filas("mejor", 9, 3, 1) + filas("mejor", 1, 3, 1, 1) + filas("pocos", 9, 5, 0)
                                               + filas("pocos", 1, None, 0)))
        self.assertEqual([(f["jugador"], f["pj"], f["tapadas"], f["atajado"], f["deducidas"]) for f in t],
                         [("mejor", 10, 30, 0.75, 3), ("muchas", 10, 60, 0.6, 0)])   # 9 partidos con dato no alcanzan

    def test_arbitros(self):
        a = pd.DataFrame([{"temporada": 2025, "arbitro": "X", "amarillas": 4, "rojas": 0}] * 14 + [{"temporada": 2026, "arbitro": "X", "amarillas": 7, "rojas": 1.5}]
                         + [{"temporada": 2026, "arbitro": "Y", "amarillas": 9, "rojas": 0}] * 14 + [{"temporada": 2026, "arbitro": "Y", "amarillas": None, "rojas": 0}])
        self.assertEqual(estadisticas.arbitros(a), [{"arbitro": "X", "pj": 15, "amarillas": 4.2, "rojas": 0.1, "ultimo": 2026}])

    def test_publico_cero_no_baja_el_promedio(self):
        p = pd.DataFrame({"equipo": ["A", "A", "A", "A", "B"], "publico": [1000, 3000, 0, None, 0]})
        self.assertEqual(estadisticas.publico_local(p), {"A": [2, 2000]})


if __name__ == "__main__":
    unittest.main(verbosity=2)
