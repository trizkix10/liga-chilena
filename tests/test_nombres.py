"""Pruebas de los nombres de jugadores: las tildes corregidas no tocan identificadores ni juntan jugadores."""
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from nombres import COMPLETOS, CON_TILDE, clave_jugador, unificar_jugadores  # noqa: E402


class ConTilde(unittest.TestCase):
    def test_solo_cambia_el_nombre(self):
        ident = next(i for i, n in CON_TILDE.items() if n == "Agustín Arce")
        antes = pd.DataFrame({"jugador_id": [ident, ident, "1"], "jugador": ["Agustin Arce", "Agustin Arce", "Agustin Arce"],
                              "equipo": ["U. de Chile", "U. de Chile", "Everton"]})
        despues = unificar_jugadores(antes)
        self.assertEqual(list(despues["jugador_id"]), list(antes["jugador_id"]))
        # El homónimo de otro equipo tiene otro identificador: queda como venía.
        self.assertEqual(list(despues["jugador"]), ["Agustín Arce", "Agustín Arce", "Agustin Arce"])

    def test_cada_correccion_agrega_una_tilde(self):
        for ident, nombre in CON_TILDE.items():
            self.assertTrue(ident.isdigit())
            self.assertNotEqual(nombre.lower(), clave_jugador(nombre))

    def test_completa_los_nombres_a_medias(self):
        antes = pd.DataFrame({"jugador_id": ["199042", "7"], "jugador": ["César", "César"], "equipo": ["Limache", "Everton"]})
        self.assertEqual(list(unificar_jugadores(antes)["jugador"]), ["César Dutra", "César"])
        self.assertFalse(set(COMPLETOS) & set(CON_TILDE))

    def test_dos_personas_con_el_mismo_id(self):
        antes = pd.DataFrame({"jugador_id": ["222007"] * 3, "jugador": ["Mario Sandoval"] * 3,
                              "equipo": ["Audax Italiano", "Deportes Concepción", "Limache"]})
        self.assertEqual(list(unificar_jugadores(antes)["jugador_id"]), ["222007-audax", "222007", "222007"])


if __name__ == "__main__":
    unittest.main()
