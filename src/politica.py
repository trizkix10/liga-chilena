"""Política de seguridad (CSP) de la página: el navegador solo ejecuta los scripts del proyecto y no pide nada a otros sitios.

Va en una etiqueta meta con la huella de cada script escrito en el HTML. Si cambias un <script> de web/index.html, la
huella deja de calzar y la página no funciona: corre esto antes de publicar. tests/test_politica.py lo comprueba.

Uso:
    python src/politica.py   # escribe la política en web/index.html y web/404.html
"""
import base64
import hashlib
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
PAGINAS = [WEB / "index.html", WEB / "404.html"]
ETIQUETA = re.compile(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">\n')
INICIO = '<meta charset="utf-8">\n'


def politica(html: str) -> str:
    huellas = [base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() for s in re.findall(r"<script>(.*?)</script>", html, re.S)]
    scripts = " ".join(["'self'", *(f"'sha256-{h}'" for h in huellas)]) if huellas else "'none'"
    return (f"default-src 'none'; script-src {scripts}; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
            "font-src 'self'; base-uri 'none'; form-action 'none'")


def aplicar(html: str) -> str:
    html = ETIQUETA.sub("", html)
    if INICIO not in html:
        raise ValueError("la página no tiene " + INICIO.strip())
    return html.replace(INICIO, f'{INICIO}<meta http-equiv="Content-Security-Policy" content="{politica(html)}">\n', 1)


if __name__ == "__main__":
    for ruta in PAGINAS:
        ruta.write_text(aplicar(ruta.read_text(encoding="utf-8")), encoding="utf-8")
        print(f"Listo: {ruta}")
