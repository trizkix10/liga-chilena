"""Una respuesta vacía o a medias de ESPN no reemplaza los partidos guardados. En una base temporal y sin red.

Uso:
    python tests/test_espn.py
"""
import unittest
from unittest import mock

from base_temporal import BaseTemporal

import db
import espn


def evento(n: int, jugado: bool = True) -> dict:
    """Un partido como lo trae ESPN, en enero de 2031."""
    lado = lambda l, equipo, goles: {"homeAway": l, "score": goles, "team": {"displayName": equipo}}
    return {"id": str(9000 + n), "date": f"2031-01-{n + 1:02d}T20:00Z", "season": {"year": 2031},
            "competitions": [{"competitors": [lado("home", "Equipo A", "2"), lado("away", "Equipo B", "1")], "status": {"type": {"completed": jugado}}}]}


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


if __name__ == "__main__":
    unittest.main()
