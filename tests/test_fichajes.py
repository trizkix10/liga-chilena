"""Pruebas de los fichajes (validador y unión con los goles) y del historial entre equipos, sin red ni base.

Uso:
    python tests/test_fichajes.py
"""
import contextlib
import io
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import base_temporal   # noqa: F401  (primero: aparta la base de .env y agrega src/ a la ruta)

import pandas as pd

import exportar
import fichajes as f

EQUIPOS = ["Colo-Colo", "Huachipato", "Ñublense", "San Luis"]
HOY = date(2026, 12, 22)


def fila(**cambios) -> dict:
    base = {"jugador": "Juan Pérez", "puesto": "Medio", "sale_de": "Huachipato", "llega_a": "Ñublense", "tipo": "libre",
            "fecha": "2026-12-10", "estado": "oficial", "anuncia": "club", "link": "https://club.cl/nota", "link_2": "",
            "revisado": "2026-12-20", "nota": "", "linea": 2}
    return {**base, **cambios}


def errores(*filas) -> str:
    return "\n".join(f.revisar(list(filas), [], EQUIPOS, HOY))


class Validar(unittest.TestCase):
    def test_fila_buena_y_datos_que_faltan(self):
        self.assertEqual(errores(fila()), "")
        self.assertEqual(errores(fila(puesto="", llega_a="", tipo="", fecha="")), "")   # vacío es "sin dato", no un error

    def test_equipos(self):
        self.assertIn('escribe "Ñublense"', errores(fila(llega_a="Nublense")))
        self.assertIn("quisiste decir", errores(fila(llega_a="Huachipatoo")))
        self.assertIn("es un equipo del torneo", errores(fila(sale_de="Belgrano", llega_a="Lanús")))
        self.assertEqual(errores(fila(llega_a="Belgrano")), "")                          # un club de otra liga se escribe libre

    def test_duplicados(self):
        self.assertIn("ya está en la línea 2", errores(fila(), fila(jugador="JUAN PEREZ", linea=3)))
        self.assertEqual(errores(fila(), fila(sale_de="Colo-Colo", llega_a="San Luis", linea=3)), "")

    def test_fechas_y_links(self):
        self.assertIn("AAAA-MM-DD", errores(fila(fecha="10-12-2026")))
        self.assertIn("todavía no llega", errores(fila(fecha="2026-12-30", revisado="2026-12-30")))
        self.assertIn("anterior a este mercado", errores(fila(fecha="2025-12-10")))
        self.assertIn("revisado es anterior", errores(fila(revisado="2026-12-01")))
        self.assertIn("no es una dirección web", errores(fila(link="club.cl/nota")))
        self.assertIn("no es una dirección web", errores(fila(link="http://club.cl/nota")))

    def test_oficial_exige_club_o_dos_sitios(self):
        una = fila(anuncia="prensa")
        self.assertIn("oficial exige", errores(una))
        self.assertIn("oficial exige", errores({**una, "link_2": "https://www.club.cl/otra"}))
        self.assertEqual(errores({**una, "link_2": "https://diario.cl/otra"}), "")
        self.assertEqual(errores({**una, "estado": "por confirmar"}), "")

    def test_los_archivos_del_proyecto(self):
        pagina = json.loads(f.SALIDA.read_text(encoding="utf-8").split("window.FICHAJES = ")[1].rstrip(";\n"))
        todo = f.leer_csv(f.FICHAJES), f.leer_csv(f.TECNICOS)
        self.assertEqual(f.revisar(*todo, list(pagina["goles"])), [])
        self.assertEqual([len(x) for x in todo], [len(pagina["movimientos"]), len(pagina["tecnicos"])])


class Avisos(unittest.TestCase):
    AVISO = {"equipo": "Ñublense", "titulo": "Ñublense no puede inscribir", "detalle": "Está en la lista.", "link": "https://knowledge.fifa.com/registration-bans", "link_2": "", "revisado": "2026-12-27", "linea": 2}

    def test_a_los_7_dias_se_muestra_y_al_octavo_lo_recuerda(self):
        self.assertEqual(f.revisar_avisos([self.AVISO], EQUIPOS, date(2027, 1, 3)), ([], []))
        errores, vencidos = f.revisar_avisos([self.AVISO], EQUIPOS, date(2027, 1, 4))
        self.assertEqual((errores, len(vencidos)), ([], 1))
        self.assertIn("8 días sin revisar", vencidos[0])

    def test_errores(self):
        for cambio, dice in (({"revisado": ""}, "falta revisado"), ({"revisado": "27-12-2026"}, "AAAA-MM-DD"), ({"revisado": "2027-02-01"}, "todavía no llega"), ({"link": "fifa"}, "no es una dirección web"),
                             ({"equipo": "Nublense"}, 'escribe "Ñublense"'), ({"link_2": "https://x.com/nublense_falso/status/1"}, "cuenta comprobada")):
            self.assertIn(dice, " ".join(f.revisar_avisos([self.AVISO | cambio], EQUIPOS, date(2027, 1, 3))[0]), cambio)

    def test_llega_a_la_pagina_con_el_nombre_de_sus_links(self):
        d = f.armar([], [], EQUIPOS, Goles.TEMPORADA, [self.AVISO])
        self.assertEqual((d["avisos"][0]["revisado"], d["avisos_dias"], d["medios"]), ("2026-12-27", 7, {"knowledge.fifa.com": "FIFA"}))


