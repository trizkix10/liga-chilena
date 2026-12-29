"""Lo que hace el proyecto cuando ESPN responde mal: vacía, a medias, con un equipo desconocido o sin todos los
goles. En una base temporal y sin red.

Uso:
    python tests/test_espn.py
"""
import unittest
from datetime import datetime, timezone
from unittest import mock

from base_temporal import BaseTemporal

import requests

import db
import espn
import estadisticas
import planteles


def evento(n: int, jugado: bool = True, local: str = "Colo Colo", visita: str = "Everton CD") -> dict:
    """Un partido como lo trae ESPN, en enero de 2031."""
    lado = lambda l, equipo, goles: {"homeAway": l, "score": goles, "team": {"displayName": equipo}}
    return {"id": str(9000 + n), "date": f"2031-01-{n + 1:02d}T20:00Z", "season": {"year": 2031},
            "competitions": [{"competitors": [lado("home", local, "2"), lado("away", visita, "1")], "status": {"type": {"completed": jugado}}}]}


class CantidadDePartidos(BaseTemporal):
    def descargar(self, eventos: list[dict]) -> None:
        with mock.patch.object(espn, "pedir_mes", lambda año, mes: eventos if (año, mes) == (2031, 1) else []), \
             mock.patch.object(espn.time, "sleep"), mock.patch("builtins.print"):
            espn.descargar(2031)

    def guardados(self) -> list[tuple]:
        return list(db.leer("SELECT id, estado, gl, gv FROM partidos ORDER BY id").itertuples(index=False, name=None))

    def test_vacia_o_a_medias_no_cambia_nada(self):
        self.descargar([])   # un torneo que todavía no se publica no es un error
        self.assertEqual(self.guardados(), [])
        self.descargar([evento(n) for n in range(20)])
        antes = self.guardados()
        self.assertEqual(len(antes), 20)
        for caso, eventos in (("vacía", []), ("a medias", [evento(n) for n in range(17)]),
                              ("todos por jugar", [evento(n, jugado=False) for n in range(20)])):
            with self.subTest(caso=caso), self.assertRaises(espn.MuyPocos):
                self.descargar(eventos)
            self.assertEqual(self.guardados(), antes)
        self.descargar([evento(n) for n in range(18)] + [evento(25, jugado=False)])   # una diferencia chica es normal
        self.assertEqual(len(self.guardados()), 21)

    def test_un_equipo_desconocido_no_se_guarda(self):
        """ESPN cambió un nombre o puso a otro equipo: con él, el torneo tendría 17 equipos y uno sin historia."""
        antes = self.guardados()
        for local, visita in (("Everton Viña Nuevo", "Colo Colo"), ("Colo Colo", "TBD")):
            with self.subTest(local=local, visita=visita), self.assertRaisesRegex(espn.EquipoDesconocido, "src/nombres.py"):
                self.descargar([evento(n) for n in range(20)] + [evento(26, jugado=False, local=local, visita=visita)])
            self.assertEqual(self.guardados(), antes)



class Rechazo(BaseTemporal):
    """ESPN no quiere atender (401, 403, 429): una sola petición, nada guardado y un código que la automática reconoce."""
    def con_respuesta(self, codigo: int, orden):
        pedidos, r = [], requests.Response()
        r.status_code = codigo
        with mock.patch.object(espn.SESION, "get", lambda *a, **k: pedidos.append(a) or r), mock.patch.object(espn.time, "sleep"), \
             mock.patch.object(planteles, "equipos_torneo", lambda: ["Colo-Colo", "Everton"]), mock.patch("builtins.print"):
            try:
                orden()
            except (espn.Rechazo, requests.RequestException) as e:
                return len(pedidos), e
        return len(pedidos), None

    def test_no_insiste(self):
        db.guardar([(-80, 265, 2031, "2031-05-01T20:00Z", None, "FT", "Colo Colo", "Everton CD", 2, 0),
                    (-81, 265, 2031, "2031-05-02T20:00Z", None, "FT", "Everton CD", "Colo Colo", 2, 0)])
        db.guardar_filas("enlaces_espn", [{"partido_id": i, "evento_id": -i, "fecha_espn": "2031-05-01T20:00Z"} for i in (-80, -81)])
        for codigo in (401, 403, 429):
            for nombre, orden in (("partidos", lambda: espn.descargar(2031)), ("goles", lambda: espn.descargar_goles(2031)),
                                  ("estadísticas", lambda: estadisticas.descargar(2031)), ("planteles", planteles.descargar)):
                with self.subTest(codigo=codigo, parte=nombre):
                    pedidos, error = self.con_respuesta(codigo, orden)
                    self.assertEqual((pedidos, type(error)), (1, espn.Rechazo))
        self.assertEqual(self.con_respuesta(500, lambda: espn.pedir_mes(2031, 1))[0], 2)   # otro error: prueba día por día, como antes

    def test_codigos_de_salida(self):
        for error, codigo in ((espn.Rechazo("x"), 6), (requests.ConnectionError(), 7), (requests.Timeout(), 7)):
            with self.subTest(error=error), mock.patch("builtins.print"), self.assertRaises(SystemExit) as e:
                espn.error_conexion(error)
            self.assertEqual(e.exception.code, codigo)


