"""Las cuentas que la página repite en JavaScript dan lo mismo que las de Python, y el texto de los datos no puede meter código.

Se corre el código de web/index.html con Node o, en un Mac sin Node, con osascript.

Uso:
    python tests/test_pagina.py
"""
import json
import re
import unittest
from itertools import combinations, permutations

from test_porcentajes import DATOS, PAGINA, RAIZ, _funcion, correr_js   # agrega src/ a la ruta

import numpy as np
from scipy.stats import nbinom

from modelo import matriz_marcadores, resultado_1x2
from proyeccion import prob_mejor

D = json.loads(re.search(r"\{.*\}", DATOS, re.S).group(0))
JUGADORES = (RAIZ / "web" / "jugadores.js").read_text(encoding="utf-8")


def linea(nombre: str) -> str:
    """Una función de una sola línea de la página, como `esc`."""
    return re.search(rf"^  const {nombre} = .*$", PAGINA, re.M).group(0)


class IgualQuePython(unittest.TestCase):
    def test_los_partidos(self):
        """1X2, goles esperados y los 121 marcadores de cada cruce."""
        js = correr_js(DATOS + "\nconst D = DATOS;\n" + "\n".join(_funcion(f) for f in ("poisson", "tau", "predecir")) + """
            const e = Object.keys(D.fuerzas), r = [];
            for (const L of e) for (const V of e) if (L !== V) r.push([L, V, predecir(L, V)]);
            return JSON.stringify(r);""")
        self.assertEqual(len(js), len(list(permutations(D["fuerzas"], 2))))
        for local, visita, r in js:
            fl, fv = D["fuerzas"][local], D["fuerzas"][visita]
            m = matriz_marcadores(np.exp(D["base"] + D["local"] + fl["a"] + fv["d"]), np.exp(D["base"] + fv["a"] + fl["d"]), D["rho"])
            np.testing.assert_allclose([r["pL"], r["pE"], r["pV"]], resultado_1x2(m), atol=1e-12, err_msg=f"{local} - {visita}")
            for x in r["marcadores"]:
                self.assertAlmostEqual(x["p"], m[x["i"], x["j"]], places=12)

    def test_los_partidos_de_control(self):
        """Los que `src/exportar.py` calculó con las fuerzas sin redondear."""
        js = correr_js(DATOS + "\nconst D = DATOS;\n" + "\n".join(_funcion(f) for f in ("poisson", "tau", "predecir")) + """
            return JSON.stringify(D.control.map((c) => predecir(c.local, c.visita)).map((r) => [r.pL, r.pE, r.pV]));""")
        self.assertTrue(js)
        np.testing.assert_allclose(js, [c["p"] for c in D["control"]], atol=0.002)   # la misma tolerancia que avisa la página

    def test_los_corners(self):
        K = D["corners"]
        js = correr_js(DATOS + "\nconst D = DATOS;\n" + _funcion("cornersDe") + """
            const e = Object.keys(D.corners.equipos), r = [];
            for (const L of e) for (const V of e) if (L !== V) for (const lado of [0.5, -0.5]) r.push([L, V, lado, cornersDe(L, V, lado)]);
            return JSON.stringify(r);""")
        for equipo, rival, lado, r in js:
            mu = np.exp(K["base"] + K["local"] * lado + K["equipos"][equipo][0] + K["equipos"][rival][1])
            n = 1 / K["dispersion"]
            self.assertAlmostEqual(r["mu"], mu, places=9)
            self.assertEqual([r["min"], r["max"]], list(nbinom.ppf([0.1, 0.9], n, n / (n + mu))), (equipo, rival))

    def test_quien_tiene_mejor_tasa(self):
        """Todos los pares de una muestra de jugadores, incluidos los más distintos."""
        js = correr_js("const window = {};\n" + JUGADORES.replace("const JUGADORES", "window.JUGADORES") + "\n" + "\n".join(_funcion(f) for f in ("lnGamma", "beta"))
                       + "\n" + linea("probMejor") + """
            const J = window.JUGADORES, col = (c) => J.columnas.indexOf(c), t = J.jugadores.filter((x) => x[col("tasa")] !== null)
              .sort((a, b) => a[col("tasa")] - b[col("tasa")]).filter((x, i) => i % 5 === 0).map((x) => ({ tasa: x[col("tasa")], forma: x[col("forma")] }));
            return JSON.stringify([t, t.map((a) => t.map((b) => probMejor(a, b)))]);""")
        jugadores, p = js
        self.assertGreater(len(jugadores), 20)
        for i, k in combinations(range(len(jugadores)), 2):
            a, b = jugadores[i], jugadores[k]
            self.assertAlmostEqual(p[i][k], float(prob_mejor(a["tasa"], a["forma"], b["tasa"], b["forma"])), places=8)
            self.assertAlmostEqual(p[i][k] + p[k][i], 1, places=9)


