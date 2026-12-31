"""Mercado de pases: revisa data/fichajes.csv y data/tecnicos.csv y los pasa a la página (web/fichajes.js).

Los dos archivos se llenan a mano, con hechos y links; no se copian textos de la prensa. Una celda vacía es "sin dato".

data/fichajes.csv, una fila por jugador (un traspaso entre dos equipos de Primera es una sola fila):
    jugador, puesto (Arquero, Defensa, Medio, Delantero), sale_de, llega_a,
    tipo (compra, libre, préstamo, retorno: vuelve de un préstamo, retiro: deja el fútbol),
    fecha (si anuncia un club, la del anuncio; si no, la de la nota, y la página dice "Informado el"), estado (oficial, por confirmar),
    anuncia (club, si lo dijo un club; prensa, si no), link, link_2 (otra fuente), revisado, nota
data/tecnicos.csv: tecnico, movimiento (llega, sale), equipo, y desde fecha las mismas columnas.
data/avisos.csv: equipo, titulo, detalle, link, link_2, revisado. Avisos sobre un equipo que van arriba en Fichajes. La página
    los oculta sola a los AVISO_DIAS días de su última revisión, y el comando lo recuerda.
data/descartados.csv: jugador, club, descartado (sale, llega), fecha, link, motivo. Lo que se sacó de data/fichajes.csv por ser
    falso o por no tener todavía respaldo suficiente; el motivo dice cuál. fecha y link: los de la noticia que lo desmintió o, si
    solo era una posibilidad, los de la nota que la daba. Solo puede volver con una noticia posterior a esa fecha.

"oficial" exige que lo anuncie un club o que lo confirmen dos sitios distintos.
Un link de X, Instagram o YouTube tiene que ser de una cuenta comprobada de data/fuentes.csv, y no se abre con el programa.

Uso:
    python src/fichajes.py validar             # columnas, equipos, duplicados, fechas y links (los abre todos)
    python src/fichajes.py validar --sin-red   # lo mismo, sin abrir los links
    python src/fichajes.py exportar            # valida sin red y genera web/fichajes.js
"""
import csv
import difflib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
import requests

from fuentes import duenio, lugar, nombre_link, prohibido, red
from nombres import NOMBRES, OTROS_NOMBRES, canonico, clave, clave_jugador
from torneo import ANTERIOR, TEMPORADA, equipos_torneo

RAIZ = Path(__file__).resolve().parent.parent
FICHAJES, TECNICOS = RAIZ / "data" / "fichajes.csv", RAIZ / "data" / "tecnicos.csv"
AVISOS = RAIZ / "data" / "avisos.csv"
DESCARTADOS = RAIZ / "data" / "descartados.csv"
SALIDA = RAIZ / "web" / "fichajes.js"
AVISO_DIAS = 7       # sin revisar en más días que estos, un aviso deja de mostrarse
COMUNES = ["fecha", "estado", "anuncia", "link", "link_2", "revisado", "nota"]
COLUMNAS = {FICHAJES.name: ["jugador", "puesto", "sale_de", "llega_a", "tipo", *COMUNES],
            TECNICOS.name: ["tecnico", "movimiento", "equipo", *COMUNES],
            AVISOS.name: ["equipo", "titulo", "detalle", "link", "link_2", "revisado"],
            DESCARTADOS.name: ["jugador", "club", "descartado", "fecha", "link", "motivo"]}
SENTIDOS = {"sale": "sale_de", "llega": "llega_a"}   # lo que se descarta de un club -> su columna en data/fichajes.csv
VALORES = {"puesto": ("Arquero", "Defensa", "Medio", "Delantero"), "tipo": ("compra", "libre", "préstamo", "retorno", "retiro"),
           "estado": ("oficial", "por confirmar"), "anuncia": ("club", "prensa"), "movimiento": ("llega", "sale")}
OBLIGATORIAS = ("jugador", "tecnico", "movimiento", "equipo", "estado", "anuncia", "link", "revisado")
ABRE_MERCADO = date(ANTERIOR, 10, 1)   # antes de esta fecha, un movimiento es de otro mercado

