"""Rumores del mercado: revisa data/rumores.csv y data/rumores_historial.csv y los pasa a la página (web/rumores.js).

Van aparte de los fichajes. En src/ solo los lee noticias.py, para compararlos con lo que encuentra: no cambian los planteles, Quién marca, Comparar jugadores
ni el modelo.

data/rumores.csv, una fila por jugador y club al que iría:
    jugador, puesto, sale_de, llega_a, tipo (como en fichajes.csv), resumen (1 o 2 frases, con palabras propias),
    link_resumen (opcional: de dónde sale un dato del resumen que no está en el historial), revisado
data/rumores_historial.csv, una fila por cada cambio de nivel. Solo se agregan filas; el nivel actual es el de la última:
    jugador, llega_a, nivel, fecha (la de la noticia que lo sube o lo baja), detalle, link, origen, link_2, origen_2
    origen: quién dio la información. Si el medio cita a otro, va el citado; dos links con el mismo origen cuentan como uno.

Las reglas de cada nivel están en docs/uso.md.

Uso:
    python src/rumores.py validar             # columnas, equipos, niveles, historial y links (los abre todos)
    python src/rumores.py validar --sin-red   # lo mismo, sin abrir los links
    python src/rumores.py exportar            # valida sin red y genera web/rumores.js
"""
import csv
import json
import math
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import fichajes
from fichajes import ABRE_MERCADO, MEDIOS, RAIZ, VALORES, error_club, lo_jugado, nombres_medios, sitio
from fuentes import duenio, lugar, nombre_link
from nombres import clave_jugador
from torneo import ANTERIOR, TEMPORADA, equipos_torneo

RUMORES, HISTORIAL = RAIZ / "data" / "rumores.csv", RAIZ / "data" / "rumores_historial.csv"
SALIDA = RAIZ / "web" / "rumores.js"
COLUMNAS = {RUMORES.name: ["jugador", "puesto", "sale_de", "llega_a", "tipo", "resumen", "link_resumen", "revisado"],
            HISTORIAL.name: ["jugador", "llega_a", "nivel", "fecha", "detalle", "link", "origen", "link_2", "origen_2"]}
ABIERTOS = ("Suena", "Negocian", "Casi listo")
CERRADOS = ("Oficial", "Se cayó")
DOS_FUENTES = ("Negocian", "Casi listo")
MINIMO = 30          # casos cerrados que necesita un nivel para mostrar su porcentaje
Z95 = 1.959964


# ---------------------------------------------------------------- lectura
def leer_csv(ruta: Path) -> list[dict]:
    """Las filas del archivo, sin espacios sobrantes y con su número de línea."""
    with open(ruta, encoding="utf-8", newline="") as f:
        lector = csv.DictReader(f)
        if lector.fieldnames != COLUMNAS[ruta.name]:
            raise ValueError(f"{ruta.name}: las columnas deben ser {', '.join(COLUMNAS[ruta.name])}.")
        filas = []
        for fila in lector:
            if None in fila or None in fila.values():
                raise ValueError(f"{ruta.name}, línea {lector.line_num}: sobra o falta una coma. Si un texto lleva coma, va entre comillas.")
            filas.append({**{k: v.strip() for k, v in fila.items()}, "linea": lector.line_num})
    return filas


def quien(f: dict) -> tuple[str, str]:
    """Un rumor es un jugador y el club al que iría."""
    return clave_jugador(f["jugador"]), f["llega_a"]


def por_rumor(historial: list[dict]) -> dict[tuple[str, str], list[dict]]:
    pasos: dict[tuple[str, str], list[dict]] = {}
    for h in historial:
        pasos.setdefault(quien(h), []).append(h)
    return pasos


# ---------------------------------------------------------------- revisión
def leer_fecha(texto: str) -> date | None:
    try:
        d = date.fromisoformat(texto)
    except ValueError:
        return None
    return d if d.isoformat() == texto else None


LINK = r"https://[^\s/]+\.[^\s/]+(/\S*)?"


def error_medio(link: str) -> str | None:
    """Un rumor se apoya en un medio conocido o en una cuenta comprobada."""
    if not re.fullmatch(LINK, link):
        return f'"{link}" no es una dirección web (https://…)'
    return None if sitio(link) in MEDIOS or nombre_link(link) else fichajes.error_red(link) or f"{sitio(link)} no está en los medios conocidos (MEDIOS, en src/fichajes.py)"


