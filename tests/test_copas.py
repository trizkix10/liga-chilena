"""Pruebas de las copas 2026 y el camino a Primera: la lectura de Wikipedia y el archivo que usa la página.

Uso:
    python tests/test_copas.py
"""
import json
import unittest

import base_temporal   # noqa: F401  (primero: aparta la base de .env y agrega src/ a la ruta)

import copas

PAGINA = """
{{Partido
|fecha        = {{fecha|23|9|2026}}, 20:30
|local        = [[Club de Deportes Unión La Calera|Unión La Calera]] [[Archivo:rojo.svg|18px|border]]
|resultado    = 1:1 {{sin negrita|(0:0)}}
|visita       = [[Archivo:azul.png|18px]] [[Club Deportivo Universidad Católica (fútbol)|Universidad Católica]]
|estadio      = [[Estadio Nicolás Chahuán|Nicolás Chahuán]]
}}
{{Partido
|fecha        = {{fecha|26|9|2026}}, 17:30
|local        = [[Club Deportivo Universidad Católica (fútbol)|Universidad Católica]]
|resultado    = 0:0
|visita       = [[Club de Deportes Unión La Calera|Unión La Calera]]
|resultado penalti = 2:4
}}
"""


class Lectura(unittest.TestCase):
    def setUp(self):
        self.partidos = copas.leer_partidos(PAGINA, "Octavos de final")

    def test_penales_aparte_del_marcador(self):
        ida, vuelta = self.partidos
        self.assertEqual((ida["local"], ida["gl"], ida["gv"], ida["penales"]), ("U. La Calera", 1, 1, None))
        self.assertEqual((vuelta["gl"], vuelta["gv"], vuelta["penales"]), (0, 0, [2, 4]))

    def test_llave(self):
        (llave,) = copas.llaves(self.partidos)
        self.assertEqual((llave["equipos"], llave["global"], llave["penales"], llave["pasa"]),
                         (["U. Católica", "U. La Calera"], [1, 1], [2, 4], "U. La Calera"))

    def test_espn_distinto(self):
        def evento(gl, gv):
            lados = [{"homeAway": h, "score": str(g), "team": {"displayName": n}}
                     for h, g, n in (("home", gl, "Unión La Calera"), ("away", gv, "Universidad Católica"))]
            return {"competitions": [{"competitors": lados, "status": {"type": {"completed": True}}}]}
        self.assertEqual(copas.comparar_espn(self.partidos[:1], [evento(1, 1)]), [])
        self.assertEqual(len(copas.comparar_espn(self.partidos[:1], [evento(2, 1)])), 1)


class Archivo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.datos = json.loads(copas.RUTA.read_text(encoding="utf-8").split("window.COPAS = ")[1].rstrip(";\n"))

    def test_finales(self):
        def final(clave):
            ll = self.datos[clave][-1]
            return ll["equipos"], ll["global"], ll["penales"], ll["pasa"], ll["partidos"][-1]["fecha"]
        self.assertEqual(final("copa_chile"), (["Colo-Colo", "U. de Chile"], [1, 1], [2, 3], "U. de Chile", "2026-12-13"))
        self.assertEqual(final("supercopa"), (["U. Católica", "Coquimbo Unido"], [0, 0], [7, 8], "Coquimbo Unido", "2026-01-25"))
        self.assertEqual(final("libertadores"), (["U. Católica", "Everton"], [1, 3], None, "Everton", "2026-12-14"))

    def test_cada_ganador_sigue_en_la_ronda_siguiente(self):
        for clave in ("copa_chile", "supercopa"):
            rondas = {}
            for ll in self.datos[clave]:
                rondas.setdefault(ll["etapa"], []).append(ll)
            rondas = list(rondas.values())
            for antes, despues in zip(rondas, rondas[1:]):
                self.assertEqual({ll["pasa"] for ll in antes}, {e for ll in despues for e in ll["equipos"]})

    def test_camino(self):
        # Fase regular según la tabla oficial de Primera B 2026.
        esperado = {"Cobreloa": (16, 9, 5, 55, 30, 57), "San Luis": (16, 9, 5, 45, 30, 57)}
        for c in self.datos["camino"]:
            r = c["resumen"]
            self.assertEqual((r["g"], r["e"], r["p"], r["gf"], r["gc"], r["pts"]), esperado[c["equipo"]])
        san_luis = next(c for c in self.datos["camino"] if c["equipo"] == "San Luis")
        final = [(p["local"], p["gl"], p["gv"]) for p in san_luis["partidos"][-2:]]
        self.assertEqual(final, [("Antofagasta", 1, 2), ("San Luis", 0, 0)])


if __name__ == "__main__":
    unittest.main()