# Medios y otros sitios, con el nombre que muestra la página. Un rumor solo se puede apoyar en un medio de MEDIOS.
MEDIOS = {
    "alairelibre.cl": "Al Aire Libre", "am.com.mx": "AM", "biobiochile.cl": "BioBioChile", "bolavip.com": "Bolavip", "canalshowsport.com.ar": "Canal Showsport",
    "colistas.cl": "Colistas", "cooperativa.cl": "Cooperativa", "diarioeldia.cl": "El Día", "diarioepoca.com": "Diario Época", "eleconomista.com.ar": "El Economista",
    "elrancaguino.cl": "El Rancagüino", "emol.com": "Emol", "encancha.cl": "En Cancha", "enlalinea.cl": "En la Línea", "espn.cl": "ESPN",
    "excelsior.com.mx": "Excélsior", "infobae.com": "Infobae", "latercera.com": "La Tercera", "miradiols.cl": "Mi Radio LS", "pasiondehincha.cl": "Pasión de Hincha",
    "prensafutbol.cl": "PrensaFútbol", "primerabchile.cl": "Primera B Chile", "puntoseguido.cl": "Punto Seguido", "puranoticia.pnt.cl": "Pura Noticia",
    "redgol.cl": "RedGol", "sabes.cl": "Sabes", "studiofutbol.com.ec": "StudioFútbol", "t13.cl": "T13", "tudeporteradio.cl": "Tu Deporte Radio", "tvn.cl": "TVN",
}
OTROS_SITIOS = {
    "cdcobresal.cl": "Cobresal", "cruzados.cl": "U. Católica", "elconce.cl": "Deportes Concepción", "es.wikipedia.org": "Wikipedia", "huachipatofc.cl": "Huachipato",
    "intermiamicf.com": "Inter Miami", "knowledge.fifa.com": "FIFA", "palestino.cl": "Palestino", "cobreloa.cl": "Cobreloa", "udechile.cl": "U. de Chile",
}

# Jugadores que ESPN llama de otra forma: (club, nombre en el CSV) -> id de ESPN. Solo con la identidad comprobada.
OTRO_NOMBRE = {
    ("Huachipato", "ezequiel canete"): "301984",   # "Martín Cañete": Martín Ezequiel, mismo nacimiento (17-06-1999) y número 10
    ("Colo-Colo", "maximiliano romero"): "184453",   # "Maxi Romero": único Romero del plantel, delantero argentino, 11 goles en la Liga 2026
    ("Limache", "augusto aguirre"): "252099",        # "Augosto Aguirre": mismo nacimiento (02-08-1999), defensa argentino
    ("U. Católica", "juan ignacio diaz"): "246715",  # ESPN lo pasó a "Juan David Díaz", un homónimo; sus partidos de 2026 son de Juan Ignacio
}


# ---------------------------------------------------------------- lectura y revisión
def leer_csv(ruta: Path) -> list[dict]:
    """Las filas del archivo, sin espacios sobrantes y con su número de línea."""
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        if lector.fieldnames is None:   # sin nada, ni siquiera el encabezado
            return []
        if lector.fieldnames != COLUMNAS[ruta.name]:
            raise ValueError(f"{ruta.name}: las columnas deben ser {', '.join(COLUMNAS[ruta.name])}.")
        filas = []
        for fila in lector:
            if None in fila or None in fila.values():
                raise ValueError(f"{ruta.name}, línea {lector.line_num}: sobra o falta una coma. Si un texto lleva coma, va entre comillas.")
            if any(v.strip() for v in fila.values()):
                filas.append({**{k: v.strip() for k, v in fila.items()}, "linea": lector.line_num})
    return filas


def sitio(link: str) -> str:
    return urlsplit(link).netloc.lower().removeprefix("www.")


def nombres_medios(links) -> dict[str, str]:
    """{sitio: nombre} de los links, para la página. Un sitio que no está en las listas se muestra con su dirección. Los de una
    red social van con el link completo: {link: "X de César Luis Merlo"}."""
    nombres, links = MEDIOS | OTROS_SITIOS, sorted({x for x in links if x})
    return {s: nombres[s] for s in sorted({sitio(x) for x in links}) if s in nombres} | {x: n for x in links if (n := nombre_link(x))}


def error_red(link: str) -> str | None:
    """Un link de una red social vale solo si dice de quién es y esa cuenta está comprobada."""
    return f"{red(link)}: el link no es de una cuenta comprobada de data/fuentes.csv" if red(link) and not duenio(link) else None