def errores_paso(h: dict, antes: dict | None, hoy: date) -> list[str]:
    """Los errores de una fila del historial. `antes`: la fila anterior del mismo rumor."""
    malos = [f"falta {c}" for c in ("jugador", "llega_a", "detalle", "link", "origen") if not h[c]]
    if h["nivel"] not in ABIERTOS + CERRADOS:
        return malos + [f'nivel: "{h["nivel"]}" no vale; usa {", ".join(ABIERTOS + CERRADOS)}']
    fecha, previa = leer_fecha(h["fecha"]), leer_fecha(antes["fecha"]) if antes else None
    if fecha is None:
        malos.append(f'fecha: "{h["fecha"]}" debe ir como AAAA-MM-DD')
    elif fecha > hoy:
        malos.append(f"fecha: {fecha} todavía no llega")
    elif previa and fecha < previa:
        malos.append(f"fecha: {fecha} es anterior a la del nivel previo ({previa})")
    if h["nivel"] in CERRADOS and (antes is None or antes["nivel"] in CERRADOS):
        malos.append(f'"{h["nivel"]}" cierra un rumor abierto, y aquí no hay ninguno: un rumor se anota antes de saber cómo termina')
    if antes and antes["nivel"] == h["nivel"]:
        malos.append(f'ya estaba en "{h["nivel"]}": el historial solo lleva cambios de nivel')
    links = [(h[c], h[o]) for c, o in (("link", "origen"), ("link_2", "origen_2")) if h[c]]
    malos += [f'"{x}" no es una dirección web (https://…)' for x, _ in links if h["nivel"] not in ABIERTOS and not re.fullmatch(LINK, x)]
    if bool(h["link_2"]) != bool(h["origen_2"]):
        malos.append("link_2 y origen_2 van juntos")
    if h["nivel"] in ABIERTOS:
        malos += [error_medio(x) for x, _ in links if error_medio(x)]
        malos += [f"{nombre_link(x)} es de {de['nombre']}: ese es su origen" for x, o in links if (de := duenio(x)) and clave_jugador(o) != clave_jugador(de["nombre"])]
    if h["nivel"] in DOS_FUENTES:
        if len({lugar(x) for x, _ in links}) < 2:
            malos.append(f'"{h["nivel"]}" exige links de dos medios distintos')
        elif len({clave_jugador(o) for _, o in links}) < 2:
            malos.append(f'"{h["nivel"]}" exige dos fuentes distintas: los dos links citan a {h["origen"]}')
    return malos


def revisar(rumores: list[dict], historial: list[dict], oficiales: list[dict], equipos: list[str], hoy: date | None = None) -> list[str]:
    """Los errores de los dos archivos, uno por línea. `oficiales`: las filas de data/fichajes.csv."""
    hoy, errores, vistos, pasos = hoy or date.today(), [], {}, por_rumor(historial)
    for h_del_rumor in pasos.values():
        for antes, h in zip([None, *h_del_rumor], h_del_rumor):
            errores += [f"{HISTORIAL.name}, línea {h['linea']} ({h['jugador'] or 'sin nombre'}): {m}" for m in errores_paso(h, antes, hoy)]
    for r in rumores:
        k, malos = quien(r), [f"falta {c}" for c in ("jugador", "llega_a", "resumen", "revisado") if not r[c]]
        malos += [f'{c}: "{r[c]}" no vale; usa {", ".join(VALORES[c])}' for c in ("puesto", "tipo") if r[c] and r[c] not in VALORES[c]]
        malos += [e for c in ("sale_de", "llega_a") if r[c] and (e := error_club(r[c]))]
        if r["sale_de"] == r["llega_a"]:
            malos.append("sale y llega al mismo club")
        if len(re.findall(r"[.!?](?:\s|$)", re.sub(r"\bU\. ", "U ", r["resumen"]))) > 2:
            malos.append("el resumen lleva 1 o 2 frases")
        if r["link_resumen"] and (e := error_medio(r["link_resumen"])):
            malos.append(f"link_resumen: {e}")
        if (antes := vistos.setdefault(k, r["linea"])) != r["linea"]:
            malos.append(f"repetido: ya está en la línea {antes}")
        revisado, ultimo = leer_fecha(r["revisado"]), pasos[k][-1] if k in pasos else None
        if r["revisado"] and revisado is None:
            malos.append(f'revisado: "{r["revisado"]}" debe ir como AAAA-MM-DD')
        elif revisado and revisado > hoy:
            malos.append(f"revisado: {revisado} todavía no llega")
        if ultimo is None:
            malos.append(f"no tiene su nivel en {HISTORIAL.name}")
        elif (desde := leer_fecha(ultimo["fecha"])) is not None:
            if revisado and revisado < desde:
                malos.append("revisado es anterior al último cambio de nivel")
            malos += choques(r, ultimo["nivel"], desde, oficiales, equipos)
        errores += [f"{RUMORES.name}, línea {r['linea']} ({r['jugador'] or 'sin nombre'}): {m}" for m in malos]
    errores += [f"{HISTORIAL.name}, línea {h[0]['linea']} ({h[0]['jugador']}): su fila no está en {RUMORES.name}. Los que se cayeron no se borran"
                for k, h in pasos.items() if k not in vistos]
    return errores


