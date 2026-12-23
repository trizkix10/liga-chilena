"""Importa la Primera B 2017–2026 y los cruces de Copa Chile entre Primera y Primera B.

  - Primera B: páginas de cada temporada en Wikipedia en español ("Contribuyentes de Wikipedia", licencia
    CC BY-SA 4.0), cada una en una revisión fija (REVISIONES). Solo la fase regular, sin liguilla.
  - Copa Chile: API pública de ESPN, con el marcador de los 90 minutos (los penales vienen aparte y no hubo alargue).

Los partidos se descargan, no se guardan en este repositorio. Van a la tabla `otros_partidos`, separada de la de
Primera, y sirven solo para comparar y entrenar modelos (src/divisiones.py). Se usa siempre el resultado de cancha.

Uso:
    python src/primera_b.py importar    # necesita Primera 2017–2026 en la base (src/historica.py)
"""
import hashlib
import re
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

from db import descripcion, guardar_otros
from nombres import NOMBRES, canonico, clave

REVISIONES = {   # temporada: revisión de la página (https://es.wikipedia.org/w/index.php?oldid=...)
    2017: 176104790, 2018: 176582110, 2019: 174797494, 2020: 174797519, 2021: 176582112,
    2022: 176060792, 2023: 176425186, 2024: 172616349, 2025: 173802802, 2026: 176768105,
}
URL_WIKI = "https://es.wikipedia.org/w/api.php"
URL_COPA = "https://site.api.espn.com/apis/site/v2/sports/soccer/chi.copa_chi/scoreboard"
ESPERADOS = {   # temporada: (Primera B, Copa Chile); en 2020 no hubo Copa y 2019 se suspendió
    2017: (120, 44), 2018: (240, 36), 2019: (213, 38), 2020: (210, 0), 2021: (240, 30),
    2022: (272, 25), 2023: (240, 14), 2024: (236, 24), 2025: (240, 68), 2026: (240, 76),
}
# Huella de los partidos con los que se midió el modelo. Wikipedia está fija; ESPN podría cambiar un dato sin avisar.
HUELLA = "d84f48ac1a4244dc"
ID_BASE = 2 * 10**15   # ids de Primera B; los de Copa Chile son los de ESPN en negativo

# Resultado de cancha cuando la página trae otro (temporada, local, visita).
MARCADORES = {
    # San Marcos 2021: la página ya trae el resultado de cancha de los demás partidos sancionados.
    (2021, "San Marcos de Arica", "Barnechea"): (2, 1),         # la página: 0-3 por el castigo al técnico
    (2021, "Cobreloa", "San Marcos de Arica"): (1, 0),          # la página: sin marcador (sanción a ambos)
    (2023, "La Serena", "Deportes Iquique"): (0, 0),            # la página: 0-3 por jugador inhabilitado
    # La página dice 2-1, pero su propia tabla de posiciones, la versión en inglés y API-Football dan 1-0.
    (2024, "La Serena", "Santiago Morning"): (1, 0),
}
# No se jugaron: 0-3 administrativos de Barnechea y de Santiago Wanderers.
NO_JUGADOS = {
    (2024, "Barnechea", "Deportes Recoleta"), (2024, "Rangers", "Barnechea"), (2024, "Barnechea", "La Serena"),
    (2024, "Santiago Wanderers", "U. de Concepción"),
}
# ESPN no marca las canchas neutrales. Criterio: estadio fuera de la región del local y donde el local no jugó
# ningún partido de liga esa temporada. Los 40 cruces sin estadio (38 de 2019 y 2 de 2026) quedan con localía.
NEUTRALES = {
    656803,      # 2022 Unión Española–Magallanes, final en Rancagua
    706051,      # 2024 U. Católica–Santiago Wanderers, en Rancagua
    717723,      # 2024 Magallanes–Colo-Colo, en Talca
    731351,      # 2025 U. de Chile–Santiago Morning, en La Serena
    731365,      # 2025 Magallanes–U. de Chile, en Quillota
    731373,      # 2025 U. La Calera–San Luis, en Santiago
    735963,      # 2025 Curicó Unido–U. de Chile, en Talcahuano
    401881695,   # 2026 Santiago Wanderers–U. La Calera, en Santiago
}
MESES = {m: i for i, m in enumerate(("enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre "
                                     "diciembre").split(), 1)}


# ---------------------------------------------------------------- Wikipedia
def limpiar(celda: str) -> str:
    """Texto visible de una celda de wikitexto."""
    c = re.sub(r"\{\{Enlace roto\|1=(\[[^\]]*\]).*?\}\}", r"\1", celda, flags=re.S)
    c = re.sub(r"<ref[^>]*/>|<ref.*?</ref>", "", c, flags=re.S)
    c = re.sub(r"\[\[(?:Archivo|File|Imagen):[^\]]*\]\]", "", c)
    c = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", c)
    c = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", c)
    c = re.sub(r"<[^>]+>", "", re.sub(r"\{\{[^{}]*\}\}", "", c))
    return c.replace("'''", "").replace("''", "").replace("&nbsp;", " ").strip()


