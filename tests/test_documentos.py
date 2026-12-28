"""Los enlaces entre el README y docs/ llevan a un archivo o a un título que existe. Sin red.

Uso:
    python tests/test_documentos.py
"""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PAGINAS = [RAIZ / "README.md", RAIZ / "LICENCIA-DATOS.md", *sorted((RAIZ / "docs").glob("*.md"))]


def sin_codigo(ruta: Path) -> str:
    return re.sub(r"^ *```.*?^ *```", "", ruta.read_text(encoding="utf-8"), flags=re.M | re.S)


def anclas(ruta: Path) -> set[str]:
    """Los títulos como los enlaza GitHub: en minúsculas, sin signos y con guiones."""
    return {re.sub(r"[^\w\- ]", "", t.lower()).strip().replace(" ", "-") for t in re.findall(r"^#+ (.+)$", sin_codigo(ruta), re.M)}


class Enlaces(unittest.TestCase):
    def test_llevan_a_algo_que_existe(self):
        for pagina in PAGINAS:
            for destino in re.findall(r"\]\(([^)\s]+)\)", sin_codigo(pagina)):
                if destino.startswith("http"):
                    continue
                archivo, _, ancla = destino.partition("#")
                ruta = (pagina.parent / archivo).resolve() if archivo else pagina
                with self.subTest(pagina=pagina.name, destino=destino):
                    self.assertTrue(ruta.exists())
                    if ancla:
                        self.assertIn(ancla, anclas(ruta))

    def test_todo_se_alcanza_desde_el_readme(self):
        readme = sin_codigo(PAGINAS[0])
        for pagina in PAGINAS[1:]:
            self.assertIn(f"({pagina.relative_to(RAIZ)})", readme)


if __name__ == "__main__":
    unittest.main()