def choques(r: dict, nivel: str, desde: date, oficiales: list[dict], equipos: list[str]) -> list[str]:
    """Lo que no calza entre un rumor y data/fichajes.csv. De otros mercados no se revisa: fichajes.csv empieza de cero cada año."""
    if nivel in CERRADOS and desde < ABRE_MERCADO:
        return []
    malos, suyos = [], [f for f in oficiales if clave_jugador(f["jugador"]) == quien(r)[0] and f["llega_a"]]
    aqui = [f for f in suyos if f["llega_a"] == r["llega_a"]]
    if nivel == "Oficial" and not any(f["estado"] == "oficial" for f in aqui):
        malos.append(f"está como Oficial, pero falta su fila oficial en {fichajes.FICHAJES.name}")
    if nivel == "Se cayó" and any(f["estado"] != "oficial" for f in aqui):
        malos.append(f"se cayó, pero sigue por confirmar en {fichajes.FICHAJES.name}: quita esa fila")
    if nivel in ABIERTOS:
        if desde < ABRE_MERCADO:
            malos.append('es de un mercado que ya cerró: anota "Se cayó" en el historial')
        if not {r["sale_de"], r["llega_a"]} & set(equipos):
            malos.append(f"ni sale_de ni llega_a es un equipo del torneo {TEMPORADA}")
        if any(f["estado"] == "oficial" for f in aqui):
            malos.append(f'ya es oficial en {fichajes.FICHAJES.name}: anota "Oficial" en el historial')
        elif otro := [f for f in suyos if f["estado"] == "oficial" and f["tipo"] != "retorno" and f not in aqui and f["fecha"] >= desde.isoformat()]:
            malos.append(f'firmó en {otro[0]["llega_a"]}: anota "Se cayó" en el historial')
    return malos


def reescrito(ruta: Path) -> str | None:
    """El historial solo crece: cada versión guardada en git tiene que ser el comienzo exacto del archivo de hoy."""
    def git(*orden: str) -> str:
        return subprocess.run(["git", *orden], cwd=ruta.parent, capture_output=True, encoding="utf-8", check=True).stdout
    try:
        versiones = git("log", "--format=%H", "--", ruta.name).split()
        hoy = ruta.read_text(encoding="utf-8").splitlines()
        for v in versiones:
            antes = git("show", f"{v}:./{ruta.name}").splitlines()
            if hoy[:len(antes)] != antes:
                linea = next((i for i, (a, b) in enumerate(zip(antes, hoy), 1) if a != b), len(hoy) + 1)
                return f"{ruta.name}, línea {linea}: cambia o borra algo guardado en el commit {v[:7]}. Al historial solo se le agregan filas al final"
    except (OSError, subprocess.CalledProcessError) as e:
        return f"{ruta.name}: no pude compararlo con lo guardado en git ({type(e).__name__})"
    return None


# ---------------------------------------------------------------- cuántos se cumplen
def casos(historial: list[dict]) -> list[list[dict]]:
    """Los rumores ya cerrados. Si uno se cae y más tarde vuelve a sonar, son dos casos."""
    cerrados = []
    for pasos in por_rumor(historial).values():
        caso = []
        for h in pasos:
            caso.append(h)
            if h["nivel"] in CERRADOS:
                cerrados.append(caso)
                caso = []
    return cerrados


def intervalo(k: int, n: int) -> tuple[float, float]:
    """Intervalo de Wilson del 95 % para k de n."""
    p, z = k / n, Z95
    medio, ancho = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (medio - ancho) / (1 + z * z / n)), min(1.0, (medio + ancho) / (1 + z * z / n)))


def cuenta(historial: list[dict]) -> dict[str, dict]:
    """De los casos cerrados que pasaron por cada nivel, cuántos terminaron en oficial."""
    salida = {}
    for nivel in ABIERTOS:
        suyos = [c for c in casos(historial) if any(h["nivel"] == nivel for h in c)]
        salida[nivel] = {"casos": len(suyos), "oficiales": sum(c[-1]["nivel"] == "Oficial" for c in suyos)}
    return salida


