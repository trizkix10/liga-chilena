"""Lectura de un partido de ESPN por jugador: minutos, goles y datos que faltan. Sin red y en una base temporal.

Uso:
    python tests/test_jugadores.py
"""
import unittest

from base_temporal import BaseTemporal

import jugadores
from db import guardar_filas, reemplazar


def jugador(ident, titular=True, entra=False, sale=False, jugadas=(), **stats):
    return {"athlete": {"id": ident, "displayName": f"Jugador {ident}"}, "starter": titular, "subbedIn": entra, "subbedOut": sale,
            "position": {"abbreviation": "F" if titular else "SUB"}, "plays": list(jugadas),
            "stats": [{"name": n, "value": v} for n, v in stats.items()]}


def cambio(entra, sale, minuto, equipo="L"):
    return {"type": {"type": "substitution"}, "clock": {"displayValue": minuto}, "team": {"id": equipo},
            "participants": [{"athlete": {"id": entra, "displayName": f"Jugador {entra}"}}, {"athlete": {"id": sale, "displayName": f"Jugador {sale}"}}]}


def gol(ident, equipo="L", **mas):
    return {"scoringPlay": True, "team": {"id": equipo}, "participants": [{"athlete": {"id": ident, "displayName": f"Jugador {ident}"}}], **mas}


def partido(local=(), visita=(), eventos=(), goles=()):
    return {"header": {"competitions": [{"competitors": [{"homeAway": "home", "team": {"id": "L"}}, {"homeAway": "away", "team": {"id": "V"}}],
                                         "details": list(goles)}]},
            "keyEvents": list(eventos), "rosters": [{"team": {"id": "L"}, "roster": list(local)}, {"team": {"id": "V"}, "roster": list(visita)}]}


class LeerPartido(unittest.TestCase):
    def leer(self, *args, aparte=None, **kw):
        return {(f["jugador_id"], f["lado"]): f for f in jugadores.leer_partido(1, partido(*args, **kw), aparte)}

    def test_minutos(self):
        roja = {"redCard": True, "clock": {"displayValue": "70'"}}
        f = self.leer([jugador("1"), jugador("2", sale=True), jugador("3", titular=False, entra=True), jugador("4", jugadas=[roja]),
                       jugador("5", titular=False)], eventos=[cambio("3", "2", "60'")])
        self.assertEqual({k[0]: v["minutos"] for k, v in f.items()}, {"1": 90, "2": 60, "3": 30, "4": 70})   # el 5 no entró

    def test_cambio_en_los_descuentos(self):
        f = self.leer([jugador("2", sale=True), jugador("3", titular=False, entra=True)], eventos=[cambio("3", "2", "90'+3'")])
        self.assertEqual((f["2", "local"]["minutos"], f["3", "local"]["minutos"]), (90, 0))

    def test_goles_sin_autogoles_ni_definicion(self):
        f = self.leer([jugador("1")], goles=[gol("1"), gol("1", penaltyKick=True), gol("1", ownGoal=True), gol("1", shootout=True)])
        self.assertEqual((f["1", "local"]["goles"], f["1", "local"]["penales"]), (2, 1))

    def test_sin_estadisticas_es_sin_dato_y_no_cero(self):
        f = self.leer([jugador("1"), jugador("2", totalShots=0.0, shotsOnTarget=0.0, goalAssists=0.0)])
        self.assertIsNone(f["1", "local"]["tiros_arco"])
        self.assertEqual(f["2", "local"]["tiros_arco"], 0)
        g = self.leer([jugador("1")], aparte={"1": {"tiros_arco": 3.0}})
        self.assertEqual((g["1", "local"]["tiros_arco"], g["1", "local"]["tiros"]), (3, None))

    def test_equipo_sin_alineacion(self):
        """De quien marcó en un equipo sin alineación se sabe el gol, pero no los minutos."""
        f = self.leer([jugador("1")], goles=[gol("8", "V")])
        self.assertEqual((f["8", "visita"]["goles"], f["8", "visita"]["minutos"], f["8", "visita"]["titular"]), (1, None, None))

    def test_un_numero_en_los_dos_equipos(self):
        self.assertEqual(set(self.leer([jugador("1")], [jugador("1")])), {("1", "local"), ("1", "visita")})


class Cargar(BaseTemporal):
    def test_identidad_y_edades(self):
        guardar_filas("partidos", [{"id": i, "liga": 265, "temporada": 2020, "fecha": f"2020-0{i}-01T20:00:00+00:00", "ronda": "", "estado": e,
                                    "local": "O'Higgins", "visita": "Cobresal", "gl": 1, "gv": 0} for i, e in ((1, "FT"), (2, "FT"), (3, "AWD"))])
        base = {"titular": 1, "posicion": "F", "minutos": 90, "goles": 0, "penales": 0, "asistencias": 0, "tiros": 0, "tiros_arco": 0}
        for p in (1, 2, 3):
            reemplazar("jugadores_partido", [{"partido_id": p, "jugador_id": i, "lado": lado, "jugador": n, **base} for i, lado, n in
                                             (("202487", "local", "Facundo Castro"), ("202487", "visita", "Facundo Castro"),
                                              ("50", "local", "Niño Imposible"), ("51", "local", "Adulto"))], partido_id=p)
        guardar_filas("fichas_jugador", [{"jugador_id": i, "nacimiento": n, "puesto": "F"} for i, n in
                                         (("202487", "1996-02-28"), ("50", "2010-01-01"), ("51", "1995-01-01"))])
        d = jugadores.cargar()
        self.assertEqual(set(d["partido_id"]), {1, 2})   # el resuelto por secretaría no entra
        self.assertEqual(set(d.loc[d["equipo"] == "Cobresal", "jugador_id"]), {"202487-cobresal"})
        self.assertEqual(d.groupby("partido_id")["jugador_id"].nunique().tolist(), [4, 4])
        con_edad = set(d.loc[d["nacimiento"].notna(), "jugador_id"])
        self.assertEqual(con_edad, {"51"})   # 10 años es imposible y el número compartido no se sabe de quién es


if __name__ == "__main__":
    unittest.main()
