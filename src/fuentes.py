"""Fuentes de las noticias (data/fuentes.csv): qué cuentas son oficiales, qué sitios se pueden leer con un programa y cómo se
llama cada link. No usa la red.

data/fuentes.csv, una fila por sitio o cuenta:
    nombre, red (sitio, X, Instagram, YouTube), direccion, tipo (club, organismo, periodista, prensa, regional),
    clubes (los que cubre, separados por ";"; vacío: todos), lectura (RSS, índice, a mano), indice (lo que se lee; {anio} es el año),
    permiso (sí, no, no está claro: si se permite leerla con un programa), condiciones (link), comprobada (sí, sin comprobar),
    comprobada_en (dónde se vio que la cuenta es suya), revisado, nota

Las redes sociales van siempre "a mano": ningún programa las abre.
"""
import csv
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from nombres import NOMBRES

RUTA = Path(__file__).resolve().parent.parent / "data" / "fuentes.csv"
COLUMNAS = ["nombre", "red", "direccion", "tipo", "clubes", "lectura", "indice", "permiso", "condiciones", "comprobada", "comprobada_en", "revisado", "nota"]
VALORES = {"red": ("sitio", "X", "Instagram", "YouTube"), "tipo": ("club", "organismo", "periodista", "prensa", "regional"),
           "lectura": ("RSS", "índice", "a mano"), "permiso": ("sí", "no", "no está claro"), "comprobada": ("sí", "sin comprobar")}
REDES = {"x.com": "X", "twitter.com": "X", "instagram.com": "Instagram", "youtube.com": "YouTube", "youtu.be": "YouTube", "facebook.com": "Facebook",
         "fb.com": "Facebook", "fb.watch": "Facebook", "threads.net": "Threads", "threads.com": "Threads", "tiktok.com": "TikTok"}
# Además de las redes, estos sitios tampoco se leen nunca con un programa.
PROHIBIDOS = re.compile(r"(^|\.)(transfermarkt\.[a-z.]+|aiscore\.com|news\.google\.com)$")
NO_ES_CUENTA = {"X": {"i", "home", "search", "intent", "share", "hashtag", "explore"}, "Instagram": {"p", "reel", "reels", "tv", "stories", "explore", "_u", "accounts"},
                "YouTube": {"watch", "shorts", "live", "embed", "playlist", "results", "feed"}}


def sitio(link: str) -> str:
    """El dominio, sin www ni la versión para celular. 'https://m.youtube.com/x' -> 'youtube.com'."""
    try:
        return re.sub(r"^(www|m|mobile|web)\.", "", (urlsplit(link).hostname or "").lower())
    except ValueError:
        return ""


def red(link: str) -> str | None:
    s = sitio(link)
    return next((r for d, r in REDES.items() if s == d or s.endswith("." + d)), None)


def prohibido(link: str) -> bool:
    """Lo que un programa no puede abrir: redes sociales, Transfermarkt, AiScore y Google News."""
    return red(link) is not None or bool(PROHIBIDOS.search(sitio(link)))


def cuenta(link: str) -> str | None:
    """La cuenta que aparece en un link de X, Instagram o YouTube, en minúsculas. None si el link no la dice."""
    r, u = red(link), urlsplit(link)
    if r not in NO_ES_CUENTA:
        return None
    partes = [p for p in u.path.split("/") if p]
    if r == "YouTube":
        if partes and partes[0] in ("channel", "user", "c") and len(partes) > 1:
            return partes[1].lower()
        nombre = partes[0][1:] if partes and partes[0].startswith("@") else (parse_qs(u.query).get("ab_channel") or [""])[0]
    else:
        nombre = "" if not partes or partes[0].lower() in NO_ES_CUENTA[r] else partes[0].removeprefix("@")
    return nombre.lower() if re.fullmatch(r"[A-Za-z0-9_.\-]{2,40}", nombre) else None


def identidad(link: str) -> str:
    """Lo mismo para todos los links de una misma publicación: sin www, sin parámetros y con twitter.com igual a x.com."""
    r, u = red(link), urlsplit(link)
    if r == "X" and (m := re.search(r"/status(?:es)?/(\d+)", u.path)):
        return "x/" + m[1]
    if r == "Instagram" and (m := re.search(r"/(?:p|reel|reels|tv)/([\w-]+)", u.path)):
        return "instagram/" + m[1]
    if r == "YouTube" and (v := (parse_qs(u.query).get("v") or re.findall(r"^/(?:shorts/|live/|embed/)?([\w-]{11})$", u.path) or [None])[0]):
        return "youtube/" + v
    return sitio(link) + re.sub(r"/(amp/?)?$", "", u.path.replace("/amp/", "/"))