def error_club(nombre: str) -> str | None:
    """Un club chileno va siempre con el nombre de src/nombres.py. Los de otras ligas se escriben libremente."""
    if clave(nombre) in NOMBRES:
        return None if canonico(nombre) == nombre else f'escribe "{canonico(nombre)}" en vez de "{nombre}"'
    if parecido := difflib.get_close_matches(nombre, NOMBRES.values(), n=1, cutoff=0.88):
        return f'"{nombre}" no existe; ¿quisiste decir "{parecido[0]}"?'
    return None


def errores_comunes(f: dict, hoy: date) -> list[str]:
    malos = [f"falta {c}" for c in OBLIGATORIAS if c in f and not f[c]]
    malos += [f'{c}: "{f[c]}" no vale; usa {", ".join(v)}' for c, v in VALORES.items() if f.get(c) and f[c] not in v]
    fechas = {}
    for c in ("fecha", "revisado"):
        if f[c]:
            try:
                fechas[c] = date.fromisoformat(f[c])
                if fechas[c].isoformat() != f[c]:
                    raise ValueError
            except ValueError:
                fechas.pop(c, None)
                malos.append(f'{c}: "{f[c]}" debe ir como AAAA-MM-DD')
    malos += [f"{c}: {d} todavía no llega" for c, d in fechas.items() if d > hoy]
    if "fecha" in fechas and fechas["fecha"] < ABRE_MERCADO:
        malos.append(f"fecha: {fechas['fecha']} es anterior a este mercado")
    if len(fechas) == 2 and fechas["revisado"] < fechas["fecha"]:
        malos.append("revisado es anterior a la fecha del movimiento")
    for c in ("link", "link_2"):
        u = urlsplit(f[c])
        if f[c] and (u.scheme != "https" or "." not in u.netloc or " " in f[c]):
            malos.append(f'{c}: "{f[c]}" no es una dirección web (https://…)')
        elif e := error_red(f[c]):
            malos.append(f"{c}: {e}")
        elif f["anuncia"] == "club" and red(f[c]) and duenio(f[c])["nombre"] not in (f.get("sale_de"), f.get("llega_a"), f.get("equipo")):
            malos.append(f"{c}: {nombre_link(f[c])} no es la cuenta de ninguno de los dos clubes")
    if f["estado"] == "oficial" and f["anuncia"] != "club" and (not f["link_2"] or lugar(f["link"]) == lugar(f["link_2"])):
        malos.append("oficial exige el anuncio de un club o dos links de sitios distintos")
    return malos


def revisar(fichajes: list[dict], tecnicos: list[dict], equipos: list[str], hoy: date | None = None) -> list[str]:
    """Los errores de los dos archivos, uno por línea. Lista vacía: están bien."""
    hoy, errores, vistos = hoy or date.today(), [], {}
    for f in fichajes:
        malos = errores_comunes(f, hoy)
        clubes = [f[c] for c in ("sale_de", "llega_a") if f[c]]
        malos += [e for c in clubes if (e := error_club(c))]
        if not set(clubes) & set(equipos):
            malos.append(f"ni sale_de ni llega_a es un equipo del torneo {TEMPORADA}")
        if len(clubes) == 2 and clubes[0] == clubes[1]:
            malos.append("sale y llega al mismo club")
        if f["tipo"] == "retiro" and f["llega_a"]:
            malos.append("un retiro no lleva llega_a")
        # El mismo jugador no puede salir dos veces de un club ni llegar dos veces a otro.
        for c in ("sale_de", "llega_a"):
            if f[c] and (antes := vistos.setdefault((clave_jugador(f["jugador"]), c, f[c]), f["linea"])) != f["linea"]:
                malos.append(f"repetido: ya está en la línea {antes}")
                break
        errores += [f"{FICHAJES.name}, línea {f['linea']} ({f['jugador'] or 'sin nombre'}): {m}" for m in malos]
    for t in tecnicos:
        malos = errores_comunes(t, hoy)
        if t["equipo"] and t["equipo"] not in equipos:
            malos.append(error_club(t["equipo"]) or f'"{t["equipo"]}" no juega el torneo {TEMPORADA}')
        k = (clave_jugador(t["tecnico"]), t["movimiento"], t["equipo"])
        if (antes := vistos.setdefault(k, t["linea"])) != t["linea"]:
            malos.append(f"repetido: ya está en la línea {antes}")
        errores += [f"{TECNICOS.name}, línea {t['linea']} ({t['tecnico'] or 'sin nombre'}): {m}" for m in malos]
    return errores


