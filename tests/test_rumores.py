"""Pruebas de los rumores: niveles, historial de solo agregar, la cuenta de cumplidos y que no cambien nada más. Sin red ni base.

Uso:
    python tests/test_rumores.py
"""
import ast
import contextlib
import csv
import hashlib
import io
import json
import re
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from base_temporal import RAIZ   # primero: aparta la base de .env y agrega src/ a la ruta

import pandas as pd

import exportar
import fichajes as f
import rumores as r

EQUIPOS = ["Colo-Colo", "Huachipato", "Ñublense", "San Luis"]
HOY = date(2026, 12, 22)
UNO, OTRO = "https://redgol.cl/nota", "https://www.latercera.com/nota"
TEMPORADA = pd.DataFrame([("1", "Juan Pérez", "Huachipato", 20, 5, 1500.0), ("2", "Otro Más", "Huachipato", 9, 1, 300.0)],
                         columns=["jugador_id", "jugador", "equipo", "pj", "goles", "minutos"])


def rumor(**cambios) -> dict:
    return {"jugador": "Juan Pérez", "puesto": "Medio", "sale_de": "Huachipato", "llega_a": "Ñublense", "tipo": "libre",
            "resumen": "Ñublense lo quiere. Falta un acuerdo.", "link_resumen": "", "revisado": "2026-12-20", "linea": 2, **cambios}


def paso(nivel="Suena", fecha="2026-12-10", dos=False, **cambios) -> dict:
    segundo = {"link_2": OTRO, "origen_2": "La Tercera"} if dos else {"link_2": "", "origen_2": ""}
    return {"jugador": "Juan Pérez", "llega_a": "Ñublense", "nivel": nivel, "fecha": fecha, "detalle": "Lo informa la prensa.",
            "link": UNO, "origen": "RedGol", **segundo, "linea": 2, **cambios}


def fichaje(**cambios) -> dict:
    return {"jugador": "Juan Pérez", "puesto": "Medio", "sale_de": "Huachipato", "llega_a": "Ñublense", "tipo": "libre", "fecha": "2026-12-15",
            "estado": "oficial", "anuncia": "club", "link": "https://club.cl/nota", "link_2": "", "revisado": "2026-12-20", "nota": "", "linea": 2, **cambios}


def errores(*pasos, rumores=None, fichajes=()) -> str:
    return "\n".join(r.revisar([rumor()] if rumores is None else rumores, list(pasos), list(fichajes), EQUIPOS, HOY))


class Niveles(unittest.TestCase):
    def test_suena_basta_con_un_medio_conocido(self):
        self.assertEqual(errores(paso()), "")
        self.assertIn("no está en los medios conocidos", errores(paso(link="https://blog-de-nadie.cl/nota")))
        self.assertIn("falta link", errores(paso(link="")))
        self.assertIn("falta origen", errores(paso(origen="")))

    def test_negocian_y_casi_listo_exigen_dos_medios_y_dos_fuentes(self):
        for nivel in ("Negocian", "Casi listo"):
            with self.subTest(nivel=nivel):
                self.assertEqual(errores(paso(nivel, dos=True)), "")
                self.assertIn("dos medios distintos", errores(paso(nivel)))
                self.assertIn("dos medios distintos", errores(paso(nivel, dos=True, link_2="https://www.redgol.cl/otra")))
                self.assertIn("dos fuentes distintas", errores(paso(nivel, dos=True, origen="César Luis Merlo", origen_2="Cesar Luis Merlo")))
                self.assertIn("dos fuentes distintas", errores(paso(nivel, dos=True, origen_2="RedGol")))   # La Tercera citando a RedGol
                self.assertIn("no está en los medios conocidos", errores(paso(nivel, dos=True, link_2="https://blog-de-nadie.cl/nota")))
                self.assertIn("van juntos", errores(paso(nivel, dos=True, origen_2="")))

    def test_nivel_y_fechas(self):
        self.assertIn('"Firmado" no vale', errores(paso("Firmado")))
        self.assertIn("todavía no llega", errores(paso(fecha="2026-12-30")))
        self.assertIn("AAAA-MM-DD", errores(paso(fecha="10-12-2026")))
        self.assertIn("anterior a la del nivel previo", errores(paso(), paso("Negocian", "2026-12-09", dos=True)))
        self.assertIn("solo lleva cambios de nivel", errores(paso(), paso(fecha="2026-12-11")))
        self.assertIn("mercado que ya cerró", errores(paso(fecha="2025-12-10")))

    def test_un_rumor_se_anota_antes_de_saber_como_termina(self):
        for nivel in r.CERRADOS:
            self.assertIn("aquí no hay ninguno", errores(paso(nivel)))

    def test_filas_del_rumor(self):
        self.assertIn("no tiene su nivel", errores())
        self.assertIn("no se borran", errores(paso(), rumores=[]))
        self.assertIn("ya está en la línea 2", errores(paso(), rumores=[rumor(), rumor(jugador="JUAN PEREZ", linea=3)]))
        self.assertIn('escribe "Ñublense"', errores(paso(llega_a="Nublense"), rumores=[rumor(llega_a="Nublense")]))
        self.assertIn("1 o 2 frases", errores(paso(), rumores=[rumor(resumen="Una. Dos. Tres.")]))
        self.assertEqual(errores(paso(), rumores=[rumor(resumen="Deja la U. de Chile. Falta que firme.")]), "")
        self.assertEqual(errores(paso(), rumores=[rumor(link_resumen=OTRO)]), "")
        self.assertIn("no es una dirección web", errores(paso(link="http://redgol.cl/nota")))
        self.assertIn("no es una dirección web", errores(paso(), rumores=[rumor(link_resumen="http://redgol.cl/nota")]))
        self.assertIn("link_resumen: blog-de-nadie.cl", errores(paso(), rumores=[rumor(link_resumen="https://blog-de-nadie.cl/nota")]))
        self.assertIn("revisado es anterior", errores(paso(fecha="2026-12-21")))