def tablas(wikitexto: str) -> list[list[list[str]]]:
    """Las tablas del artículo como listas de filas, con las celdas unidas (rowspan, colspan) ya repetidas."""
    salida = []
    for tabla in re.findall(r"^\{\|.*?^\|\}", wikitexto, re.S | re.M):
        filas, abiertas = [], {}   # abiertas: columna -> (texto, filas que le quedan)
        for bloque in re.split(r"^\|-.*$", tabla, flags=re.M):
            celdas = []
            for linea in re.split(r"\n(?=[|!])", bloque):
                if linea[:1] not in ("|", "!") or linea.startswith("|}"):
                    continue
                for c in re.split(r"\|\||!!", linea[1:]):
                    m = re.match(r"^([^\[{|]*?[=%][^\[{|]*)\|(?!\|)(.*)$", c, re.S)
                    atributos, c = m.groups() if m else ("", c)
                    n = [int(x[1]) if (x := re.search(rf'{a}\s*=\s*"?(\d+)', atributos)) else 1 for a in ("rowspan", "colspan")]
                    celdas.append((limpiar(c), *n))
            if not celdas:
                continue
            fila = []
            while celdas or len(fila) in abiertas:
                j = len(fila)
                if j in abiertas:
                    texto, quedan = abiertas.pop(j)
                    fila.append(texto)
                    if quedan > 1:
                        abiertas[j] = (texto, quedan - 1)
                    continue
                texto, alto, ancho = celdas.pop(0)
                for k in range(j, j + ancho):
                    fila.append(texto)
                    if alto > 1:
                        abiertas[k] = (texto, alto - 1)
            filas.append(fila)
        salida.append(filas)
    return salida


def leer_temporada(wikitexto: str, temporada: int) -> pd.DataFrame:
    """Partidos de la fase regular: ronda, local, visita, gl, gv y fecha (AAAA-MM-DD)."""
    filas = []
    for tabla in tablas(wikitexto):
        cabecera = next((f for f in tabla if "Local" in f and any(c.startswith("Resultado") for c in f)), None)
        ronda = next((int(m[1]) for f in tabla for c in f if (m := re.match(r"Fecha (\d+)", c))), None)
        if cabecera is None or ronda is None:
            continue
        def columna(titulo: str) -> int:
            return next(i for i, c in enumerate(cabecera) if c.startswith(titulo))
        i_local, i_res, i_visita, i_fecha = map(columna, ("Local", "Resultado", "Visita", "Fecha"))
        for f in tabla:
            if len(f) <= i_visita or not re.match(r"^(\d+|#)\s*[-–:]\s*(\d+|#)", f[i_res]):
                continue
            partido = (temporada, canonico(f[i_local]), canonico(f[i_visita]))
            if partido in NO_JUGADOS:
                continue
            marcador = MARCADORES.get(partido) or tuple(map(int, re.findall(r"\d+", f[i_res])[:2]))
            dia = re.search(r"(\d{1,2}).? de (\w+)(?: de (\d{4}))?", f[i_fecha] if len(f) > i_fecha else "")
            fecha = f"{int(dia[3] or temporada)}-{MESES[dia[2].lower()]:02d}-{int(dia[1]):02d}" if dia else None
            filas.append((ronda, *partido[1:], *marcador, fecha))
    p = pd.DataFrame(filas, columns=["ronda", "local", "visita", "gl", "gv", "fecha"]).drop_duplicates(["local", "visita"])
    # Tres partidos de 2020 no traen el día: se usa el más frecuente de su jornada.
    return p.assign(fecha=p["fecha"].fillna(p.groupby("ronda")["fecha"].transform(lambda s: s.mode().iloc[0])))


def paginas() -> dict[int, str]:
    r = requests.get(URL_WIKI, headers={"User-Agent": "descarga-datos-futbol/1.0 (python-requests)"}, timeout=60, params={
        "action": "query", "format": "json", "prop": "revisions", "rvprop": "ids|content", "rvslots": "main",
        "revids": "|".join(map(str, REVISIONES.values()))})
    r.raise_for_status()
    por_revision = {v["revid"]: v["slots"]["main"]["*"] for p in r.json()["query"]["pages"].values() for v in p["revisions"]}
    return {t: por_revision[rev] for t, rev in REVISIONES.items()}