class Descartados(unittest.TestCase):
    """Lo que se sacó por ser falso o sin respaldo suficiente solo vuelve con una noticia posterior."""
    D = {"jugador": "Juan Pérez", "club": "Huachipato", "descartado": "sale", "fecha": "2026-12-15", "link": "https://diario.cl/sigue", "motivo": "El club confirmó que sigue.", "linea": 2}

    def errores(self, *filas, **cambios) -> str:
        return "\n".join(f.revisar_descartados([self.D | cambios], list(filas), HOY))

    def test_solo_vuelve_con_una_noticia_posterior(self):
        for fecha, vuelve in (("2026-12-10", False), ("2026-12-15", False), ("", False), ("2026-12-16", True)):
            with self.subTest(fecha=fecha):
                dice = self.errores(fila(fecha=fecha, llega_a="", linea=7))
                self.assertEqual(dice == "", vuelve, dice)
                if not vuelve:
                    self.assertIn("línea 7 (Juan Pérez): su salida de Huachipato se descartó el 2026-12-15", dice)

    def test_una_nota_vieja_no_vuelve_con_otra_fecha(self):
        for link, vuelve in (("https://radio.cl/2026/12/14/posibles-bajas/", False), ("https://radio.cl/nota/2026-12-15/1.html", False), ("https://radio.cl/2026/12/18/se-va/", True)):
            self.assertEqual(self.errores(fila(fecha="2026-12-18", link=link)) == "", vuelve, link)
        misma = self.D["link"]   # sin fecha en la dirección
        self.assertIn("se descartó", self.errores(fila(fecha="2026-12-18", link=misma)))
        self.assertEqual(self.errores(fila(fecha="2026-12-18", link="https://diario.cl/se-va", link_2=misma)), "")   # como segunda fuente de una nueva, sí

    def test_es_de_ese_jugador_ese_club_y_ese_sentido(self):
        self.assertIn("se descartó", self.errores(fila(jugador="JUAN PEREZ")))   # aunque cambie de destino o esté escrito de otra forma
        for otra in (fila(jugador="José Pérez"), fila(sale_de="Colo-Colo"), fila(sale_de="San Luis", llega_a="Huachipato")):
            self.assertEqual(self.errores(otra), "")
        self.assertIn("su llegada a Ñublense se descartó", self.errores(fila(), descartado="llega", club="Ñublense"))
        self.assertEqual(self.errores(fila(), descartado="llega"), "")

    def test_errores_del_archivo(self):
        self.assertEqual(self.errores(), "")
        for cambio, dice in (({"motivo": ""}, "falta motivo"), ({"descartado": "se va"}, "usa sale, llega"), ({"club": "Nublense"}, 'escribe "Ñublense"'), ({"fecha": "15-12-2026"}, "AAAA-MM-DD"),
                             ({"fecha": "2026-12-23"}, "todavía no llega"), ({"fecha": ""}, "falta fecha"), ({"link": "diario.cl"}, "no es una dirección web"), ({"link": "https://x.com/falsa/status/1"}, "cuenta comprobada")):
            self.assertIn(dice, self.errores(fila(), **cambio), cambio)

    def validar(self, fichajes: str, descartados: str | None):
        """Lo que hace el comando, con archivos de ejemplo. Termina con error (SystemExit) si algo no calza."""
        with tempfile.TemporaryDirectory() as carpeta:
            rutas = {n: Path(carpeta) / getattr(f, n).name for n in ("FICHAJES", "TECNICOS", "DESCARTADOS")}
            for n, texto in (("FICHAJES", fichajes), ("TECNICOS", ""), ("DESCARTADOS", descartados)):
                if texto is not None:
                    rutas[n].write_text(",".join(f.COLUMNAS[rutas[n].name]) + "\n" + texto, encoding="utf-8")
            with mock.patch.multiple(f, **rutas, equipos_torneo=lambda: EQUIPOS), contextlib.redirect_stdout(io.StringIO()):
                f.cargar(con_red=False)

    def test_el_comando_falla(self):
        plaza = "Matías Plaza,,Ñublense,,,{0},por confirmar,prensa,https://radio.cl/nota,,2026-12-30,\n"
        no = "Matías Plaza,Ñublense,sale,2026-12-28,https://diario.cl/sigue,Sigue todo 2027.\n"
        with mock.patch.object(f, "date", mock.Mock(wraps=date, today=lambda: date(2026, 12, 31))):
            self.validar(plaza.format("2026-12-27"), "")
            self.validar(plaza.format("2026-12-29"), no)
            with self.assertRaisesRegex(SystemExit, "se descartó el 2026-12-28"):
                self.validar(plaza.format("2026-12-27"), no)
            with self.assertRaisesRegex(SystemExit, "descartados.csv"):   # sin el archivo no se puede comprobar: tampoco pasa
                self.validar(plaza.format("2026-12-29"), None)

    def test_los_archivos_del_proyecto(self):
        self.assertEqual(f.revisar_descartados(f.leer_csv(f.DESCARTADOS), f.leer_csv(f.FICHAJES)), [])


