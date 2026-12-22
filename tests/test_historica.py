"""Prueba del importador de 2017–2021 con datos ficticios (sin red ni base).

Uso:
    python tests/test_historica.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import pandas as pd

import historica

FASES = pd.DataFrame([("l20", "2020-campeonato", "league"), ("p20", "2020-campeonato", "promotion_relegation"),
                      ("c21", "2021-copa-chile", "cup"), ("l22", "2022-campeonato", "league")],
                     columns=["stage_id", "tournament_id", "phase"])
CLUBES = pd.DataFrame([("coq", "Coquimbo"), ("tem", "Green Cross T."), ("udc", "Universidad de Concepción"),
                       ("uc", "Universidad Católica")], columns=["club_id", "name"])


def partido(id, fase, local, visita, fecha="2020-03-01", adjudicado=0):
    return (id, fase, local, visita, 1, 2, 5.0, adjudicado, fecha)


class Historica(unittest.TestCase):
    def test_solo_liga_2017_2021(self):
        partidos = pd.DataFrame([
            partido("a1", "l20", "coq", "tem", "2021-02-10"),   # la temporada 2020 terminó en 2021
            partido("a2", "l20", "udc", "uc", None),            # el único sin fecha en la fuente
            partido("a3", "l20", "tem", "coq", adjudicado=1),
            partido("a4", "p20", "tem", "coq"),
            partido("a5", "c21", "tem", "coq"),
            partido("a6", "l22", "tem", "coq"),
        ], columns=["match_id", "stage_id", "home_club_id", "away_club_id", "home_goals", "away_goals", "round", "awarded", "match_date"])
        filas = historica.a_filas(partidos, FASES, CLUBES)
        self.assertEqual([(f[2], f[3][:10], f[6], f[7]) for f in filas], [
            (2020, "2021-02-10", "Coquimbo Unido", "Deportes Temuco"),
            (2020, "2021-02-14", "U. de Concepción", "U. Católica"),
        ])
        self.assertTrue(all(f[0] >= historica.ID_BASE for f in filas))
        self.assertEqual(filas[0][8:], (1, 2))


if __name__ == "__main__":
    unittest.main(verbosity=2)