# ---------------------------------------------------------------- Copa Chile
def eventos_copa() -> list[dict]:
    def mes(m: str) -> list[dict]:
        r = requests.get(URL_COPA, params={"dates": m}, timeout=60)
        r.raise_for_status()
        return r.json().get("events", [])
    meses = [f"{t}{m:02d}" for t in REVISIONES if t != 2020 for m in range(1, 13)]
    with ThreadPoolExecutor(4) as hilos:
        return [e for lista in hilos.map(mes, meses) for e in lista]


def leer_copa(eventos: list[dict], divisiones: dict[int, dict[str, int]]) -> pd.DataFrame:
    """Los cruces entre un equipo de Primera y uno de Primera B de esa temporada."""
    filas = []
    for e in eventos:
        comp, temporada = e["competitions"][0], e["season"]["year"]
        lado = {c["homeAway"]: c for c in comp["competitors"]}
        claves = [clave(lado[x]["team"]["displayName"]) for x in ("home", "away")]
        if not all(k in NOMBRES for k in claves) or not comp["status"]["type"]["completed"]:
            continue
        local, visita = (NOMBRES[k] for k in claves)
        div = divisiones[temporada]
        if {div.get(local), div.get(visita)} != {1, 2}:
            continue
        if comp["status"].get("period") in (3, 4):
            sys.exit(f"{e['name']} ({e['date'][:10]}) tuvo alargue: falta su marcador de los 90 minutos.")
        filas.append((-int(e["id"]), temporada, pd.Timestamp(e["date"]).isoformat(), e["season"].get("slug"), div[local],
                      div[visita], int(int(e["id"]) in NEUTRALES), local, visita, int(lado["home"]["score"]), int(lado["away"]["score"])))
    return pd.DataFrame(filas, columns=["id", "temporada", "fecha", "ronda", "division_local", "division_visita", "neutral",
                                        "local", "visita", "gl", "gv"]).assign(competencia="Copa Chile")


# ---------------------------------------------------------------- todo junto
def reunir(textos: dict[int, str], eventos: list[dict], primera: dict[int, set[str]]) -> pd.DataFrame:
    """primera: equipos de Primera por temporada. Devuelve las filas de la tabla otros_partidos."""
    liga = pd.concat([leer_temporada(x, t).assign(temporada=t) for t, x in textos.items()], ignore_index=True)
    divisiones = {t: {e: 1 for e in primera[t]} | {e: 2 for e in g["local"]} for t, g in liga.groupby("temporada")}
    for t in divisiones:
        if repetidos := primera[t] & set(liga.loc[liga["temporada"] == t, "local"]):
            sys.exit(f"Equipos en las dos divisiones en {t}: {sorted(repetidos)}")
    liga = liga.assign(competencia="Primera B", division_local=2, division_visita=2, neutral=0,
                       id=[ID_BASE + t * 10**10 + zlib.crc32(f"{l}|{v}".encode())
                           for t, l, v in zip(liga["temporada"], liga["local"], liga["visita"])],
                       ronda="Fecha " + liga["ronda"].astype(str), fecha=liga["fecha"] + "T12:00:00+00:00")
    return pd.concat([liga, leer_copa(eventos, divisiones)], ignore_index=True)


def huella(p: pd.DataFrame) -> str:
    columnas = ["temporada", "fecha", "local", "visita", "gl", "gv", "neutral"]
    return hashlib.sha256(p[columnas].sort_values(columnas).to_csv(index=False).encode()).hexdigest()[:16]


def importar() -> None:
    from modelo import cargar_partidos, temporadas_por_equipo
    primera = temporadas_por_equipo(cargar_partidos())
    if faltan := [t for t in REVISIONES if t not in primera]:
        sys.exit(f"Falta Primera {faltan} en la base (mira «Descargar datos» en docs/uso.md).")
    p = reunir(paginas(), eventos_copa(), primera)
    conteo = {t: (int((g["competencia"] == "Primera B").sum()), int((g["competencia"] == "Copa Chile").sum()))
              for t, g in p.groupby("temporada")}
    if conteo != ESPERADOS or huella(p) != HUELLA:
        sys.exit(f"Los datos cambiaron respecto de los que se usaron para medir el modelo. No guardé nada.\n"
                 f"  Partidos (Primera B, Copa): {conteo}\n  Huella: {huella(p)}, esperaba {HUELLA}")
    from db import COLUMNAS_OTROS
    guardar_otros(list(p[COLUMNAS_OTROS].astype(object).itertuples(index=False, name=None)))
    print(f"{len(p)} partidos en {descripcion()} (tabla otros_partidos): {p['competencia'].value_counts().to_dict()}")


if __name__ == "__main__":
    if sys.argv[1:] == ["importar"]:
        try:
            importar()
        except requests.RequestException as e:
            sys.exit(f"No pude descargar los datos: {e}")
    else:
        print(__doc__)