class SinFichajes(unittest.TestCase):
    """Al empezar el mercado los dos archivos están vacíos: con el encabezado solo o sin nada."""
    def exportar(self, fichajes: str, tecnicos: str) -> tuple[dict, str]:
        with tempfile.TemporaryDirectory() as carpeta:
            rutas = [Path(carpeta) / n for n in (f.FICHAJES.name, f.TECNICOS.name, "fichajes.js")]
            for ruta, texto in zip(rutas, (fichajes, tecnicos)):
                ruta.write_text(texto, encoding="utf-8")
            descartados = Path(carpeta) / f.DESCARTADOS.name
            descartados.write_text(",".join(f.COLUMNAS[descartados.name]) + "\n", encoding="utf-8")
            with mock.patch.multiple(f, FICHAJES=rutas[0], TECNICOS=rutas[1], DESCARTADOS=descartados, SALIDA=rutas[2], cargar_avisos=lambda equipos: [], equipos_torneo=lambda: EQUIPOS,
                                     por_temporada=lambda anio: Goles.TEMPORADA, con_minutos=lambda t, anio: t), contextlib.redirect_stdout(io.StringIO()) as dicho:
                f.exportar()
            return json.loads(rutas[2].read_text(encoding="utf-8").split("window.FICHAJES = ")[1].rstrip(";\n")), dicho.getvalue()

    def test_archivos_vacios(self):
        encabezados = [",".join(f.COLUMNAS[r.name]) + "\n" for r in (f.FICHAJES, f.TECNICOS)]
        for caso in (encabezados, ["", ""]):
            with self.subTest(caso=caso):
                d, dicho = self.exportar(*caso)
                self.assertEqual((d["movimientos"], d["tecnicos"], d["revisado"], set(d["goles"])), ([], [], None, set(EQUIPOS)))
                self.assertIn("Todavía no hay fichajes anotados", dicho)

    def test_solo_un_tecnico(self):
        fila_ = "Ana Soto,llega,Colo-Colo,2026-12-10,oficial,club,https://club.cl/nota,,2026-12-20,\n"
        d, dicho = self.exportar("", ",".join(f.COLUMNAS[f.TECNICOS.name]) + "\n" + fila_)
        self.assertEqual((len(d["tecnicos"]), d["revisado"]), (1, "2026-12-20"))
        self.assertNotIn("Todavía no hay", dicho)