def con_cuenta(link: str, de: str) -> str:
    """El link corto de una publicación, con la cuenta `de` a la vista: así la ficha puede decir de quién es."""
    r, que = red(link), identidad(link).partition("/")[2]
    if r == "X":
        return f"https://x.com/{de}/status/{que}"
    if r == "Instagram":
        return f"https://www.instagram.com/{de}/p/{que}/"
    return f"https://www.youtube.com/watch?v={que}&ab_channel={de}"


@lru_cache
def leer(ruta: Path = RUTA) -> tuple[dict, ...]:
    with open(ruta, encoding="utf-8", newline="") as f:
        lector = csv.DictReader(f)
        if lector.fieldnames != COLUMNAS:
            raise ValueError(f"{ruta.name}: las columnas deben ser {', '.join(COLUMNAS)}.")
        return tuple({**{k: (v or "").strip() for k, v in fila.items()}, "linea": lector.line_num} for fila in lector)


def errores(filas) -> list[str]:
    """Lo que no calza en data/fuentes.csv. Lista vacía: está bien."""
    todos, vistas = [], {}
    for f in filas:
        malos = [f"falta {c}" for c in ("nombre", "red", "tipo", "lectura", "permiso", "comprobada", "revisado") if not f[c]]
        malos += [f'{c}: "{f[c]}" no vale; usa {", ".join(v)}' for c, v in VALORES.items() if f[c] and f[c] not in v]
        malos += [f'clubes: "{c}" no está en src/nombres.py' for c in clubes(f) if c not in NOMBRES.values()]
        try:
            date.fromisoformat(f["revisado"])
        except ValueError:
            malos.append(f'revisado: "{f["revisado"]}" debe ir como AAAA-MM-DD')
        if f["lectura"] != "a mano":
            if f["red"] != "sitio" or prohibido(f["direccion"]) or any(prohibido(i) for i in f["indice"].split()):
                malos.append("las redes sociales y los sitios prohibidos van siempre a mano")
            if f["permiso"] != "sí" or not f["condiciones"]:
                malos.append("sin un permiso claro, y el link a sus condiciones, va a mano")
            if not f["indice"] or any(sitio(i) != sitio(f["direccion"]) for i in f["indice"].split()):
                malos.append("falta indice, o es de otro sitio")
        elif f["indice"]:
            malos.append("va a mano: no lleva indice")
        if f["comprobada"] == "sí" and not (f["direccion"] and f["comprobada_en"]):
            malos.append("comprobada exige la dirección y dónde se comprobó")
        if f["red"] in NO_ES_CUENTA and f["direccion"] and (red(f["direccion"]) != f["red"] or not cuenta(f["direccion"])):
            malos.append(f'direccion: no es una cuenta de {f["red"]}')
        k = (f["red"], cuenta(f["direccion"]) or sitio(f["direccion"]))
        if f["direccion"] and vistas.setdefault(k, f["linea"]) != f["linea"]:
            malos.append(f"repetida: ya está en la línea {vistas[k]}")
        todos += [f"{RUTA.name}, línea {f['linea']} ({f['nombre'] or 'sin nombre'}, {f['red']}): {m}" for m in malos]
    return todos


def clubes(f: dict) -> list[str]:
    return [c.strip() for c in f["clubes"].split(";") if c.strip()]


def duenio(link: str, filas=None) -> dict | None:
    """La fila comprobada de la cuenta que publicó el link. None si el link no dice la cuenta o no está comprobada."""
    c = cuenta(link)
    return next((f for f in (leer() if filas is None else filas) if c and f["comprobada"] == "sí" and f["red"] == red(link) and cuenta(f["direccion"]) == c), None)


def nombre_link(link: str) -> str | None:
    """'X de César Luis Merlo' o 'Instagram de Colo-Colo'. None si no es de una cuenta comprobada."""
    f = duenio(link)
    return f"{f['red']} de {f['nombre']}" if f else None


def lugar(link: str) -> str:
    """Dónde se publicó, para saber si dos links son de fuentes distintas: en una red social es la cuenta, no la red."""
    return f"{red(link)}/{cuenta(link)}" if red(link) else sitio(link)
