"""La política de seguridad de la página calza con sus scripts: si no, el navegador no los ejecuta."""
import unittest

import base_temporal   # noqa: F401  (agrega src/ a la ruta)

import politica


class Politica(unittest.TestCase):
    def test_calza_con_los_scripts_de_la_pagina(self):
        for ruta in politica.PAGINAS:
            html = ruta.read_text(encoding="utf-8")
            self.assertEqual(html, politica.aplicar(html), f"{ruta.name}: corre python src/politica.py")

    def test_cambiar_un_script_cambia_la_huella(self):
        html = politica.PAGINAS[0].read_text(encoding="utf-8")
        self.assertNotEqual(politica.politica(html), politica.politica(html.replace("<script>", "<script> ", 1)))


if __name__ == "__main__":
    unittest.main()