class Goles(unittest.TestCase):
    TEMPORADA = pd.DataFrame([("1", "Juan Perez", "Huachipato", 20, 5, 1500.0), ("1", "Juan Perez", "Colo-Colo", 4, 1, 90.0),
                              ("2", "Zambrano", "Huachipato", 4, 0, 200.0), ("3", "Pedro Soto", "Ñublense", 9, 2, float("nan"))],
                             columns=["jugador_id", "jugador", "equipo", "pj", "goles", "minutos"])

    def armar(self, *filas):
        return f.armar(list(filas), [], EQUIPOS, self.TEMPORADA)

    def test_suma_en_ambos_equipos(self):
        d = self.armar(fila())
        self.assertEqual(d["movimientos"][0]["g"], {"pj": 24, "min": 1590, "goles": 6, "en": [
            {"e": "Huachipato", "pj": 20, "min": 1500, "goles": 5}, {"e": "Colo-Colo", "pj": 4, "min": 90, "goles": 1}]})
        seis, cinco = {"n": 6, "confirmar": 0}, {"n": 5, "confirmar": 0}
        self.assertEqual(d["goles"]["Ñublense"], {"refuerzos": seis, "vuelven": None, "salen": None})     # sin dato, no 0
        self.assertEqual(d["goles"]["Huachipato"], {"refuerzos": None, "vuelven": None, "salen": cinco})   # solo los que hizo ahí

    def test_minutos_sin_dato(self):
        g = self.armar(fila(jugador="Pedro Soto", sale_de="Ñublense", llega_a="San Luis"))["movimientos"][0]["g"]
        self.assertEqual((g["pj"], g["min"], g["goles"]), (9, None, 2))   # sin dato, no 0

    def test_los_que_vuelven_y_los_por_confirmar_van_aparte(self):
        d = self.armar(fila(tipo="retorno", estado="por confirmar"), fila(jugador="Pedro Soto", sale_de="Ñublense", llega_a="Colo-Colo", linea=3))
        self.assertEqual(d["goles"]["Ñublense"], {"refuerzos": None, "vuelven": {"n": 6, "confirmar": 6}, "salen": {"n": 2, "confirmar": 0}})
        self.assertEqual(d["goles"]["Huachipato"]["salen"], {"n": 5, "confirmar": 5})
        self.assertEqual(d["goles"]["Colo-Colo"]["refuerzos"], {"n": 2, "confirmar": 0})

    def test_otro_club_o_duda_no_se_une(self):
        self.assertIsNone(self.armar(fila(sale_de="San Luis"))["movimientos"][0]["g"])
        self.assertEqual(self.armar(fila(jugador="Cristóbal Zambrano"))["movimientos"][0]["g"], "duda")
        self.assertEqual(self.armar(fila(jugador="José Pérez"))["movimientos"][0]["g"], "duda")
        self.assertIsNone(self.armar(fila(jugador="Diego Muñoz"))["movimientos"][0]["g"])


