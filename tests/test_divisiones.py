"""Pruebas de Primera B y Copa Chile con datos ficticios (sin red, en una base temporal).

Uso:
    python tests/test_divisiones.py
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

CARPETA = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{CARPETA.name}/prueba.db"   # antes de importar db: nunca la base real
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import numpy as np
import pandas as pd

import primera_b
from divisiones import ModeloDivisiones, cargar_otros
from modelo import ModeloDixonColes, cargar_partidos

PAGINA = """
{| class="wikitable"
! colspan=6 | Fecha 4
|-
! width=120 | Local
! Resultado
! Visita
! Estadio
! Fecha
! Hora
|-
|bgcolor=#def|'''[[Rangers de Talca|Rangers]]
|2 - 1
|San Luis de Quillota
|Fiscal
|rowspan=2|5 de marzo
|18:00
|-
|Cobreloa
|0 - 3{{refn|group=n|Resultado por secretaría.}}
|Santiago Morning
|Zorros del Desierto
|20:30
|-
|San Marcos de Arica
| 0 - 3
|Barnechea
|Carlos Dittborn
|6 de enero de 2022
|12:00
|-
|Cobreloa
| # - #
|San Marcos de Arica
|Zorros del Desierto
|
|12:00
|-
|Deportes Copiapó
|''Cancelado''
|Magallanes
|Luis Valenzuela
|7 de marzo
|12:00
|}
"""


def evento(id, local, visita, gl, gv, estado="STATUS_FULL_TIME", periodo=2):
    return {"id": str(id), "name": f"{local}-{visita}", "date": "2021-06-01T20:00Z", "season": {"year": 2021, "slug": "final"},
            "competitions": [{"status": {"period": periodo, "type": {"name": estado, "completed": True}}, "competitors": [
                {"homeAway": "home", "score": str(gl), "team": {"displayName": local}},
                {"homeAway": "away", "score": str(gv), "team": {"displayName": visita}}]}]}


class Datos(unittest.TestCase):
    def test_pagina(self):
        p = primera_b.leer_temporada(PAGINA, 2021)
        self.assertEqual(list(p.itertuples(index=False, name=None)), [
            (4, "Rangers", "San Luis", 2, 1, "2021-03-05"),
            (4, "Cobreloa", "Santiago Morning", 0, 3, "2021-03-05"),
            (4, "San Marcos de Arica", "Barnechea", 2, 1, "2022-01-06"),     # resultado de cancha y año escrito
            (4, "Cobreloa", "San Marcos de Arica", 1, 0, "2021-03-05"),      # sin día: el más frecuente de la jornada
        ])

    def test_copa(self):
        eventos = [evento(1, "Colo Colo", "Rangers", 1, 1, "STATUS_FINAL_PEN", 5), evento(656803, "San Luis", "Everton", 0, 2),
                   evento(3, "Colo Colo", "Everton", 1, 0), evento(4, "Rangers", "San Luis", 1, 0), evento(5, "Colo Colo", "Aficionados", 9, 0)]
        p = primera_b.leer_copa(eventos, {2021: {"Colo-Colo": 1, "Everton": 1, "Rangers": 2, "San Luis": 2}})
        columnas = ["local", "visita", "gl", "gv", "division_local", "division_visita", "neutral"]
        self.assertEqual(p[columnas].values.tolist(), [["Colo-Colo", "Rangers", 1, 1, 1, 2, 0], ["San Luis", "Everton", 0, 2, 2, 1, 1]])
        with self.assertRaises(SystemExit):
            primera_b.leer_copa([evento(6, "Colo Colo", "Rangers", 2, 1, periodo=4)], {2021: {"Colo-Colo": 1, "Rangers": 2}})


def simulados(nivel=0.4, n=16, vueltas=6, copa=400, semilla=0):
    """Dos divisiones con fuerzas conocidas: (Primera, otros)."""
    rng = np.random.default_rng(semilla)
    equipos = {1: [f"P{i}" for i in range(n)], 2: [f"B{i}" for i in range(n)]}
    att = {e: rng.normal(-nivel * (d - 1), 0.15) for d in equipos for e in equipos[d]}
    dfn = {e: rng.normal(nivel * (d - 1), 0.15) for d in equipos for e in equipos[d]}
    liga = {d: [(l, v, d, d) for _ in range(vueltas) for l in equipos[d] for v in equipos[d] if l != v] for d in equipos}
    cruces = [(rng.choice(equipos[a]), rng.choice(equipos[3 - a]), a, 3 - a) for a in rng.integers(1, 3, copa)]

    def jugar(partidos):
        lam = np.array([[np.exp(0.1 + 0.3 + att[l] + dfn[v]), np.exp(0.1 + att[v] + dfn[l])] for l, v, *_ in partidos])
        d = pd.DataFrame(partidos, columns=["local", "visita", "division_local", "division_visita"])
        return d.assign(gl=rng.poisson(lam[:, 0]), gv=rng.poisson(lam[:, 1]), temporada=2025, neutral=0,
                        fecha=pd.Timestamp("2025-06-01", tz="UTC"))
    return jugar(liga[1]), jugar(liga[2] + cruces)


class Modelo(unittest.TestCase):
    def test_recupera_el_nivel(self):
        modelos = [ModeloDivisiones().entrenar(*simulados(semilla=s)) for s in range(20)]
        self.assertAlmostEqual(np.mean([m.nivel for m in modelos]), 0.4, delta=0.04)   # una sola semilla varía ±0.05
        m = modelos[0]
        self.assertEqual((m.en_b["P0"], m.en_b["B0"]), (0.0, 1.0))

    def test_sin_otros_es_el_modelo_del_proyecto(self):
        primera, otros = simulados()
        a, b = ModeloDixonColes().entrenar(primera), ModeloDivisiones().entrenar(primera, otros.iloc[:0])
        for l, v in [("P0", "P1"), ("P5", "P9")]:
            np.testing.assert_allclose(a.probabilidades(l, v), b.probabilidades(l, v), atol=1e-3)

    def test_no_entran_en_lo_que_es_solo_primera(self):
        from db import guardar, guardar_otros
        guardar([(1, 265, 2025, "2025-03-01T12:00:00+00:00", None, "FT", "Everton", "Colo-Colo", 1, 0)])
        guardar_otros([(2, "Primera B", 2025, "2025-03-01T12:00:00+00:00", "Fecha 1", 2, 2, 0, "Rangers", "San Luis", 3, 0)])
        self.assertEqual(len(cargar_otros()), 1)
        self.assertEqual(cargar_partidos(con_secretaria=True)["local"].tolist(), ["Everton"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