class ConLosFichajes(unittest.TestCase):
    def test_oficial_exige_su_fila_en_fichajes(self):
        cierre = paso("Oficial", "2026-12-15", link="https://club.cl/nota", origen="Ñublense")
        self.assertIn("falta su fila oficial", errores(paso(), cierre))
        self.assertIn("falta su fila oficial", errores(paso(), cierre, fichajes=[fichaje(estado="por confirmar")]))
        self.assertEqual(errores(paso(), cierre, fichajes=[fichaje()]), "")

    def test_no_queda_abierto_si_ya_firmo(self):
        self.assertIn('anota "Oficial"', errores(paso(), fichajes=[fichaje()]))
        self.assertIn("firmó en San Luis", errores(paso(), fichajes=[fichaje(llega_a="San Luis")]))
        self.assertEqual(errores(paso(), fichajes=[fichaje(estado="por confirmar")]), "")   # se muestra una vez, en Rumores
        self.assertEqual(errores(paso(), fichajes=[fichaje(llega_a="")]), "")               # su salida es oficial; la llegada, no

    def test_el_que_se_cayo_sale_de_los_por_confirmar(self):
        caida = paso("Se cayó", "2026-12-16")
        self.assertIn("quita esa fila", errores(paso(), caida, fichajes=[fichaje(estado="por confirmar")]))
        self.assertEqual(errores(paso(), caida), "")


class Historial(unittest.TestCase):
    """Solo se agregan filas: cada versión guardada en git tiene que ser el comienzo del archivo."""
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / r.HISTORIAL.name
        self.git("init", "-q")
        self.guardar("encabezado", "uno", "dos")

    def git(self, *orden):
        subprocess.run(["git", "-c", "user.name=Prueba", "-c", "user.email=prueba@example.com", "-c", "commit.gpgsign=false", *orden],
                       cwd=self.ruta.parent, check=True, capture_output=True)

    def escribir(self, *lineas):
        self.ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")

    def guardar(self, *lineas):
        self.escribir(*lineas)
        self.git("add", self.ruta.name)
        self.git("commit", "-q", "-m", "x")

    def test_agregar_se_puede(self):
        self.assertIsNone(r.reescrito(self.ruta))
        self.escribir("encabezado", "uno", "dos", "tres")
        self.assertIsNone(r.reescrito(self.ruta))
        self.escribir("encabezado", "uno", "dos", "tres corregido")   # lo que aún no se guarda en git se puede arreglar
        self.assertIsNone(r.reescrito(self.ruta))

    def test_cambiar_borrar_o_meter_filas_se_rechaza(self):
        for lineas, donde in ((("encabezado", "UNO", "dos"), "línea 2"), (("encabezado", "uno"), "línea 3"), (("encabezado", "dos", "uno"), "línea 2"),
                              (("encabezado", "nueva", "uno", "dos"), "línea 2")):
            with self.subTest(lineas=lineas):
                self.escribir(*lineas)
                self.assertIn(donde, r.reescrito(self.ruta) or "")

    def test_tampoco_con_un_commit(self):
        self.guardar("encabezado", "UNO", "dos")
        self.assertIn("línea 2", r.reescrito(self.ruta) or "")

    def test_sin_git_no_se_da_por_bueno(self):
        with tempfile.TemporaryDirectory() as otra, mock.patch.dict("os.environ", {"GIT_CEILING_DIRECTORIES": str(Path(otra).parent)}):
            suelto = Path(otra) / r.HISTORIAL.name
            suelto.write_text("encabezado\n", encoding="utf-8")
            self.assertIn("no pude compararlo", r.reescrito(suelto) or "")