def porcentajes(historial: list[dict]) -> dict[str, dict | None]:
    """Lo que se puede mostrar: None mientras un nivel tenga menos de MINIMO casos cerrados."""
    return {nivel: None if c["casos"] < MINIMO else {**c, "p": round(c["oficiales"] / c["casos"], 4), "ic": [round(x, 4) for x in intervalo(c["oficiales"], c["casos"])]}
            for nivel, c in cuenta(historial).items()}


# ---------------------------------------------------------------- página
def armar(rumores: list[dict], historial: list[dict], temporada) -> dict:
    """Lo que lee la página: los rumores de este mercado, primero los más avanzados y los de cambio más reciente."""
    pasos, lista = por_rumor(historial), []
    for r in rumores:
        suyos = pasos[quien(r)]
        if suyos[-1]["fecha"] >= ABRE_MERCADO.isoformat():
            lista.append({"j": r["jugador"], "puesto": r["puesto"], "de": r["sale_de"], "a": r["llega_a"], "tipo": r["tipo"], "nivel": suyos[-1]["nivel"],
                          "resumen": r["resumen"], "link": r["link_resumen"], "revisado": r["revisado"], "g": lo_jugado(r, temporada),
                          "historia": [{"nivel": h["nivel"], "fecha": h["fecha"], "detalle": h["detalle"],
                                        "fuentes": [[h[c], h[o]] for c, o in (("link", "origen"), ("link_2", "origen_2")) if h[c]]} for h in suyos]})
    orden = {n: i for i, n in enumerate(("Casi listo", "Negocian", "Suena", *CERRADOS))}
    lista.sort(key=lambda r: clave_jugador(r["j"]))
    lista.sort(key=lambda r: r["historia"][-1]["fecha"], reverse=True)
    lista.sort(key=lambda r: orden[r["nivel"]])
    return {"revisado": max((r["revisado"] for r in lista), default=None), "minimo": MINIMO, "cumplidos": porcentajes(historial),
            "medios": nombres_medios([*(x for h in historial for x in (h["link"], h["link_2"])), *(r["link_resumen"] for r in rumores)]), "rumores": lista}


def cargar(con_red: bool) -> tuple[list[dict], list[dict]]:
    """Lee y revisa los dos archivos. Termina con la lista de errores si hay alguno."""
    try:
        rumores, historial, oficiales, equipos = leer_csv(RUMORES), leer_csv(HISTORIAL), fichajes.leer_csv(fichajes.FICHAJES), equipos_torneo()
    except (ValueError, OSError) as e:
        sys.exit(f"❌ {e}")
    errores = revisar(rumores, historial, oficiales, equipos)
    if cambio := reescrito(HISTORIAL):
        errores.append(cambio)
    if errores:
        sys.exit("\n".join(f"❌ {e}" for e in errores))
    if con_red:
        rotos, dudosos = fichajes.abrir_links([*historial, *({"jugador": r["jugador"], "link": r["link_resumen"], "link_2": ""} for r in rumores)])
        for d in dudosos:
            print(f"⚠️  No pude comprobar este link; ábrelo a mano. {d}")
        if rotos:
            sys.exit("\n".join(f"❌ Link roto. {r}" for r in rotos))
    niveles = [pasos[-1]["nivel"] for pasos in por_rumor(historial).values()]
    print(f"✅ {len(rumores)} rumores ({', '.join(f'{n}: {niveles.count(n)}' for n in ABIERTOS + CERRADOS if n in niveles)}), sin errores"
          f"{'' if con_red else '. No abrí los links'}.")
    print("Casos cerrados por nivel: " + ", ".join(f"{n} {c['casos']}" for n, c in cuenta(historial).items()) + f". El porcentaje se muestra desde {MINIMO}.")
    return rumores, historial


def exportar() -> None:
    rumores, historial = cargar(con_red=False)
    datos = armar(rumores, historial, fichajes.con_minutos(fichajes.por_temporada(ANTERIOR), ANTERIOR))
    SALIDA.write_text("// Se genera con: python src/rumores.py exportar. Los datos se editan en data/rumores.csv y data/rumores_historial.csv.\n"
                      f"window.RUMORES = {json.dumps(datos, ensure_ascii=False, indent=1)};\n", encoding="utf-8")
    print(f"Listo: {SALIDA}.")
    if dudas := [r["j"] for r in datos["rumores"] if r["g"] == "duda"]:
        print(f"⚠️  Sin unir, por dudas con el nombre: {', '.join(dudas)}.")


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["validar"]:
            cargar(con_red=True)
        case ["validar", "--sin-red"]:
            cargar(con_red=False)
        case ["exportar"]:
            exportar()
        case _:
            print(__doc__)
