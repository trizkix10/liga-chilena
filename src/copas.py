"""Copas 2026 y camino a Primera de los ascendidos: contenido solo informativo de la página.

Genera web/copas.js con la Copa Chile desde octavos, la Supercopa, la definición a Copa Libertadores y los partidos
2026 de Cobreloa y San Luis en Primera B. Estos partidos no entran en la base de datos: no cuentan para la tabla, la
simulación, los goleadores ni el modelo. Como ya terminaron, ./actualizar.sh no los vuelve a descargar.

Fuente: Wikipedia en español ("Contribuyentes de Wikipedia"), licencia CC BY-SA 4.0, siempre en la misma revisión.
Los marcadores de las copas se comparan con la API pública de ESPN antes de guardar.

Uso:
    python src/copas.py importar
"""
import json
import re
import sys
from pathlib import Path

import pandas as pd
import requests

from nombres import canonico
from primera_b import MESES, URL_COPA, URL_WIKI, limpiar

RUTA = Path(__file__).resolve().parent.parent / "web" / "copas.js"
ASCENDIDOS = ["Cobreloa", "San Luis"]   # del torneo 2026: si un fallo cambia los de 2027, esta historia no cambia
REVISIONES = {   # página: (revisión, etapa de sus partidos)
    "Anexo:Octavos de final de la Copa Chile 2026": (176679164, "Octavos de final"),
    "Anexo:Cuartos de final de la Copa Chile 2026": (176588014, "Cuartos de final"),
    "Anexo:Semifinales de la Copa Chile 2026": (176701741, "Semifinales"),
    "Anexo:Final de la Copa Chile 2026": (176769916, "Final"),
    "Supercopa de Chile 2026": (176803519, "Supercopa"),
    "Definición Pre-Libertadores 2026 (Chile)": (176773023, "Definición a Copa Libertadores"),
    "Anexo:Liga de Ascenso de Chile 2026 - Detalle de resultados": (176632412, "Fase regular"),
    "Liga de Ascenso de Chile 2026": (176768105, "Final por el título"),
    "Anexo:Play-offs - Liga de Ascenso 2026": (176738615, "Liguilla"),
}
ESPERADOS = {"Octavos de final": 16, "Cuartos de final": 8, "Semifinales": 4, "Final": 1, "Supercopa": 3,
             "Definición a Copa Libertadores": 1, "Fase regular": 240, "Final por el título": 1, "Liguilla": 12}
COPA_CHILE = ["Octavos de final", "Cuartos de final", "Semifinales", "Final"]
ESPN_SUPERCOPA = "https://site.api.espn.com/apis/site/v2/sports/soccer/chi.super_cup/scoreboard"
# Fechas que la página no trae o trae distintas del sitio oficial (campeonatochileno.cl): (etapa, local, visita).
FECHAS = {
    ("Octavos de final", "Everton", "U. de Chile"): "2026-09-24",
    ("Fase regular", "Rangers", "San Luis"): "2026-03-08",   # la página: 9 de marzo
}
NOTAS = {
    ("Octavos de final", "Everton", "U. de Chile"):
        "Suspendido a los 82 minutos el 24 de septiembre; los minutos que faltaban se jugaron el 27.",
}


def leer_partidos(wikitexto: str, etapa: str) -> list[dict]:
    """Los partidos de las plantillas {{Partido}} de una página, en orden de fecha. Los penales van aparte."""
    partidos, liguilla = [], ["Cuartos de final"] * 6 + ["Semifinal"] * 4 + ["Final"] * 2
    for plantilla in re.findall(r"\{\{Partido\s*\n(.*?)\n\}\}", wikitexto, re.S):
        c = dict(re.findall(r"^\s*\|\s*([^=|\n]+?)\s*=[ \t]*(.*?)\s*$", plantilla, re.M))
        local, visita = (canonico(limpiar(c[x])) for x in ("local", "visita"))
        clave = (etapa, local, visita)
        if m := re.search(r"\{\{fecha\|(\d+)\|(\d+)\|(\d+)", c["fecha"]):
            dia, mes, anio = map(int, m.groups())
        elif m := re.search(r"(\d+) de (\w+) de (\d+)", c["fecha"]):
            dia, mes, anio = int(m[1]), MESES[m[2].lower()], int(m[3])
        elif clave not in FECHAS:
            raise ValueError(f"Sin fecha: {clave}")
        gl, gv = map(int, re.search(r"(\d+):(\d+)", c["resultado"]).groups())
        penales = re.search(r"(\d+):(\d+)", c.get("resultado penalti", ""))
        p = {"etapa": etapa, "fecha": FECHAS.get(clave) or f"{anio}-{mes:02d}-{dia:02d}", "local": local, "visita": visita,
             "gl": gl, "gv": gv, "penales": [int(x) for x in penales.groups()] if penales else None,
             "estadio": limpiar(c.get("estadio", "")) or None, "nota": NOTAS.get(clave)}
        if etapa == "Liguilla":
            p["etapa"] = f"Liguilla · {liguilla[len(partidos)]}"
        partidos.append(p)
    return sorted(partidos, key=lambda p: p["fecha"])


def ganador(p: dict) -> str | None:
    a, b = (p["gl"], p["gv"]) if p["gl"] != p["gv"] or not p["penales"] else p["penales"]
    return None if a == b else p["local"] if a > b else p["visita"]