class Texto(unittest.TestCase):
    def test_esc_no_deja_pasar_nada_que_abra_una_etiqueta_o_un_atributo(self):
        malo = """<img src=x onerror="alert(1)">'&"""
        self.assertEqual(correr_js(linea("esc") + f"\nreturn JSON.stringify(esc({json.dumps(malo)}));"),
                         "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;&#39;&amp;")

    def test_los_links_de_los_datos_pasan_por_enlace(self):
        """`esc` no basta en un link: "javascript:..." no lleva ningún signo que escapar."""
        js = correr_js(linea("esc") + "\n" + linea("enlace") + """
            return JSON.stringify(["https://anfp.cl/a?b=1&c=\\"2\\"", "javascript:alert(1)", "http://anfp.cl", " https://anfp.cl", "data:text/html,x", ""].map(enlace));""")
        self.assertEqual(js, ['href="https://anfp.cl/a?b=1&amp;c=&quot;2&quot;" rel="noopener"'] + ['href="#" rel="noopener"'] * 5)
        codigo = PAGINA[PAGINA.index("<script>"):]
        self.assertEqual(re.findall(r"""href="' \+ (?!s\.id\b)[^+]*""", codigo), ["""href="' + esc(/^https:\\/\\//.test(u) ? u : "#") """.replace("\\\\", "\\")])


class Archivos(unittest.TestCase):
    def test_no_pide_nada_a_otros_sitios_y_todo_existe(self):
        """Las letras se pedían a Google: ahora la página se arma solo con lo que hay en web/."""
        pide = re.findall(r"""(?:src=|<link rel="(?:preload|stylesheet|icon|apple-touch-icon)"[^>]*href=)"([^"]+)"|url\(([^)]+)\)""", PAGINA)
        archivos = {a or b for a, b in pide if "'" not in a + b}
        self.assertIn("letras/besley.woff2", archivos)
        self.assertEqual([a for a in sorted(archivos) if not (RAIZ / "web" / a).is_file()], [])
        self.assertEqual(len(list((RAIZ / "web" / "letras").glob("OFL-*.txt"))), 3)   # la licencia viaja con cada letra


class ParaBuscadores(unittest.TestCase):
    def test_404_mapa_y_descripcion(self):
        web, sitio = RAIZ / "web", re.search(r'property="og:url" content="([^"]+)"', PAGINA)[1]
        base = "/" + sitio.split("/", 3)[3]
        no_existe = (web / "404.html").read_text(encoding="utf-8")
        rutas = re.findall(r"""href="(/[^"]*)"|url\((/[^)]+)\)""", no_existe)
        for ruta in (a or b for a, b in rutas):   # se ve en cualquier dirección: una ruta relativa fallaría
            self.assertTrue(ruta.startswith(base) and (web / ruta[len(base):]).exists(), ruta)
        self.assertNotRegex(no_existe, r"""(?:href|src)="(?!/)""")
        self.assertIn(f"<loc>{sitio}</loc>", (web / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertIn(sitio + "sitemap.xml", (web / "robots.txt").read_text(encoding="utf-8"))
        self.assertIn(f'<link rel="canonical" href="{sitio}">', PAGINA)
        self.assertLessEqual(len(re.search(r"<title>([^<]+)", PAGINA)[1]), 60)
        self.assertLessEqual(len(re.search(r'name="description" content="([^"]+)"', PAGINA)[1]), 165)


class Carga(unittest.TestCase):
    def test_primero_se_ve_el_cruce(self):
        """Solo datos.js detiene la página; lo de más abajo se pide después. Mientras tanto nada se muestra a medias ni se corre."""
        self.assertEqual(re.findall(r'<script src="([^"]+)"', PAGINA), ["datos.js"])
        for nombre in ("copas", "fichajes", "rumores", "estadisticas", "planteles"):
            self.assertIn(f'"{nombre}"', PAGINA[PAGINA.index("Promise.all(["):PAGINA.index(".map(traer)")])
        self.assertTrue(PAGINA.rstrip().endswith('<script>document.body.classList.remove("cargando");</script>\n</body>\n</html>'))   # aparte: corre aunque lo anterior falle

    def test_los_mensajes_son_para_un_hincha(self):
        self.assertIn("<b>No se pudieron cargar los datos.</b>", PAGINA)
        self.assertNotIn("python src/", PAGINA[PAGINA.index("<script>"):].replace("exportar.py", ""))
        self.assertIn("<noscript>", PAGINA)

    def test_clave(self):
        js = correr_js(linea("claves") + "\n" + linea("clave") + "\n" + linea("sinTildes") + """
            return JSON.stringify(["Ñublense", "O'Higgins", "U. de Concepción", "Ñublense"].map(clave));""")
        self.assertEqual(js, ["nublense", "o-higgins", "u-de-concepcion", "nublense"])


class PorJugar(unittest.TestCase):
    def test_los_atrasados_van_al_final(self):
        """Un postergado sin fecha nueva quedaba primero por semanas: era el Cruce de entrada y la «Próxima fecha»."""
        p = [{"fecha": f} for f in ("2027-01-29", "2027-02-05", "2027-02-06", "2027-02-12")]
        orden = correr_js(_funcion("porJugar") + f"\nreturn JSON.stringify(porJugar({json.dumps(p)}, '2027-02-06').map((x) => x.fecha));")
        self.assertEqual(orden, ["2027-02-06", "2027-02-12", "2027-01-29", "2027-02-05"])


if __name__ == "__main__":
    unittest.main()