def revisar_avisos(avisos: list[dict], equipos: list[str], hoy: date | None = None) -> tuple[list[str], list[str]]:
    """(errores, recordatorios). Un aviso vencido no es un error: la página ya no lo muestra y hay que revisarlo o borrarlo."""
    hoy, errores, vencidos = hoy or date.today(), [], []
    for a in avisos:
        malos = [f"falta {c}" for c in ("equipo", "titulo", "detalle", "link", "revisado") if not a[c]]
        if a["equipo"] and a["equipo"] not in equipos:
            malos.append(error_club(a["equipo"]) or f'"{a["equipo"]}" no juega el torneo {TEMPORADA}')
        for c in ("link", "link_2"):
            u = urlsplit(a[c])
            if a[c] and (u.scheme != "https" or "." not in u.netloc or " " in a[c]):
                malos.append(f'{c}: "{a[c]}" no es una dirección web (https://…)')
            elif e := error_red(a[c]):
                malos.append(f"{c}: {e}")
        try:
            dias = (hoy - date.fromisoformat(a["revisado"])).days
            if dias < 0:
                malos.append(f"revisado: {a['revisado']} todavía no llega")
            elif dias > AVISO_DIAS:
                vencidos.append(f'"{a["titulo"]}" lleva {dias} días sin revisar y la página ya no lo muestra. Mira {a["link"]} y cambia su fecha en data/{AVISOS.name}, o borra la fila')
        except ValueError:
            if a["revisado"]:
                malos.append(f'revisado: "{a["revisado"]}" debe ir como AAAA-MM-DD')
        errores += [f"{AVISOS.name}, línea {a['linea']} ({a['equipo'] or 'sin equipo'}): {m}" for m in malos]
    return errores, vencidos


def fecha_del_link(link: str) -> str:
    """La fecha que lleva la dirección de una nota (".../2026/12/27/..."), como AAAA-MM-DD. Vacía si no lleva."""
    m = re.search(r"/(20\d\d)[/-](\d\d)[/-](\d\d)(?=/|$)", urlsplit(link).path)
    return "-".join(m.groups()) if m else ""


def revisar_descartados(descartados: list[dict], fichajes: list[dict], hoy: date | None = None) -> list[str]:
    """Los errores de data/descartados.csv y las filas de data/fichajes.csv que vuelven sin una noticia posterior."""
    hoy, errores = hoy or date.today(), []
    for d in descartados:
        malos = [f"falta {c}" for c in COLUMNAS[DESCARTADOS.name] if not d[c]]
        if d["descartado"] and d["descartado"] not in SENTIDOS:
            malos.append(f'descartado: "{d["descartado"]}" no vale; usa {", ".join(SENTIDOS)}')
        if d["club"] and (e := error_club(d["club"])):
            malos.append(e)
        try:
            if d["fecha"] and date.fromisoformat(d["fecha"]).isoformat() != d["fecha"]:
                raise ValueError
            if d["fecha"] > hoy.isoformat():
                malos.append(f"fecha: {d['fecha']} todavía no llega")
        except ValueError:
            malos.append(f'fecha: "{d["fecha"]}" debe ir como AAAA-MM-DD')
        u = urlsplit(d["link"])
        if d["link"] and (u.scheme != "https" or "." not in u.netloc or " " in d["link"]):
            malos.append(f'link: "{d["link"]}" no es una dirección web (https://…)')
        elif e := error_red(d["link"]):
            malos.append(f"link: {e}")
        errores += [f"{DESCARTADOS.name}, línea {d['linea']} ({d['jugador'] or 'sin nombre'}): {m}" for m in malos]
        if malos:
            continue
        for f in fichajes:
            if clave_jugador(f["jugador"]) != clave_jugador(d["jugador"]) or f[SENTIDOS[d["descartado"]]] != d["club"]:
                continue
            # Sin fecha no se sabe si es posterior. Una nota vieja no vuelve con otra fecha: la de su dirección manda sobre la anotada.
            if f["link"] == d["link"] or min(f["fecha"], fecha_del_link(f["link"]) or f["fecha"]) <= d["fecha"]:
                que = f"su {'salida de' if d['descartado'] == 'sale' else 'llegada a'} {d['club']}"
                errores.append(f"{FICHAJES.name}, línea {f['linea']} ({f['jugador']}): {que} se descartó el {d['fecha']} y solo vuelve con una noticia posterior. "
                               f"Motivo: {d['motivo'].rstrip('.')}. {d['link']}")
    return errores