class QuienMarca(unittest.TestCase):
    """Quién marca: fuera los que tienen salida oficial, sin tocar a los homónimos ni agregar refuerzos."""
    TEMPORADA = pd.DataFrame([("1", "Juan Pérez", "Huachipato", 20, 5), ("9", "Juan Pérez", "Colo-Colo", 18, 4),
                              ("3", "Pedro Soto", "Ñublense", 9, 2), ("4", "Pedro Soto", "Ñublense", 8, 1)],
                             columns=["jugador_id", "jugador", "equipo", "pj", "goles"])
    LISTA = pd.DataFrame([("1", "Juan Pérez", "Huachipato", .3), ("9", "Juan Pérez", "Colo-Colo", .2), ("3", "Pedro Soto", "Ñublense", .2),
                          ("4", "Pedro Soto", "Ñublense", .1), *((f"h{i}", f"Otro {i}", "Huachipato", .1 - i / 100) for i in range(7))],
                         columns=["jugador_id", "jugador", "equipo", "tasa"])

    def lista(self, *filas):
        salen, self.dudas = f.salidas(list(filas), self.TEMPORADA)
        return exportar.probables(self.LISTA, EQUIPOS, salen)

    def test_salida_oficial_deja_su_lugar_al_siguiente(self):
        antes, d = self.lista(), self.lista(fila())
        self.assertEqual([x["j"] for x in antes["Huachipato"]], ["Juan Pérez", "Otro 0", "Otro 1", "Otro 2", "Otro 3"])
        self.assertEqual([x["j"] for x in d["Huachipato"]], ["Otro 0", "Otro 1", "Otro 2", "Otro 3", "Otro 4"])
        self.assertEqual(d["Colo-Colo"], [{"j": "Juan Pérez", "t": 0.2}])            # el homónimo de otro equipo sigue
        self.assertEqual(d["Ñublense"], antes["Ñublense"])                           # el refuerzo no se agrega
        self.assertEqual(d["San Luis"], [])

    def test_por_confirmar_se_marca_y_lo_oficial_manda(self):
        duda = fila(estado="por confirmar")
        self.assertEqual(self.lista(duda)["Huachipato"][0], {"j": "Juan Pérez", "t": 0.3, "s": 1})
        for filas in ((duda, fila()), (fila(), duda)):
            self.assertNotIn("Juan Pérez", [x["j"] for x in self.lista(*filas)["Huachipato"]])

    def test_salida_a_mitad_de_torneo(self):
        """Quien ya jugó este torneo por el equipo deja su lista si se fue después; si jugó después de esa fecha, sigue."""
        def lista(fecha, *dias, llego=False):
            apar = pd.DataFrame([(exportar.TEMPORADA, "1", "Juan Pérez", "Huachipato", pd.Timestamp(d, tz="UTC")) for d in dias],
                                columns=["temporada", "jugador_id", "jugador", "equipo", "fecha"])
            plantel = {exportar.ANTERIOR: self.TEMPORADA.iloc[1:] if llego else self.TEMPORADA, exportar.TEMPORADA: self.TEMPORADA.iloc[:1]}
            with mock.patch.multiple(f, leer_csv=lambda ruta: [fila(fecha=fecha)], por_temporada=plantel.get):
                return [x["j"] for x in exportar.probables(self.LISTA, EQUIPOS, exportar.salidas(apar))["Huachipato"]]
        self.assertNotIn("Juan Pérez", lista("2027-07-10", "2027-02-01 20:00", "2027-07-05 20:00"))
        self.assertNotIn("Juan Pérez", lista("2027-07-10", "2027-07-05 20:00", llego=True))     # llegó este mismo año
        self.assertNotIn("Juan Pérez", lista("2027-07-10", "2027-07-11 01:00"))                 # todavía era 10 en Chile
        self.assertIn("Juan Pérez", lista("2027-01-10", "2027-02-01 20:00"))
        self.assertIn("Juan Pérez", lista("", "2027-02-01 20:00"))                              # sin fecha no se sabe

    def test_quien_vuelve_de_un_prestamo(self):
        """El que se va y vuelve al mismo equipo sigue en su lista. El que vuelve de un préstamo y se va, no."""
        fin = fila(tipo="retorno", llega_a="Colo-Colo", fecha="2026-12-10")          # termina su préstamo en Huachipato
        de_nuevo = fila(tipo="préstamo", sale_de="Colo-Colo", llega_a="Huachipato", fecha="2026-12-10")
        for filas in ((fin, de_nuevo), (de_nuevo, fin)):
            self.assertIn("Juan Pérez", [x["j"] for x in self.lista(*filas)["Huachipato"]])
        self.assertNotIn("Juan Pérez", [x["j"] for x in self.lista(fin, de_nuevo | {"estado": "por confirmar"})["Huachipato"]])
        se_va = fila(tipo="libre", llega_a="Cobresal", fecha="2026-12-20")
        for filas in ((fila(tipo="retorno", sale_de="San Luis", llega_a="Huachipato", fecha="2026-12-10"), se_va), (fin, de_nuevo, se_va)):
            self.assertNotIn("Juan Pérez", [x["j"] for x in self.lista(*filas)["Huachipato"]])

    def test_dos_del_mismo_nombre_en_el_mismo_equipo(self):
        d = self.lista(fila(jugador="Pedro Soto", sale_de="Ñublense", llega_a="Colo-Colo"))
        self.assertEqual([x["j"] for x in d["Ñublense"]], ["Pedro Soto", "Pedro Soto"])
        self.assertEqual(self.dudas, ["Pedro Soto (Ñublense)"])


class Historial(unittest.TestCase):
    def test_cuenta_desde_el_primero_en_orden_alfabetico(self):
        juegos = [("Ñublense", "Colo-Colo", 2, 0), ("Colo-Colo", "Ñublense", 1, 1), ("Colo-Colo", "Ñublense", 3, 0),
                  ("Ñublense", "Colo-Colo", 0, 1), ("Colo-Colo", "Ñublense", 0, 0), ("Ñublense", "Colo-Colo", 1, 2),
                  ("Colo-Colo", "Rangers", 9, 0)]
        p = pd.DataFrame(juegos, columns=["local", "visita", "gl", "gv"])
        p["fecha"] = pd.date_range("2020-01-01 20:00", periods=len(p), freq="100D", tz="UTC")
        h = exportar.historial(p, EQUIPOS)
        self.assertEqual(list(h["cruces"]), ["Colo-Colo|Ñublense"])
        c = h["cruces"]["Colo-Colo|Ñublense"]
        self.assertEqual((c["g"], c["e"], c["p"], len(c["ultimos"])), (3, 2, 1, 5))
        self.assertEqual((c["ultimos"][0]["local"], c["ultimos"][0]["gl"], c["ultimos"][0]["gv"]), ("Ñublense", 1, 2))


if __name__ == "__main__":
    unittest.main()