class Cumplidos(unittest.TestCase):
    def historial(self, n: int, oficiales: int) -> list[dict]:
        filas = []
        for i in range(n):
            quien = {"jugador": f"Jugador {chr(97 + i // 26)}{chr(97 + i % 26)}"}
            filas += [paso(**quien), paso("Negocian", "2026-12-11", dos=True, **quien), paso("Oficial" if i < oficiales else "Se cayó", "2026-12-12", **quien)]
        return filas

    def test_sin_30_casos_no_hay_porcentaje(self):
        self.assertEqual(r.porcentajes([]), dict.fromkeys(r.ABIERTOS))
        self.assertEqual(r.porcentajes(self.historial(29, 20)), dict.fromkeys(r.ABIERTOS))
        abiertos = [paso(jugador=f"Abierto {chr(97 + i)}") for i in range(20)]
        self.assertIsNone(r.porcentajes(self.historial(29, 20) + abiertos)["Suena"])   # los abiertos no cuentan

    def test_con_30_va_con_su_intervalo_y_sus_casos(self):
        p = r.porcentajes(self.historial(30, 21))
        self.assertEqual((p["Suena"]["casos"], p["Suena"]["oficiales"], p["Suena"]["p"]), (30, 21, 0.7))
        self.assertEqual([round(x, 3) for x in p["Suena"]["ic"]], [0.521, 0.833])   # Wilson del 95 %
        self.assertEqual(p["Negocian"], p["Suena"])
        self.assertIsNone(p["Casi listo"])                                          # ninguno pasó por ahí

    def test_el_que_se_cae_y_vuelve_son_dos_casos(self):
        h = [paso(), paso("Se cayó", "2026-12-11"), paso(fecha="2026-12-12"), paso("Oficial", "2026-12-13")]
        self.assertEqual(r.cuenta(h)["Suena"], {"casos": 2, "oficiales": 1})