def cargar_avisos(equipos: list[str]) -> list[dict]:
    """Los avisos, revisados. Recuerda los vencidos y termina con la lista de errores si hay alguno."""
    try:
        avisos = leer_csv(AVISOS)
    except (ValueError, OSError) as e:
        sys.exit(f"❌ {e}")
    errores, vencidos = revisar_avisos(avisos, equipos)
    if errores:
        sys.exit("\n".join(f"❌ {e}" for e in errores))
    for v in vencidos:
        print(f"⚠️  Aviso vencido: {v}.")
    return avisos


def abrir_links(filas: list[dict]) -> tuple[list[str], list[str]]:
    """(rotos, sin comprobar). Roto: el sitio dice que la página no existe. Un sitio que bloquea o no responde no es
    un error del archivo: se avisa para abrirlo a mano. Las redes sociales no se abren nunca."""
    lineas = {}
    for f in filas:
        for c in ("link", "link_2"):
            if f[c]:
                lineas.setdefault(f[c], f.get("jugador") or f.get("tecnico"))

    def estado(link: str) -> int:
        try:
            with requests.get(link, timeout=20, stream=True, headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"}) as r:
                return r.status_code
        except requests.RequestException:
            return 0
    a_mano = [f"{lineas.pop(k)}: {k} (no se abre con un programa)" for k in list(lineas) if prohibido(k)]
    with ThreadPoolExecutor(12) as varios:
        estados = dict(zip(lineas, varios.map(estado, lineas)))
    rotos = [f"{lineas[k]}: {k} (código {e})" for k, e in estados.items() if e in (404, 410)]
    dudosos = [f"{lineas[k]}: {k} ({f'código {e}' if e else 'no respondió'})" for k, e in estados.items() if e not in (200, 404, 410)]
    return rotos, dudosos + a_mano


# ---------------------------------------------------------------- partidos y goles del año anterior
def buscar_jugador(f: dict, temporada: pd.DataFrame) -> tuple[str | None, bool]:
    """(id de ESPN, hay duda). `temporada`: una fila por jugador y equipo, con jugador_id, jugador, equipo, pj y goles.

    Se une solo si el nombre completo coincide en el club del que sale (o, si vuelve de un préstamo, en el club al que
    vuelve) y es un solo jugador. Hay duda si en ese club hay alguien con un apellido en común: puede ser el mismo
    escrito de otra forma, y no se une."""
    nombre, duda = clave_jugador(f["jugador"]), False
    for club in [f["sale_de"]] + ([f["llega_a"]] if f["tipo"] == "retorno" else []):
        if otro := OTRO_NOMBRE.get((club, nombre)):
            return otro, False
        plantel = temporada[temporada["equipo"] == club]
        claves = plantel["jugador"].map(clave_jugador)
        iguales = plantel[claves == nombre]["jugador_id"].unique()
        if len(iguales) == 1:
            return iguales[0], False
        apellidos = set(nombre.split()[1:])
        duda |= len(iguales) > 1 or any(apellidos & set(c.split()) and c.split()[0][0] == nombre[0] for c in claves if c)
        duda |= any(c in apellidos for c in claves)   # ESPN solo trae el apellido ("Zambrano")
    return None, duda


def en_orden(movimientos: list[dict]) -> list[dict]:
    """Los movimientos por fecha. El mismo día, primero la vuelta de un préstamo: hay que volver para poder irse. Sin fecha van al final,
    porque todavía no pasan."""
    return sorted(movimientos, key=lambda m: (m.get("fecha") or "9999", m["tipo"] != "retorno"))


def salidas(fichajes: list[dict], temporada: pd.DataFrame, ultimo: dict[tuple[str, str], str] | None = None) -> tuple[dict[tuple[str, str], str], list[str]]:
    """({(id de ESPN, equipo del que sale): estado}, dudas). La clave lleva el equipo: un homónimo que juega en otro no se toca. Si
    el nombre no se puede unir con un solo jugador, no se marca a nadie y va en `dudas`. `ultimo` es el día del último partido de
    cada (id, equipo): si es posterior a la salida, o la salida no tiene fecha, el jugador sigue ahí. También sigue quien se fue y
    después volvió al mismo equipo, como al renovar un préstamo."""
    salen, dudas, orden = {}, [], en_orden(fichajes)
    volvio = {id(f) for i, f in enumerate(orden) if any(m["estado"] == "oficial" and m["llega_a"] == f["sale_de"]
                                                       and clave_jugador(m["jugador"]) == clave_jugador(f["jugador"]) for m in orden[i + 1:])}
    for f in fichajes:
        if id(f) in volvio:
            continue
        quien, duda = buscar_jugador(f, temporada)
        if quien is None:
            dudas += [f"{f['jugador']} ({f['sale_de']})"] if duda else []
        elif (ultimo or {}).get((quien, f["sale_de"]), "") > f["fecha"]:
            continue
        elif salen.get((quien, f["sale_de"])) != "oficial":
            salen[(quien, f["sale_de"])] = f["estado"]
    return salen, dudas


def por_temporada(anio: int) -> pd.DataFrame:
    """Partidos y goles de cada jugador en cada equipo de Primera durante `anio`."""
    from goleadores import cargar_detalle
    apar, _ = cargar_detalle()
    a = apar[apar["temporada"] == anio]
    return (a.groupby(["jugador_id", "jugador", "equipo"]).agg(pj=("partido_id", "nunique"), goles=("goles", "sum")).reset_index())


def con_minutos(temporada: pd.DataFrame, anio: int) -> pd.DataFrame:
    """Agrega los minutos a lo que da por_temporada. Quedan vacíos si falta el dato de algún partido."""
    from jugadores import cargar
    d = cargar()
    m = (d[d["temporada"] == anio].groupby(["jugador_id", "equipo"])
         .agg(vistos=("partido_id", "nunique"), minutos=("minutos", lambda s: s.sum(skipna=False))).reset_index())
    t = temporada.merge(m, how="left", on=["jugador_id", "equipo"])
    t.loc[t["vistos"] != t["pj"], "minutos"] = float("nan")
    return t.drop(columns="vistos")


def lo_jugado(f: dict, temporada: pd.DataFrame) -> dict | str | None:
    """Partidos, minutos y goles de un jugador en Primera, en total y por equipo. None: no jugó o es de otra liga;
    "duda": hay alguien parecido y no se unió."""
    quien, duda = buscar_jugador(f, temporada)
    suyos = temporada[temporada["jugador_id"] == quien]
    if suyos.empty:
        return "duda" if duda and quien is None else None

    def cifras(d: pd.DataFrame) -> dict:
        minutos = d["minutos"].sum(skipna=False)
        return {"pj": int(d["pj"].sum()), "min": None if pd.isna(minutos) else int(minutos), "goles": int(d["goles"].sum())}
    return {**cifras(suyos), "en": [{"e": e, **cifras(d)} for e, d in suyos.groupby("equipo", sort=False)]}


# ---------------------------------------------------------------- página
def armar(fichajes: list[dict], tecnicos: list[dict], equipos: list[str], temporada: pd.DataFrame, avisos: list[dict] | tuple = ()) -> dict:
    """Lo que lee la página. `g`: lo que jugó en Primera el año anterior (ver lo_jugado). `goles`: por equipo, los de los refuerzos, los de quienes vuelven de un
    préstamo y los que se van; `confirmar` es la parte de `n` que está por confirmar (None: sin dato)."""
    movimientos = []
    goles = {e: {"refuerzos": None, "vuelven": None, "salen": None} for e in equipos}

    def sumar(equipo: str, grupo: str, n: int, estado: str) -> None:
        c = goles[equipo][grupo] = goles[equipo][grupo] or {"n": 0, "confirmar": 0}
        c["n"] += n
        c["confirmar"] += n if estado != "oficial" else 0
    for f in sorted(fichajes, key=lambda f: (f["fecha"], f["jugador"]), reverse=True):
        g = lo_jugado(f, temporada)
        if isinstance(g, dict):
            if f["llega_a"] in goles:
                sumar(f["llega_a"], "vuelven" if f["tipo"] == "retorno" else "refuerzos", g["goles"], f["estado"])
            if f["sale_de"] in goles and (aqui := [x for x in g["en"] if x["e"] == f["sale_de"]]):
                sumar(f["sale_de"], "salen", aqui[0]["goles"], f["estado"])
        antes = OTROS_NOMBRES.get(buscar_jugador(f, temporada)[0])   # su nombre anterior, para que el link viejo de su ficha siga abriendo
        movimientos.append({"j": f["jugador"], **({"antes": antes} if antes else {}), "puesto": f["puesto"], "de": f["sale_de"], "a": f["llega_a"], "tipo": f["tipo"],
                            "fecha": f["fecha"], "anuncia": f["anuncia"], "estado": f["estado"], "links": [x for x in (f["link"], f["link_2"]) if x],
                            "nota": f["nota"], "g": g})
    return {
        "temporada": TEMPORADA, "anio": ANTERIOR,
        "revisado": max((f["revisado"] for f in fichajes + tecnicos), default=None),   # None: no hay nada anotado
        "goles": goles,
        "medios": nombres_medios(x for f in [*fichajes, *tecnicos, *avisos] for x in (f["link"], f["link_2"])),
        "avisos_dias": AVISO_DIAS,
        "avisos": [{"equipo": a["equipo"], "titulo": a["titulo"], "detalle": a["detalle"], "revisado": a["revisado"], "links": [x for x in (a["link"], a["link_2"]) if x]} for a in avisos],
        "movimientos": movimientos,
        "tecnicos": [{"t": t["tecnico"], "mov": t["movimiento"], "equipo": t["equipo"], "fecha": t["fecha"], "anuncia": t["anuncia"], "estado": t["estado"],
                      "links": [x for x in (t["link"], t["link_2"]) if x], "nota": t["nota"]} for t in tecnicos],
    }


def cargar(con_red: bool) -> tuple[list[dict], list[dict], list[str]]:
    """Lee y revisa los fichajes, los técnicos y lo descartado. Termina con la lista de errores si hay alguno."""
    try:
        fichajes, tecnicos, descartados, equipos = leer_csv(FICHAJES), leer_csv(TECNICOS), leer_csv(DESCARTADOS), equipos_torneo()
    except (ValueError, OSError) as e:
        sys.exit(f"❌ {e}")
    if errores := revisar(fichajes, tecnicos, equipos) + revisar_descartados(descartados, fichajes):
        sys.exit("\n".join(f"❌ {e}" for e in errores))
    if con_red:
        rotos, dudosos = abrir_links([*fichajes, *tecnicos, *({**d, "link_2": ""} for d in descartados)])
        for d in dudosos:
            print(f"⚠️  No pude comprobar este link; ábrelo a mano. {d}")
        if rotos:
            sys.exit("\n".join(f"❌ Link roto. {r}" for r in rotos))
    oficiales = sum(f["estado"] == "oficial" for f in fichajes)
    print(f"✅ {len(fichajes)} fichajes ({oficiales} oficiales, {len(fichajes) - oficiales} por confirmar) y {len(tecnicos)} "
          f"movimientos de técnicos, sin errores{'' if con_red else '. No abrí los links'}.")
    return fichajes, tecnicos, equipos


def exportar() -> None:
    fichajes, tecnicos, equipos = cargar(con_red=False)
    datos = armar(fichajes, tecnicos, equipos, con_minutos(por_temporada(ANTERIOR), ANTERIOR), cargar_avisos(equipos))
    SALIDA.write_text("// Se genera con: python src/fichajes.py exportar. Los datos se editan en data/fichajes.csv, data/tecnicos.csv y data/avisos.csv.\n"
                      f"window.FICHAJES = {json.dumps(datos, ensure_ascii=False, indent=1)};\n", encoding="utf-8")
    if not fichajes and not tecnicos:
        print(f"Listo: {SALIDA}. Todavía no hay fichajes anotados.")
        return
    unidos = sum(isinstance(m["g"], dict) for m in datos["movimientos"])
    print(f"Listo: {SALIDA}. {unidos} jugadores con sus partidos y goles en Primera {ANTERIOR}.")
    if dudas := [f"{m['j']} ({m['de'] or 'sin dato'})" for m in datos["movimientos"] if m["g"] == "duda"]:
        print(f"⚠️  Sin unir, por dudas con el nombre: {', '.join(dudas)}.")


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["validar"]:
            cargar_avisos(cargar(con_red=True)[2])
        case ["validar", "--sin-red"]:
            cargar_avisos(cargar(con_red=False)[2])
        case ["exportar"]:
            exportar()
        case _:
            print(__doc__)
