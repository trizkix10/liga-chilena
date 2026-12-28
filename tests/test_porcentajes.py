"""Los tres porcentajes de cada cruce suman 100, en la página y en Python, sin alejarse del valor real.

La página se prueba con su propio código: se saca de web/index.html y se corre con Node o, en un Mac sin Node, con osascript.

Uso:
    python tests/test_porcentajes.py
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from itertools import permutations
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

from porcentajes import repartir

PAGINA = (RAIZ / "web" / "index.html").read_text(encoding="utf-8")
DATOS = (RAIZ / "web" / "datos.js").read_text(encoding="utf-8")


def _funcion(nombre: str) -> str:
    """El código de una función de la página, desde su primera línea hasta la llave que la cierra."""
    return re.search(rf"^  function {nombre}\(.*?^  }}$", PAGINA, re.M | re.S).group(0)


def correr_js(codigo: str):
    """Corre `codigo`, que termina devolviendo un JSON, y entrega lo que devolvió."""
    codigo = "(function () {" + codigo + "})()"
    if shutil.which("node"):
        orden = ["node", "-e", "process.stdout.write(eval(require('fs').readFileSync(0, 'utf8')))"]
    elif shutil.which("osascript"):
        orden = ["osascript", "-l", "JavaScript", "-"]
    else:
        raise unittest.SkipTest("falta Node para correr el código de la página")
    return json.loads(subprocess.run(orden, input=codigo, capture_output=True, encoding="utf-8", check=True, timeout=60).stdout)


def _cruces_de_la_pagina() -> list[dict]:
    codigo = DATOS + "\nconst D = DATOS;\n" + "\n".join(_funcion(f) for f in ("poisson", "tau", "predecir", "enteros")) + """
    const equipos = Object.keys(D.fuerzas), filas = [];
    for (const L of equipos) for (const V of equipos) if (L !== V) {
      const r = predecir(L, V), p = [r.pL, r.pE, r.pV];
      filas.push({ local: L, visita: V, p, cien: enteros(p) });
    }
    return JSON.stringify(filas);"""
    return correr_js(codigo)


class Suman100(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cruces = _cruces_de_la_pagina()

    def test_los_240_cruces(self):
        self.assertEqual(len(self.cruces), 240)
        self.assertEqual(len({(c["local"], c["visita"]) for c in self.cruces}), 240)
        for c in self.cruces:
            with self.subTest(cruce=f"{c['local']} - {c['visita']}"):
                self.assertEqual(sum(c["cien"]), 100)
                for n, p in zip(c["cien"], c["p"]):
                    self.assertEqual(n, int(n))
                    self.assertLess(abs(n - 100 * p), 1)

    def test_python_da_lo_mismo_que_la_pagina(self):
        for c in self.cruces:
            self.assertEqual(repartir(c["p"]), c["cien"], c)

    def test_nunca_se_invierte_el_orden(self):
        for c in self.cruces:
            for i, j in permutations(range(3), 2):
                if c["p"][i] > c["p"][j]:
                    self.assertGreaterEqual(c["cien"][i], c["cien"][j], c)


class Repartir(unittest.TestCase):
    def test_lo_que_falta_va_al_decimal_mas_alto(self):
        self.assertEqual(repartir([0.344, 0.232, 0.424]), [35, 23, 42])    # redondeando cada uno: 34 + 23 + 42 = 99
        self.assertEqual(repartir([0.336, 0.227, 0.437]), [33, 23, 44])    # redondeando cada uno: 34 + 23 + 44 = 101

    def test_casos_limite(self):
        self.assertEqual(repartir([1 / 3, 1 / 3, 1 / 3]), [34, 33, 33])
        self.assertEqual(repartir([0.29, 0.57, 0.14]), [29, 57, 14])       # 0.29 * 100 = 28.999999999999996
        self.assertEqual(repartir([1.0, 0.0, 0.0]), [100, 0, 0])

    def test_con_un_decimal(self):
        partes = repartir([0.33333, 0.33333, 0.33334], 1)
        self.assertEqual(partes, [33.3, 33.3, 33.4])


if __name__ == "__main__":
    unittest.main()
