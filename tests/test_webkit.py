"""La página en WebKit, el motor de Safari: copiar el link de una ficha, los botones "Ver más" y el buscador de jugadores.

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
        pagina.goto(self.base, wait_until="networkidle")   # con las letras ya puestas: al llegar reacomodan la página y el clic cae al lado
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

    def test_un_aviso_sin_revisar_se_oculta_solo(self):
        aviso = """FICHAJES.avisos_dias = 7; FICHAJES.medios["knowledge.fifa.com"] = "FIFA"; FICHAJES.avisos = [{ equipo: "Ñublense", titulo: "Aviso de prueba", detalle: "Detalle.", revisado: "2026-12-27", links: ["https://knowledge.fifa.com/registration-bans"] }];"""
        datos = (WEB / "fichajes.js").read_text(encoding="utf-8") + aviso
        for dia, visibles in (("2026-12-27", 1), ("2027-01-03", 1), ("2027-01-04", 0)):
            for ancho, alto in TAMANOS:
                with self.subTest(dia=dia, ancho=ancho):
                    pagina = self.navegador.new_page(viewport={"width": ancho, "height": alto})
                    self.addCleanup(pagina.close)
                    pagina.clock.set_fixed_time(dia + "T23:30:00-03:00")
                    pagina.route("**/fichajes.js*", lambda r: r.fulfill(body=datos, content_type="text/javascript; charset=utf-8"))
                    pagina.goto(self.base)
                    self.assertEqual(pagina.locator("#fichajes-avisos .aviso").count(), visibles)
                    if visibles:
                        self.assertIn("Revisado el 27 de diciembre de 2026. Fuente: FIFA.", pagina.locator("#fichajes-avisos").inner_text())
                        self.assertTrue(pagina.evaluate("document.querySelector('#fichajes-avisos .aviso').getBoundingClientRect().bottom < document.querySelector('#fichajes-cuerpo .bajada').getBoundingClientRect().top"))   # no pisa el texto de abajo
                        pagina.locator("#sel-mercado").select_option("Everton")
                        self.assertEqual(pagina.locator("#fichajes-avisos .aviso").count(), 0)   # es de otro equipo

    def test_ver_mas_solo_en_el_celular(self):
        for ancho, alto in TAMANOS:
            with self.subTest(ancho=ancho):
                pagina = self.navegador.new_page(viewport={"width": ancho, "height": alto})
                self.addCleanup(pagina.close)
                pagina.goto(self.base, wait_until="networkidle")
                botones, guardado = pagina.locator(".ver-mas"), "[...document.querySelectorAll('.resto')].filter((x) => !x.checkVisibility()).length"
                self.assertGreater(botones.count(), 0)
                if ancho > 700:   # en pantallas anchas está todo a la vista
                    self.assertEqual((pagina.evaluate(guardado), botones.first.is_visible()), (0, False))
                    continue
                self.assertGreater(pagina.evaluate(guardado), 0)
                for i in range(botones.count()):
                    botones.nth(i).click()
                    self.assertEqual(botones.nth(i).get_attribute("aria-expanded"), "true")
                self.assertEqual(pagina.evaluate(guardado), 0)
                self.assertLessEqual(pagina.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)

    def test_con_la_letra_al_doble_nada_se_sale(self):
        pagina = self.navegador.new_page(viewport={"width": 390, "height": 844})
        self.addCleanup(pagina.close)
        pagina.goto(self.base, wait_until="networkidle")
        pagina.add_style_tag(content="html { font-size: 200% !important; }")
        fuera = """() => [...document.querySelectorAll("main *")].filter((e) => e.offsetParent && !e.closest(".oculto") && e.getBoundingClientRect().right > innerWidth + 1).length"""
        for i in range(2):   # la tabla de goleadores y Comparar jugadores
            pagina.locator("[data-gol]").nth(i).click(timeout=5000)
            with self.subTest(vista=i):
                self.assertEqual((pagina.evaluate(fuera), pagina.evaluate("document.documentElement.scrollWidth - innerWidth")), (0, 0))

    def test_busca_por_el_nombre_de_la_prensa_y_el_de_espn(self):
        pagina = self.navegador.new_page(viewport={"width": 390, "height": 844})
        self.addCleanup(pagina.close)
        pagina.goto(self.base, wait_until="networkidle")   # con las letras ya puestas: al llegar reacomodan la página
        pagina.locator("[data-gol=comparar]").click()
        for texto, nombre in (("javier correa", "Javier Correa"), ("marcelo correa", "Javier Correa"), ("vejar", "Brayan Véjar"), ("bryan vejar", "Brayan Véjar"), ("lolo reyes", "Lorenzo Reyes")):
            pagina.locator("#jug-0").click()
            pagina.locator("#jug-0").fill(texto)
            self.assertEqual(pagina.locator("#ops-0 [role=option] b").all_inner_texts(), [nombre])

    def test_el_link_con_el_nombre_anterior_abre_la_ficha(self):
        pagina = self.navegador.new_page(viewport={"width": 390, "height": 844})
        self.addCleanup(pagina.close)
        for quien in ("bryan-vejar", "brayan-vejar"):
            pagina.goto(self.base + "?ficha=" + quien + "-union-espanola")
            self.assertEqual(pagina.locator("#ficha-titulo").inner_text(), "Brayan Véjar")


if __name__ == "__main__":
    unittest.main()
