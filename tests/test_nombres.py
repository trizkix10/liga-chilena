"""Pruebas de los nombres de jugadores: las tildes corregidas no tocan identificadores ni juntan jugadores."""
import sys
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import nombres  # noqa: E402
from nombres import COMPLETOS, CON_TILDE, DE_PRENSA, DOS_PERSONAS, OTROS_NOMBRES, clave_jugador, persona, unificar_jugadores  # noqa: E402


def tabla(*filas) -> pd.DataFrame:
    return pd.DataFrame(filas, columns=["jugador_id", "jugador", "equipo", "temporada"])


class ConTilde(unittest.TestCase):
    def test_solo_cambia_el_nombre(self):
        ident = next(i for i, n in CON_TILDE.items() if n == "Agustín Arce")
        antes = pd.DataFrame({"jugador_id": [ident, ident, "1"], "jugador": ["Agustin Arce", "Agustin Arce", "Agustin Arce"],
                              "equipo": ["U. de Chile", "U. de Chile", "Everton"], "temporada": 2026})
        despues = unificar_jugadores(antes)
        self.assertEqual(list(despues["jugador_id"]), list(antes["jugador_id"]))
        # El homónimo de otro equipo tiene otro identificador: queda como venía.
        self.assertEqual(list(despues["jugador"]), ["Agustín Arce", "Agustín Arce", "Agustin Arce"])

    def test_cada_correccion_agrega_una_tilde(self):
        for ident, nombre in CON_TILDE.items():
            self.assertTrue(ident.isdigit())
            self.assertNotEqual(nombre.lower(), clave_jugador(nombre))

    def test_completa_los_nombres_a_medias(self):
        antes = pd.DataFrame({"jugador_id": ["199042", "7"], "jugador": ["César", "César"], "equipo": ["Limache", "Everton"],
                              "temporada": 2026})
        self.assertEqual(list(unificar_jugadores(antes)["jugador"]), ["César Dutra", "César"])
        self.assertFalse(set(COMPLETOS) & set(CON_TILDE))

    def test_nombre_de_la_prensa_sin_cambiar_el_numero(self):
        antes = tabla(("141825", "Marcelo Correa", "Colo-Colo", 2026), ("7", "Marcelo Correa", "Everton", 2026))
        despues = unificar_jugadores(antes)
        self.assertEqual(list(despues["jugador"]), ["Javier Correa", "Marcelo Correa"])
        self.assertEqual(list(despues["jugador_id"]), ["141825", "7"])
        self.assertEqual(set(OTROS_NOMBRES), set(DE_PRENSA))   # todos se encuentran también por el nombre de ESPN
        self.assertFalse(set(DE_PRENSA) & (set(COMPLETOS) | set(CON_TILDE)))

    def test_dos_nicolas_ferreyra_no_se_mezclan(self):
        antes = tabla(("310726", "Brian Nicolas Ferreyra", "U. La Calera", 2026), ("180904", "Nicolás Ferreyra", "U. La Calera", 2024))
        despues = unificar_jugadores(antes)
        self.assertEqual(list(despues["jugador"]), ["Nicolás Ferreyra"] * 2)
        self.assertEqual(list(despues["jugador_id"]), ["310726", "180904"])

    def test_dos_personas_con_el_mismo_id(self):
        antes = pd.DataFrame({"jugador_id": ["222007"] * 3, "jugador": ["Mario Sandoval"] * 3,
                              "equipo": ["Audax Italiano", "Deportes Concepción", "Limache"], "temporada": 2026})
        self.assertEqual(list(unificar_jugadores(antes)["jugador_id"]), ["222007-audax", "222007", "222007"])


class Identidad(unittest.TestCase):
    def ids(self, *filas):
        return list(unificar_jugadores(tabla(*filas))["jugador_id"])

    def test_dos_numeros_con_igual_nombre_y_equipo_no_se_juntan(self):
        # Luis Pavez Contreras y Luis Pavez Muñoz jugaron juntos en Unión Española.
        self.assertEqual(self.ids(("200885", "Luis Pavez", "Unión Española", 2022), ("185744", "Luis Pavez", "Unión Española", 2022)),
                         ["200885", "185744"])

    def test_dos_numeros_se_juntan_solo_con_la_lista_revisada(self):
        filas = ("1", "Juan Soto", "Everton", 2020), ("2", "Juan Soto", "Everton", 2021)
        self.assertEqual(self.ids(*filas), ["1", "2"])
        with mock.patch.dict(nombres.MISMA_PERSONA, {"2": "1"}):
            self.assertEqual(self.ids(*filas), ["1", "1"])

    def test_el_mismo_numero_sigue_al_cambiar_de_club(self):
        self.assertEqual(self.ids(("9", "Juan Soto", "Everton", 2020), ("9", "Juan Soto", "Cobresal", 2021)), ["9", "9"])

    def test_sin_numero_toma_el_unico_candidato_de_ese_equipo_y_anio(self):
        giani = ("5", "Justo Giani", "O'Higgins", 2023)
        self.assertEqual(self.ids(giani, (None, "J. Giani", "O'Higgins", 2023), (None, "JUSTO GIANI", "O'Higgins", 2023)), ["5", "5", "5"])
        for otro in ((None, "J. Giani", "O'Higgins", 2022), (None, "J. Giani", "Palestino", 2023)):   # otro año, otro equipo
            self.assertTrue(self.ids(giani, otro)[1].startswith("nombre:"))

    def test_sin_numero_y_con_dos_candidatos_no_se_adivina(self):
        r = self.ids(("5", "Justo Giani", "O'Higgins", 2023), ("6", "Jorge Giani", "O'Higgins", 2023), (None, "J. Giani", "O'Higgins", 2023))
        self.assertEqual(r[:2], ["5", "6"])
        self.assertTrue(r[2].startswith("nombre:"))

    def test_abreviado_con_numero_propio_lo_conserva(self):
        self.assertEqual(self.ids(("5", "Justo Giani", "O'Higgins", 2023), ("7", "J. Giani", "O'Higgins", 2023)), ["5", "7"])

    def test_homonimos_solo_en_sus_anios(self):
        self.assertEqual(persona("202487", "Cobresal", 2020), "202487-cobresal")
        self.assertEqual(persona("202487", "O'Higgins", 2020), "202487")
        self.assertEqual(persona("202487", "Cobresal", 2027), "202487")       # si el dueño del número llegara a Cobresal
        self.assertEqual(persona("222007", "Audax Italiano"), "222007-audax")
        self.assertEqual(persona("202487", "Cobresal"), "202487")
        self.assertEqual({n for n, _ in (k for k, h in DOS_PERSONAS.items() if h.por_confirmar)}, {"320535", "312416"})
        self.assertEqual(len({h.propio for h in DOS_PERSONAS.values()}), len(DOS_PERSONAS))


if __name__ == "__main__":
    unittest.main()