class NoCambiaNadaMas(unittest.TestCase):
    def test_ningun_otro_modulo_lee_los_rumores(self):
        """Salvo el recolector, que los compara con las noticias. A él no lo usa nadie, así que nada pasa de ahí a la página."""
        for ruta in (RAIZ / "src").glob("*.py"):
            self.assertNotRegex(ruta.read_text(encoding="utf-8"), r"(?m)^\s*(import|from) noticias\b", ruta.name)
            if ruta.name in ("rumores.py", "noticias.py"):
                continue
            arbol = ast.parse(ruta.read_text(encoding="utf-8"))
            importa = {a.name for n in ast.walk(arbol) if isinstance(n, ast.Import) for a in n.names} | {n.module for n in ast.walk(arbol) if isinstance(n, ast.ImportFrom)}
            self.assertNotIn("rumores", importa, ruta.name)
            self.assertNotRegex(ruta.read_text(encoding="utf-8"), r"rumores(_historial)?\.(csv|js)", ruta.name)

    def test_en_la_pagina_solo_los_usa_la_seccion_fichajes(self):
        pagina = (RAIZ / "web" / "index.html").read_text(encoding="utf-8")
        inicio, fin = pagina.index("/* ---------- Fichajes: se anotan"), pagina.index("/* ---------- Estadísticas por equipo, arqueros")
        fuera = pagina[:inicio] + pagina[fin:]
        self.assertEqual(len(re.findall(r"\bRU\b", fuera)), 2)              # donde se declara y donde se lee window.RUMORES
        self.assertEqual(re.findall(r"fichajesDe\(([^)]*)\)", fuera), ["e"])   # Planteles pide la lista completa, sin apartar los rumores

    def test_cada_nivel_tiene_su_color_y_se_lee(self):
        pagina = (RAIZ / "web" / "index.html").read_text(encoding="utf-8")

        def luz(hexa):
            hexa = "".join(x * 2 for x in hexa) if len(hexa) == 3 else hexa
            partes = [int(hexa[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            return sum(k * (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4) for k, x in zip((.2126, .7152, .0722), partes))
        colores = {}
        for nivel in ("suena", "negocian", "casi-listo", "oficial", "se-cayo"):
            reglas = re.findall(r"\.n-%s \{ --nivel: #(\w+); --sobre-nivel: #(\w+); \}" % nivel, pagina)
            self.assertEqual(len(reglas), 1, nivel)      # se define una sola vez
            fondo, letra = reglas[0]
            claro, oscuro = sorted((luz(fondo), luz(letra)), reverse=True)
            self.assertGreaterEqual((claro + .05) / (oscuro + .05), 4.5, nivel)
            self.assertEqual(pagina[:pagina.index("</style>")].count("#" + fondo), 1, nivel)
            colores[nivel] = fondo
        self.assertEqual(len(set(colores.values())), 5)

    def test_exportar_solo_escribe_su_archivo(self):
        def huellas():
            return {p: hashlib.sha256(p.read_bytes()).hexdigest() for d in ("web", "data") for p in (RAIZ / d).iterdir() if p.is_file()}
        fichajes = [fichaje(jugador="Otro Más", llega_a="San Luis")]

        def quien_marca():
            lista = pd.DataFrame([("1", "Juan Pérez", "Huachipato", .3), ("2", "Otro Más", "Huachipato", .2)], columns=["jugador_id", "jugador", "equipo", "tasa"])
            return exportar.probables(lista, EQUIPOS, f.salidas(fichajes, TEMPORADA)[0])
        antes = huellas(), quien_marca(), json.dumps(f.armar(fichajes, [], EQUIPOS, TEMPORADA))
        with tempfile.TemporaryDirectory() as carpeta:
            rutas = [Path(carpeta) / n for n in (r.RUMORES.name, r.HISTORIAL.name, "rumores.js")]
            for ruta, filas in zip(rutas, ([rumor()], [paso(), paso("Casi listo", "2026-12-11", dos=True)])):
                with open(ruta, "w", encoding="utf-8", newline="") as a:
                    w = csv.DictWriter(a, r.COLUMNAS[ruta.name], extrasaction="ignore")
                    w.writeheader()
                    w.writerows(filas)
            with mock.patch.multiple(r, RUMORES=rutas[0], HISTORIAL=rutas[1], SALIDA=rutas[2], equipos_torneo=lambda: EQUIPOS, reescrito=lambda ruta: None), \
                    mock.patch.multiple(f, por_temporada=lambda anio: TEMPORADA, con_minutos=lambda t, anio: t), contextlib.redirect_stdout(io.StringIO()):
                r.exportar()
            self.assertEqual({p.name for p in Path(carpeta).iterdir()}, {p.name for p in rutas})
            salida = json.loads(rutas[2].read_text(encoding="utf-8").split("window.RUMORES = ")[1].rstrip(";\n"))
        self.assertEqual((huellas(), quien_marca(), json.dumps(f.armar(fichajes, [], EQUIPOS, TEMPORADA))), antes)
        uno = salida["rumores"][0]
        self.assertEqual((uno["nivel"], len(uno["historia"]), uno["g"]["pj"], uno["g"]["min"], uno["g"]["goles"]), ("Casi listo", 2, 20, 1500, 5))
        self.assertIn("Juan Pérez", [x["j"] for x in quien_marca()["Huachipato"]])   # sigue en su club, sin marca


class LosArchivosDelProyecto(unittest.TestCase):
    def test_estan_bien_y_la_pagina_al_dia(self):
        rumores, historial = r.leer_csv(r.RUMORES), r.leer_csv(r.HISTORIAL)
        pagina = json.loads(r.SALIDA.read_text(encoding="utf-8").split("window.RUMORES = ")[1].rstrip(";\n"))
        equipos = list(json.loads(f.SALIDA.read_text(encoding="utf-8").split("window.FICHAJES = ")[1].rstrip(";\n"))["goles"])
        self.assertEqual(r.revisar(rumores, historial, f.leer_csv(f.FICHAJES), equipos), [])
        self.assertIsNone(r.reescrito(r.HISTORIAL))
        niveles = {k: h[-1]["nivel"] for k, h in r.por_rumor(historial).items() if h[-1]["fecha"] >= r.ABRE_MERCADO.isoformat()}   # los de este mercado
        self.assertEqual({r.quien({"jugador": x["j"], "llega_a": x["a"]}): x["nivel"] for x in pagina["rumores"]}, niveles)
        self.assertEqual(pagina["cumplidos"], r.porcentajes(historial))

    def test_actualizar_sube_los_archivos_nuevos(self):
        script = (RAIZ / "actualizar.sh").read_text(encoding="utf-8")
        subir = script[script.index("SUBIR=()"):]
        for archivo in ("data/rumores.csv", "data/rumores_historial.csv", "web/rumores.js"):
            self.assertIn(archivo, subir)


if __name__ == "__main__":
    unittest.main()