class PasadoDiciembre(BaseTemporal):
    def test_un_postergado_a_enero_queda_en_su_torneo(self):
        tarde = {**evento(27), "id": "9900", "date": "2032-01-15T20:00Z"}
        with mock.patch.object(espn, "pedir_mes", lambda año, mes: {(2031, 1): [evento(1)], (2032, 1): [tarde]}.get((año, mes), [])), \
             mock.patch.object(espn.time, "sleep"), mock.patch("builtins.print"):
            espn.descargar(2031)
        self.assertEqual(db.leer("SELECT temporada FROM partidos WHERE id = -9900")["temporada"].tolist(), [2031])


class GolesAMedias(BaseTemporal):
    """A los pocos minutos de terminar, ESPN puede traer el marcador final y todavía no todos los goles."""
    def pedidos(self, hoy: str, goles: int) -> list[int]:
        """Corre la descarga de goles en `hoy`; ESPN trae `goles` de los 2 de Colo-Colo. Devuelve los partidos que pidió."""
        gol = {"scoringPlay": True, "team": {"id": "1"}, "participants": [{"athlete": {"id": "7", "displayName": "Ana Uno"}}], "clock": {"displayValue": "10'"}}
        datos = {"header": {"competitions": [{"competitors": [{"id": "1", "team": {"displayName": "Colo Colo"}}, {"id": "2", "team": {"displayName": "Everton CD"}}],
                                             "details": [gol] * goles}]}}
        pedidos = []
        def get(url, params, timeout):
            pedidos.append(params["event"])
            return mock.Mock(json=lambda: datos)
        ahora = mock.Mock(wraps=datetime, now=lambda tz=None: datetime.fromisoformat(hoy).replace(tzinfo=timezone.utc))
        with mock.patch.object(espn.SESION, "get", get), mock.patch.object(espn, "datetime", ahora), mock.patch.object(espn.time, "sleep"), mock.patch("builtins.print"):
            self.a_medias = espn.descargar_goles(2031)
        return pedidos

    def test_se_piden_de_nuevo_por_unos_dias(self):
        db.guardar([(-50, 265, 2031, "2031-05-01T20:00Z", None, "FT", "Colo Colo", "Everton CD", 2, 0)])
        self.assertEqual(self.pedidos("2031-05-01T22:10:00", 1), [50])
        self.assertEqual(self.a_medias, [])   # recién jugado: es normal
        self.assertEqual(self.pedidos("2031-05-04T13:00:00", 1), [50])
        self.assertEqual(len(self.a_medias), 1)   # van tres días: hay que mirarlo
        self.assertEqual(self.pedidos("2031-05-05T13:00:00", 2), [50])   # la corrida siguiente lo completa
        self.assertEqual(self.a_medias, [])
        self.assertEqual(len(db.leer("SELECT * FROM goles WHERE partido_id = -50")), 2)
        self.assertEqual(self.pedidos("2031-05-06T13:00:00", 2), [])     # ya cuadra: no se pide más

    def test_despues_de_dos_semanas_queda_como_esta(self):
        db.guardar([(-60, 265, 2032, "2032-05-01T20:00Z", None, "FT", "Colo Colo", "Everton CD", 2, 0)])
        with mock.patch.object(espn, "leer", lambda sql, **k: db.leer(sql, **{**k, "t": 2032})):
            self.assertEqual(self.pedidos("2032-05-01T22:10:00", 1), [60])
            self.assertEqual(self.pedidos("2032-06-01T13:00:00", 1), [])

    def test_un_resultado_que_cambia_despues_se_avisa(self):
        """Los goles ya sumaban el marcador y semanas después ESPN trae otro: por un error suyo o porque lo cambió el Tribunal.
        Hay que avisar en cada corrida hasta que alguien lo resuelva, y no perder los goles que ya estaban."""
        def partido(estado, gl, gv):
            db.guardar([(-70, 265, 2033, "2033-05-01T20:00Z", None, estado, "Colo Colo", "Everton CD", gl, gv)])
        with mock.patch.object(espn, "leer", lambda sql, **k: db.leer(sql, **{**k, "t": 2033})):
            partido("FT", 2, 0)
            self.assertEqual(self.pedidos("2033-05-04T13:00:00", 2), [70])
            self.assertEqual(self.a_medias, [])
            for estado, gl, gv in (("FT", 0, 3), ("NS", None, None)):
                partido(estado, gl, gv)
                for hoy in ("2033-06-20T13:00:00", "2033-06-21T13:00:00"):
                    with self.subTest(estado=estado, hoy=hoy):
                        self.pedidos(hoy, 2)
                        self.assertEqual(len(self.a_medias), 1)
                        self.assertEqual(len(db.leer("SELECT * FROM goles WHERE partido_id = -70")), 2)
            partido("AWD", 0, 3)   # agregado a SECRETARIA
            self.assertEqual(self.pedidos("2033-06-22T13:00:00", 2), [])
            self.assertEqual(self.a_medias, [])
            partido("FT", 1, 0)    # ESPN corrigió el marcador y también los goles
            self.assertEqual(self.pedidos("2033-06-23T13:00:00", 1), [70])
            self.assertEqual(self.a_medias, [])
            self.assertEqual(len(db.leer("SELECT * FROM goles WHERE partido_id = -70")), 1)


if __name__ == "__main__":
    unittest.main()