def llaves(partidos: list[dict]) -> list[dict]:
    """Junta la ida y la vuelta de cada cruce: marcador global, penales y quién pasa."""
    cruces = {}
    for p in partidos:
        cruces.setdefault((p["etapa"], frozenset((p["local"], p["visita"]))), []).append(p)
    salida = []
    for (etapa, _), ps in cruces.items():
        a, b = ps[-1]["local"], ps[-1]["visita"]   # el orden de la vuelta, que es donde se patean los penales
        goles = [sum(p["gl"] if p["local"] == x else p["gv"] for p in ps) for x in (a, b)]
        penales = ps[-1]["penales"]
        x, y = penales or goles
        salida.append({"etapa": etapa, "equipos": [a, b], "global": goles, "penales": penales,
                       "pasa": None if x == y else a if x > y else b, "partidos": ps})
    return salida


def camino(partidos: list[dict], equipo: str) -> dict:
    """Los partidos de un equipo, con su resultado (G, E o P en los 90 minutos) y el resumen de la fase regular."""
    suyos = []
    for p in partidos:
        if equipo in (p["local"], p["visita"]):
            f, c = (p["gl"], p["gv"]) if p["local"] == equipo else (p["gv"], p["gl"])
            suyos.append({**p, "resultado": "G" if f > c else "E" if f == c else "P", "ganador": ganador(p)})
    regular = [p for p in suyos if p["etapa"] == "Fase regular"]
    g, e, d = (sum(p["resultado"] == r for p in regular) for r in "GEP")
    gf = sum(p["gl"] if p["local"] == equipo else p["gv"] for p in regular)
    gc = sum(p["gv"] if p["local"] == equipo else p["gl"] for p in regular)
    return {"equipo": equipo, "resumen": {"pj": len(regular), "g": g, "e": e, "p": d, "gf": gf, "gc": gc, "pts": 3 * g + e},
            "partidos": suyos}


def armar(textos: dict[str, str]) -> dict:
    """textos: página -> wikitexto."""
    por_etapa = {etapa: leer_partidos(textos[pagina], etapa) for pagina, (_, etapa) in REVISIONES.items()}
    if (conteo := {e: len(ps) for e, ps in por_etapa.items()}) != ESPERADOS:
        raise ValueError(f"Cambió la cantidad de partidos: {conteo}")
    primera_b = sorted(por_etapa["Fase regular"] + por_etapa["Final por el título"] + por_etapa["Liguilla"],
                       key=lambda p: p["fecha"])
    supercopa = [{**p, "etapa": "Final" if i == 2 else "Semifinal"} for i, p in enumerate(por_etapa["Supercopa"])]
    return {
        "temporada": 2026,
        "copa_chile": llaves([p for e in COPA_CHILE for p in por_etapa[e]]),
        "supercopa": llaves(supercopa),
        "libertadores": llaves(por_etapa["Definición a Copa Libertadores"]),
        "camino": [camino(primera_b, e) for e in ASCENDIDOS],
        "fuentes": [{"pagina": p, "url": f"https://es.wikipedia.org/w/index.php?oldid={r}"} for p, (r, _) in REVISIONES.items()],
    }


def comparar_espn(partidos: list[dict], eventos: list[dict]) -> list[str]:
    """Marcadores de las copas que no están igual en ESPN."""
    def tupla(e: dict) -> tuple:
        lado = {c["homeAway"]: c for c in e["competitions"][0]["competitors"]}
        h, a = lado["home"], lado["away"]
        penales = (h["shootoutScore"], a["shootoutScore"]) if h.get("shootoutScore") is not None else None
        return canonico(h["team"]["displayName"]), canonico(a["team"]["displayName"]), int(h["score"]), int(a["score"]), penales
    espn = {tupla(e) for e in eventos if e["competitions"][0]["status"]["type"]["completed"]}
    return [f"{p['local']} {p['gl']}-{p['gv']} {p['visita']}" for p in partidos
            if (p["local"], p["visita"], p["gl"], p["gv"], tuple(p["penales"]) if p["penales"] else None) not in espn]


def pedir(url: str, **params) -> dict:
    r = requests.get(url, params=params, timeout=60, headers={"User-Agent": "descarga-datos-futbol/1.0 (python-requests)"})
    r.raise_for_status()
    return r.json()


def importar() -> None:
    respuesta = pedir(URL_WIKI, action="query", format="json", prop="revisions", rvprop="ids|content", rvslots="main",
                      revids="|".join(str(r) for r, _ in REVISIONES.values()))
    textos = {p["title"]: p["revisions"][0]["slots"]["main"]["*"] for p in respuesta["query"]["pages"].values()}
    datos = armar(textos)
    copas = [p for k in ("copa_chile", "supercopa") for ll in datos[k] for p in ll["partidos"]]
    meses = sorted({p["fecha"][:7].replace("-", "") for p in copas})
    eventos = [e for url in (URL_COPA, ESPN_SUPERCOPA) for m in meses for e in pedir(url, dates=m, limit=300).get("events", [])]
    if distintos := comparar_espn(copas, eventos):
        sys.exit(f"Estos marcadores no coinciden con ESPN; no guardé nada: {distintos}")
    datos["generado"] = pd.Timestamp.now(tz="America/Santiago").strftime("%Y-%m-%d")
    RUTA.write_text("// Datos de Wikipedia en español (CC BY-SA 4.0). Se genera con: python src/copas.py importar\n"
                    f"window.COPAS = {json.dumps(datos, ensure_ascii=False, indent=1)};\n", encoding="utf-8")
    print(f"{RUTA.name}: {len(copas) + 1} partidos de copas y {sum(len(c['partidos']) for c in datos['camino'])} filas del "
          f"camino a Primera. Los {len(copas)} de Copa Chile y Supercopa coinciden con ESPN.")


if __name__ == "__main__":
    if sys.argv[1:] == ["importar"]:
        try:
            importar()
        except requests.RequestException as e:
            sys.exit(f"No pude descargar los datos: {e}")
    else:
        print(__doc__)
