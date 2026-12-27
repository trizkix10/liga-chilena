"""Copiar el link de una ficha en WebKit, el motor de Safari: queda en el portapapeles y se ve el aviso.

Playwright no está en requirements.txt; sin él, esta prueba se salta. Para correrla:
    pip install playwright && playwright install webkit
    python tests/test_webkit.py
"""
import functools
import http.server
import threading
import unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

WEB = Path(__file__).resolve().parent.parent / "web"
TAMANOS = ((390, 844), (1440, 900))


class Callado(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


@unittest.skipUnless(sync_playwright, "falta Playwright")
class CopiarLaFicha(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Callado, directory=str(WEB)))
        cls.addClassCleanup(servidor.server_close)
        cls.addClassCleanup(servidor.shutdown)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{servidor.server_port}/index.html"
        p = sync_playwright().start()
        cls.addClassCleanup(p.stop)
        cls.navegador = p.webkit.launch()
        cls.addClassCleanup(cls.navegador.close)

    def ficha(self, ancho, alto, antes=""):
        """Abre la primera ficha de la lista, tal como lo haría una persona."""
        pagina = self.navegador.new_page(viewport={"width": ancho, "height": alto})
        self.addCleanup(pagina.close)
        if antes:
            pagina.add_init_script(antes)
        pagina.goto(self.base)
        enlace = pagina.locator("#fichajes-cuerpo a[data-ficha]").first
        clave = enlace.get_attribute("data-ficha")
        enlace.click()
        return pagina, clave

    def aviso(self, pagina):
        """El texto del aviso, comprobando que se ve entero dentro de la pantalla."""
        dicho = pagina.locator("#ficha-dicho")
        dicho.wait_for(state="visible")
        caja, alto = dicho.bounding_box(), pagina.viewport_size["height"]
        self.assertGreaterEqual(caja["y"], 0)
        self.assertLessEqual(caja["y"] + caja["height"], alto)
        return dicho.inner_text()

    def pegar(self, pagina):
        """Lo que quedó en el portapapeles, pegado con el teclado en un recuadro de prueba."""
        pagina.evaluate("""() => { const t = document.createElement("textarea"); t.id = "pegar"; document.getElementById("ficha").append(t); t.focus(); }""")
        pagina.keyboard.press("ControlOrMeta+v")
        return pagina.locator("#pegar").input_value()

    def test_copia_y_avisa(self):
        for ancho, alto in TAMANOS:
            with self.subTest(ancho=ancho):
                pagina, clave = self.ficha(ancho, alto)
                pagina.locator("#copiar-ficha").click()
                self.assertEqual(self.aviso(pagina), "✓ Link copiado")
                link = self.pegar(pagina)
                self.assertTrue(link.endswith("?ficha=" + clave), link)

    def test_si_el_navegador_no_deja_muestra_el_link(self):
        no = """navigator.clipboard.writeText = () => Promise.reject(new Error("no")); document.execCommand = () => false;"""
        for ancho, alto in TAMANOS:
            with self.subTest(ancho=ancho):
                pagina, clave = self.ficha(ancho, alto, no)
                pagina.locator("#copiar-ficha").click()
                self.assertIn("No se pudo copiar solo", self.aviso(pagina))
                self.assertTrue(pagina.locator("#link-ficha").is_visible())
                self.assertTrue(pagina.locator("#link-ficha").input_value().endswith("?ficha=" + clave))


if __name__ == "__main__":
    unittest.main()
