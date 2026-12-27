"""Recolector de noticias de fichajes. Solo propone: no cambia data/fichajes.csv, los rumores, su historial ni el modelo.

Lee únicamente los RSS e índices que data/fuentes.csv marca con permiso, después de mirar el robots.txt de cada sitio. No abre
nunca una red social, Transfermarkt, AiScore ni Google News. Lo que dicen las noticias son datos: aquí solo se buscan nombres,
clubes y palabras de una lista, y nada de lo leído se ejecuta ni se obedece.

Lo encontrado queda en data/noticias.csv, que git ignora. No guarda títulos, textos ni fotos:
    link, cuenta (quién lo informa; varios, separados por ";"), fecha, jugador, clubes ("sale > llega"), dice (una palabra de DICE: con ella
    se calcula el nivel)
Una fila sin jugador es un link ya leído que no traía un fichaje, o un resumen del mercado para leer a mano (dice: resumen).

Uso:
    python src/noticias.py novedades [--dias 3]   # lee lo nuevo y propone: anuncios, rumores, cambios y contradicciones
    python src/noticias.py agregar LINK           # anota a mano una publicación o noticia; pregunta los datos y no abre el link
    python src/noticias.py revisar                # abre en tu navegador las cuentas oficiales de los clubes sin novedades
    python src/noticias.py fuentes                # revisa data/fuentes.csv y muestra qué se lee y qué va a mano
"""
import csv
import difflib
import html
import json
import re
import sys
import time
import unicodedata
import webbrowser
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import requests

import fichajes
import rumores
from fichajes import ABRE_MERCADO, MEDIOS, RAIZ, error_club
from fuentes import con_cuenta, cuenta, duenio, errores, identidad, leer, prohibido, red, sitio
from nombres import NOMBRES, OTROS_NOMBRES, clave, clave_jugador
from torneo import ANTERIOR, equipos_en_base, equipos_torneo

GUARDADAS = RAIZ / "data" / "noticias.csv"
COLUMNAS = ["link", "cuenta", "fecha", "jugador", "clubes", "dice"]
AGENTE = "cabapio-lector/1.0"      # se presenta con su nombre; no se hace pasar por un navegador
PAUSA = 1.5                        # segundos entre dos peticiones al mismo sitio
MAX_NOTAS, MAX_PAGINAS, MAX_BYTES = 40, 5, 6_000_000     # noticias por sitio y vez; páginas por RSS; bytes por respuesta
DIAS = 3
CHILE = ZoneInfo("America/Santiago")

# Lo que puede decir una noticia, en el orden en que se busca. Se guarda esta palabra, nunca la frase.
SENALES = {   # se buscan en el texto sin tildes ni signos
    "se cae": r"se cay[o]\b|se cae\b|descart(a|o|ado|aron)\b|desmint|desmient|no llegara|no sera refuerzo|se frustr|frustrado fichaje",
    "anuncia": r"oficializ|\banunci(a|o|aron)\b|es oficial|hizo oficial|hace oficial|confirm(a|o) (la llegada|el fichaje|la contratacion|a)\b|inform(a|o) la contratacion|present(a|o) a\b|bienvenid",
    "acuerdo": r"acuerdo (total|de palabra|cerrado)|(llego|llegaron) a (un )?acuerdo|cerr(o|ado) el acuerdo|trato hecho|todo (listo|acordado|cerrado)|examenes medicos|a una firma|abroch|"
               r"sera (el |su |un )?(nuevo |proximo )?(jugador|refuerzo|arquero|delantero|fichaje)\b|asegura (a|nuevo)\b|cerr(o|ada) (la|su) (llegada|incorporacion|contratacion)|"
               r"(tiene|encuentra|encontro) (nuevo )?(club|equipo)|jugara en\b|es nuevo (jugador|refuerzo)|se convierte en",
    "negocian": r"negoci|\boferta|conversacion|propuesta|se acerca|acelera|arremet|a un paso|\bavanz(a|o)\b|horas clave",
    "interés": r"interes|en la mira|sonde|en carpeta|pretend|\bbusca (a|fichar|sumar)|\bquiere (a|fichar)|\bsuena\b|ofrec|tras los pasos|candidato a|apunta a|en el radar|va por\b|posible (refuerzo|fichaje|llegada|retorno|regreso|salida)|puede (regresar|volver|llegar)|abre la puerta",
    "se va": r"\bdeja\b|\bdejo\b|se va\b|dice adios|adios a\b|no seguira|no sigue|no continua|salida de|despid|desvincul|finiquit|queda libre|no renov|se despidio",
}
DICE = tuple(SENALES)
ANUNCIO = r"oficializ|hizo oficial|hace oficial|anunci(o|a) (a|al|la llegada|la contratacion|el fichaje|su fichaje|la incorporacion)\b"   # en el texto se exige más que en el título
RESUMEN = re.compile(r"mercado de (fichajes|pases) (hoy|en vivo)|movidas|altas y bajas|todos los (fichajes|refuerzos)|minuto a minuto|noticias (de la )?\w+ hoy")
MERCADO = re.compile("|".join(SENALES.values()) + r"|fichaj|refuerz|prestamo|mercado|\bllega\b|\bfirma\b|\bficha\b|contrat|\bpase\b|regresa|vuelve|retorn")
# Otros torneos y deportes, y renovaciones: no son fichajes de Primera masculina.
FUERA = re.compile(r"femenin|futfem|futsal|\bsub ?\d\d\b|basquet|\btenis|voleib|handbol|rugby|hockey|esport|entradas|abonos|\brenov(o|a|acion|aron)\b|\brenueva|extend|amistoso|apuestas|\bcasino")
FUERA_LINK = re.compile(r"/(tenis|polideportivo|basquetbol|motociclismo|automovilismo|liga-inglesa|premier-league|futbol-femenino|apuestas[a-z-]*|economia|pais|mundo|magazine|entretencion|sociedad|pulso|politica|"
                        r"culto|opinion|tendencias|la-tercera-pm|nacional|negocios|mouse|pronosticos|la-roja|seleccionchilena|seleccion-chilena)/")

# Cómo nombra la prensa a cada club, sin tildes ni signos. NO_ES: cuando el mismo nombre es de otro.
APODOS = {
    "Audax Italiano": r"audax( italiano)?", "Cobreloa": "cobreloa", "Cobresal": "cobresal", "Colo-Colo": "colo ?colo|cacique|albos", "Coquimbo Unido": "coquimbo( unido)?",
    "Deportes Concepción": "(deportes|d) concepcion", "Everton": "everton", "Huachipato": "huachipato", "La Serena": "(deportes |d )?la serena", "Limache": "(deportes )?limache",
    "O'Higgins": "o ?higgins", "Palestino": "palestino", "San Luis": "san luis( de quillota)?", "U. Católica": "(universidad |u )?catolica|ucatolica|uc|cruzados",
    "U. de Chile": "universidad de chile|u de chile|udechile|la u(?! (catolica|de |espanola|calera))|azules", "Ñublense": "nublense",
}
NO_ES = {"Everton": r"premier league|liga inglesa|goodison|toffees|david moyes", "San Luis": r"atletico (de )?san luis|san luis potosi", "U. Católica": r"catolica (de |del )?ecuador",
         "O'Higgins": r"region de o ?higgins", "Coquimbo Unido": r"region de coquimbo", "Palestino": r"\bgaza\b|cisjordania"}

PALABRA = r"[A-ZÁÉÍÓÚÑ][a-záéíóúñü'’]+(?:-?[A-ZÁÉÍÓÚÑ][a-záéíóúñü]+)?"
NOMBRE = rf"{PALABRA}(?: (?:(?:de|del|la|di|da|dos) )?{PALABRA}){{1,3}}"
CITA = re.compile(r"(?:[Ss]egún|[Pp]eriodistas?|[Cc]omunicador|[Rr]eportero|[Dd]e acuerdo (?:a|con))(?: [a-záéíóúñ]+){0,6},? (" + NOMBRE + ")")
HINCHAS = re.compile(r"(?:portal|medio|sitio|cuenta|página|programa)s? (?:partidari[oa]|de hinchas)s?(?: ((?:[A-ZÁÉÍÓÚÑ@][\w@.'’]*)(?: (?:(?:por|de|del|la) )*[A-ZÁÉÍÓÚÑ][\w'’]*)*))?")   # no cuentan como fuente
# Mayúsculas seguidas que no son una persona.
NO_PERSONA = re.compile(r"^(primera|segunda|liga|copa|estadio|club|deportes|deportivo|universidad|union|santiago|real|atletico|racing|boca|river|san|santa|mercado|torneo|campeonato|supercopa|la|el|los|las|"
                        r"seleccion|buenos|vina|estados|nuevo|nueva|al|tnt|en|foto|sudamericana|libertadores|internacional|nacional|independiente|talleres|colo|audax|coquimbo|everton|radio|navidad|feliz|"
                        r"director|gerente|presidente|instagram|twitter|tras|sin|con|por|que|un|una|su|este|desde|major|premier|serie|inter|sporting|provincial|general|monumental|diario|canal|blanco|"
                        r"argentinos|montevideo|belgrano|norwich|puerto|rangers|curico|magallanes|play|se|es|asi|quien|hay|no|leon|cruz|pumas|gimnasia|godoy|rosario|central|newells|velez|soy|para|tiro|quito|lee|mira|revisa|sigue|"
                        r"ademas|segun|pese|luego|cuando|donde|como|hoy|ayer|lunes|martes|miercoles|jueves|viernes|sabado|domingo|google|whatsapp|the|new|estadio|mundial|gran|junior|celta|cerro|elche|colon|lanus|huracan|banfield|estudiantes|defensa|barcelona|sao|santos|gremio|actualidad|agencia|fuente|autor|publicado|ultimas|atencion|soccer|bienvenid[oa]|grupo|primer|fotografia|pero|politica|aseguran|prensa|sigue|redaccion)\b")
OFICIO = r"(?:[Tt]écnico|DT|D\.T\.|[Ee]ntrenador|[Ee]stratega|[Pp]residente|[Gg]erente|[Tt]imonel|[Mm]andamás|[Dd]irector(?: deportivo| técnico)?|[Rr]epresentante|[Aa]gente(?! libre)|[Pp]eriodista|[Ee]specialista|[Hh]ijo|[Hh]ermano)(?: [a-záéíóúñ]+){0,2}(?: (?:de(?: la| los)? )?[A-ZÁÉÍÓÚÑ][\w-]+(?: y [A-Z]\w+)?(?: [A-Z]\w+)?,?)? "


# ---------------------------------------------------------------- texto
def llano(texto: str) -> str:
    """Minúsculas, sin tildes ni signos y con los números: 'Colo-Colo 2027' -> 'colo colo 2027'."""
    s = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def sin_etiquetas(trozo: str) -> str:
    trozo = re.sub(r"(?is)<(script|style|noscript|aside|figure|nav|header|footer|form)\b.*?</\1>", " ", trozo)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", trozo))).strip()


def clubes_en(texto: str) -> list[str]:
    """Los equipos que nombra un texto, en orden. Everton de Inglaterra o Atlético de San Luis no cuentan."""
    t, hallados = llano(texto), {}
    for club, como in APODOS.items():
        if m := re.search(rf"\b(?:{como})\b", t):
            if not (club in NO_ES and re.search(NO_ES[club], t)):
                hallados[club] = m.start()
    for c, club in NOMBRES.items():   # los que no están en APODOS: Primera B y los que bajaron
        if club not in APODOS and len(c) > 6 and (m := re.search(rf"\b{llano(c)}\b", t)):
            hallados[club] = m.start()
    return sorted(hallados, key=hallados.get)


def misma_persona(a: str, b: str) -> bool:
    """'César Merlo' y 'César Luis Merlo': el mismo nombre de pila y todo lo del más corto está en el más largo."""
    x, y = sorted((clave_jugador(a).split(), clave_jugador(b).split()), key=len)
    return len(x) >= 2 and x[0] == y[0] and set(x) <= set(y)


# ---------------------------------------------------------------- jugadores y lo ya anotado
def conocidos() -> dict[str, dict]:
    """{clave del nombre: {"j": nombre, "clubes": clubes donde está hoy, "ids": cuántos jugadores distintos se llaman así}}.
    Sale de los planteles de la página y de lo anotado a mano."""
    def datos(archivo: str) -> dict:
        t = (RAIZ / "web" / archivo).read_text(encoding="utf-8")
        return json.loads(t[t.index("= ") + 2:].rstrip().rstrip(";"))
    todos: dict[str, dict] = {}

    def sumar(nombre: str, club: str = "", ident: str = "") -> dict:
        c = todos.setdefault(clave_jugador(nombre), {"j": nombre, "clubes": set(), "ids": set(), "va": set()})
        c["clubes"] |= {club} - {""}
        c["ids"] |= {ident} - {""}
        return c
    for club, e in datos("planteles.js")["equipos"].items():
        for fila in e["jugadores"]:
            sumar(fila[0], club)
    nombres_id = {}
    for fila in datos("jugadores.js")["jugadores"]:
        sumar(fila[1], ident=fila[0])
        nombres_id[fila[0]] = fila[1]
    for ident, antes in OTROS_NOMBRES.items():   # el nombre que ESPN usaba lleva al mismo jugador
        if (actual := clave_jugador(nombres_id.get(ident, ""))) in todos:
            todos[clave_jugador(antes)] = todos[actual]
    for f in [*fichajes.leer_csv(fichajes.FICHAJES), *rumores.leer_csv(rumores.RUMORES)]:
        c = sumar(f["jugador"])
        c["va"] |= {f["llega_a"]} - {""}
        if f["sale_de"] and not c.get("anotado"):   # manda lo anotado a mano: ahí ya se comprobó quién es
            c["clubes"], c["anotado"] = {f["sale_de"]}, True
    return todos


def reconocer(nombre: str, quienes: dict[str, dict]) -> str:
    """El nombre con que ya se conoce al jugador: 'Maxi Falcón' es Maximiliano Falcón y 'González Metilli', Francisco González
    Metilli. Solo si calza con uno; si no, queda como viene."""
    k = clave_jugador(nombre)
    if k in quienes:
        return quienes[k]["j"]
    p = k.split()
    calzan = {c["j"] for x, c in quienes.items() if (q := x.split()) and len(q) >= 2 and (
        (len(p) >= 2 and q[-len(p):] == p) or (len(p) >= 2 and q[0].startswith(p[0][:4]) and len(p[0]) >= 4 and q[1:] == p[1:]))}
    return calzan.pop() if len(calzan) == 1 else nombre


def con_cargo(textos: list[str]) -> set[str]:
    """Técnicos, dirigentes, agentes y periodistas que nombran las noticias: no son fichajes."""
    veces = Counter(m[1] for x in textos for m in re.finditer(OFICIO + "(" + NOMBRE + ")", x))
    return {n for n, v in veces.items() if v >= 2 and len(n.split()) <= 4}


def jugadores_en(titulo: str, texto: str, quienes: dict[str, dict], no_son: set[str]) -> list[str]:
    """De quién trata la noticia: los nombres del título y, si solo trae el apellido, el nombre completo del texto.
    Si el título no nombra a nadie, el que más se repite al comienzo del texto."""
    t, inicio = f" {clave_jugador(titulo)} ", texto[:2200]
    junto, corrido = titulo + " . " + texto, f" {clave_jugador(titulo + ' ' + texto)} "

    def persona(n: str) -> bool:
        k = clave_jugador(n)
        return (len(k.split()) >= 2 and not NO_PERSONA.search(k) and not clubes_en(n) and not any(misma_persona(n, x) for x in no_son)
                and (k in quienes or not re.search(OFICIO + re.escape(n), junto)) and not re.search(re.escape(n) + r",? (?:es |como )?(?:el |nuevo )*(?:DT|técnico|entrenador|presidente)\b", junto) and f" no es {k} " not in t)
    veces: Counter = Counter()
    for n in re.findall(NOMBRE, junto):
        n = re.sub(r"['’]s?$", "", n)
        partes_n = re.sub(r"(?: (?:En|El|La|Los|Las|Su|Por|Pero|Durante|Con|Sin|Tras|Un|Una|Se|Lee|Suena))+$", "", n).split()   # lo que empieza la frase siguiente
        n = " ".join(partes_n[:next((i for i, x in enumerate(partes_n) if x in partes_n[:i] and x[0].isupper()), len(partes_n))])   # 'Diego Valdés Valdés'
        # 'Elche de España' no es una persona, y 'Tano Ortiz' es el técnico Fernando Ortiz.
        if persona(n) and (clave_jugador(reconocer(n, quienes)) in quienes or not re.search(r" (de|del) [A-ZÁÉÍÓÚÑ]", n) and (n in titulo or clave_jugador(n).split()[-1] not in {clave_jugador(x).split()[-1] for x in no_son})):
            veces[reconocer(n, quienes)] += 1
    for k, c in quienes.items():   # los conocidos se encuentran aunque el texto venga sin mayúsculas
        if len(k.split()) >= 2 and (n := corrido.count(f" {k} ")) and persona(c["j"]):
            veces[c["j"]] = max(n, veces[c["j"]])
    orden = sorted(veces, key=lambda n: (clave_jugador(n) not in quienes, -veces[n], -len(n)))
    elegidos: list[str] = []
    usados: set[str] = set()   # cada apellido del título es de una sola persona
    for n in orden:
        k = clave_jugador(n)
        apellidos = {a for a in k.split()[1:] if len(a) > 3 and f" {a} " in t} - usados
        if apellidos and (k in quienes or veces[n] >= 2 or f" {k} " in t or n in inicio):
            elegidos.append(n)
            usados |= apellidos
    if not elegidos:
        comienzo = f" {clave_jugador(inicio)} "
        por_apellido: dict[str, str] = {}   # 'Photosport Eugenio Raggio' y 'Eugenio Raggio' son uno: vale el más repetido
        for n in orden:
            por_apellido.setdefault(clave_jugador(n).split()[-1], n)
        cerca = sorted(((corrido.count(f" {ap} "), n) for ap, n in por_apellido.items() if f" {ap} " in comienzo), reverse=True)
        if cerca and cerca[0][0] >= 2 and (len(cerca) == 1 or cerca[0][0] > cerca[1][0]):
            elegidos.append(cerca[0][1])
    return elegidos


# Señales de hacia dónde va, con cada club ya reemplazado por una marca (@0, @1…).
LLEGA = r"@{0}(?: \w+){{0,2}} (?:present|oficializ|anunci|ficha|cierra|cerro|suma|asegura|negocia|quiere|busca|iria|avanza|acuerda|se refuerza|le da la bienvenida|hizo oficial|contrat|envi|ofrec|sondea|tendria|va por|insiste|mejora|firma)"
HACIA = r"(?:refuerzo|fichaje|jugador|arquero|volante|delantero|defensa|lateral|llega|llegara|regres|retorn|vuelve|vuelta|va|acerca|rumbo|ofrecido|opcion|firm|habla|contratacion|incorporacion|interes|pretend|ofrec|suena|jugara|asegura|cierra)\w*(?: (?!@)\w+){{0,4}} (?:a|al|en|con|para|hacia|de|del|por)(?: la| el)? @{0}\b"
DESDE = r"(?:\bdeja|dejar|dejo|salida de|sale de|salir de|ex|exjugador de|ante|contra|desde|durmio|pero no a|no a|no llega a|se despide de|dirigentes de|figura de|canteranos? de|formado en|formo en)(?: la| el| \w+ de)? @{0}\b"


def destino(texto: str, actuales: set[str]) -> str:
    """El club al que iría según cómo está escrito. Vacío si no queda claro."""
    t, hallados = llano(texto), clubes_en(texto)
    for i, c in enumerate(hallados):
        t = re.sub(rf"\b(?:{APODOS.get(c) or llano(c)})\b", f"@{i}", t)
    puntos = {}
    for i, c in enumerate(hallados):
        if c not in actuales:
            puntos[c] = 2 * bool(re.search(LLEGA.format(i), t)) + 2 * bool(re.search(HACIA.format(i), t)) - 3 * bool(re.search(DESDE.format(i), t))
    mejor = max(puntos.values(), default=0)
    ganan = [c for c, n in puntos.items() if n == mejor]
    if mejor > 0 and len(ganan) == 1:
        return ganan[0]
    return next(iter(puntos)) if len(hallados) == 1 and len(puntos) == 1 and mejor == 0 else ""


def quien_informa(texto: str, paginas: str, clubes: list[str], medio: str, filas, quienes: dict) -> tuple[list[str], str | None]:
    """(cuentas, club que lo anuncia). El origen es el citado, no el medio. Un club cuenta solo si la noticia trae una
    publicación de su cuenta comprobada."""
    for link in re.findall(r"https?://(?:www\.|mobile\.)?(?:twitter|x|instagram)\.com/[\w./-]+", paginas):
        f = duenio(link, filas)
        if f and f["tipo"] == "club" and f["nombre"] in clubes and re.search(r"/(status|p|reel)/", link):
            return [f"{f['red']} de {f['nombre']}"], f["nombre"]
    # Un medio de hinchas citado en la frase que nombra el destino es el origen, aunque la noticia cite a otros por otra cosa.
    frases = [(m[1] or "Un medio de hinchas", x) for x in re.split(r"(?<=[.!?])\s+", texto) for m in HINCHAS.finditer(x)]
    if hinchas := next((h for h, x in frases if clubes and clubes[-1] in clubes_en(x)), None):
        return [f"{hinchas} (sin anotar)"], None
    citados = [f["nombre"] for f in filas if f["tipo"] == "periodista" and any(re.search(rf"\b{re.escape(n)}\b", texto) for n in variantes(f["nombre"]))]
    if citados:
        return citados, None
    if frases:
        return [f"{frases[0][0]} (sin anotar)"], None
    for m in CITA.finditer(texto):
        n = m[1]
        if (otro := next((f["nombre"] for f in filas if f["red"] == "sitio" and f["tipo"] in ("prensa", "regional") and llano(f["nombre"]) in llano(n)), None)):
            return [otro], None
        if clubes_en(n) or NO_PERSONA.search(clave_jugador(n)) or clave_jugador(reconocer(n, quienes)) in quienes:
            continue
        return [f"{n} (sin anotar)"], None
    otros = [f["nombre"] for f in filas if f["tipo"] in ("prensa", "regional") and f["nombre"] != medio
             and re.search(rf"(?:[Ss]egún|información de|informó|reveló|adelantó|consignó)(?: \w+){{0,4}} {re.escape(f['nombre'])}\b", texto)]
    return (otros[:1] or [medio]), None


def variantes(nombre: str) -> set[str]:
    """'César Luis Merlo' también aparece como 'César Merlo', y 'Pedro Marín Navarro' como 'Pedro Marín'."""
    p = nombre.split()
    return {nombre} | ({f"{p[0]} {p[-1]}", " ".join(p[:2])} if len(p) == 3 and nombre != "Germán García Grova" else {" ".join(p[-2:])} if len(p) == 3 else set())


def que_dice(titulo: str, texto: str) -> str | None:
    """Una palabra de DICE. Manda el título; el comienzo del texto solo completa lo que el título calla, y nunca da por
    anunciado algo que el título no anuncia."""
    t, inicio = llano(titulo), llano(texto[:900])
    dice = next((d for d, r in SENALES.items() if re.search(r, t)), None)
    if dice is None and re.search(ANUNCIO, inicio):
        return "acuerdo"
    if dice in (None, "se va"):
        dice = next((d for d in ("acuerdo", "negocian") if re.search(SENALES[d], inicio)), dice)
    return dice or ("interés" if re.search(r"prestamo|regres|vuelve|vuelta|retorn|refuerz|fichaj", t) else None)


def leer_nota(titulo: str, texto: str, pagina: str, medio: str, quienes: dict, filas, equipos: list[str], cargos: set[str] = frozenset()) -> list[dict]:
    """Los movimientos que informa una noticia: [{jugador, de, a, dice, cuentas}]. Vacío si no trata de un fichaje.
    Un resumen del mercado, con muchos jugadores, queda como una sola fila para leer a mano."""
    t, inicio = llano(titulo), titulo + " . " + texto[:1500]
    if FUERA.search(t) or not MERCADO.search(t) or "femenin" in llano(texto[:1500]):
        return []
    nombrados = clubes_en(inicio)
    if RESUMEN.search(t):
        return [{"jugador": "", "de": "", "a": "", "dice": "resumen", "cuentas": [medio]}]
    if not set(nombrados) & set(equipos) or re.search(r"\b(dt|director tecnico|entrenador|tecnico)\b", t) or not (dice := que_dice(titulo, texto)):
        return []
    no_son = {n for n in cargos if clave_jugador(n) not in quienes} | {f["tecnico"] for f in fichajes.leer_csv(fichajes.TECNICOS)} | {f["nombre"] for f in filas if f["tipo"] == "periodista"}
    gente = jugadores_en(titulo, texto, quienes, no_son)
    if len(gente) > 3:
        return [{"jugador": "", "de": "", "a": "", "dice": "resumen", "cuentas": [medio]}]
    if dice == "se va" and len(gente) > 1:   # 'Wiemberg deja Colo-Colo y Ulloa queda solo': se va el que está junto al verbo
        ap = {g: clave_jugador(g).split()[-1] for g in gente}
        gente = [g for g in gente if re.search(rf"{ap[g]}(?: \w+){{0,1}} (?:{SENALES['se va']})|(?:{SENALES['se va']})(?: \w+){{0,2}} {ap[g]}", t)] or gente
    elif len(gente) > 1:   # 'De Tezanos se ilusiona con la llegada de Diez': se trata de Diez
        gente = [g for g in gente if re.search(rf"(?:llegada|fichaje|prestamo|pase|contratacion|salida|arribo|regreso) (?:de|del|por)(?: \w+){{0,2}} {clave_jugador(g).split()[-1]}\b", t)] or gente
    salida = []
    for jugador in gente:
        k = quienes.get(clave_jugador(jugador), {"clubes": set(), "va": set()})
        de = next((c for c in k["clubes"] if c in nombrados or f" {llano(c)} " in f" {llano(inicio)} "), "")
        en_titulo = a = destino(titulo, k["clubes"])
        # Si nombra el destino ya anotado y el título no dice otro, habla de lo mismo.
        a = a or next((c for c in k.get("va", ()) if c in nombrados or f" {llano(c)} " in f" {llano(inicio)} "), "") or ("" if dice == "se va" else destino(texto[:600], k["clubes"]))
        if k["clubes"] and not de and not en_titulo and a not in k.get("va", ()):   # nombra al jugador al pasar, sin su club
            continue
        if not {de, a} & set(equipos) or (not a and (not de or dice not in ("se va", "acuerdo"))):
            continue
        cuentas, club = quien_informa(texto, pagina, [c for c in (de, a) if c], medio, filas, quienes)
        if cuentas == [f"{jugador} (sin anotar)"]:
            cuentas = [medio]
        # La publicación del club dentro de la noticia confirma que lo anunció, aunque el título no lo diga.
        firme = "anuncia" if club and dice == "acuerdo" and re.search(ANUNCIO, llano(texto[:1500])) else dice
        salida.append({"jugador": jugador, "de": de, "a": a, "dice": firme, "cuentas": [medio] if medio in (de, a) else cuentas})
    return salida


# ---------------------------------------------------------------- red: solo lo permitido, de a una petición por sitio
class NoPermitido(Exception):
    pass


def reglas(robots: str) -> list[tuple[bool, str]]:
    """Las reglas de robots.txt que valen para este programa: las de su nombre o, si no hay, las de todos."""
    grupos, agentes, abierto = {}, [], False
    for linea in robots.splitlines():
        campo, _, valor = linea.split("#")[0].partition(":")
        campo, valor = campo.strip().lower(), valor.strip()
        if campo == "user-agent":
            agentes = [*agentes, valor.lower()] if abierto else [valor.lower()]
            abierto = True
            grupos.setdefault(valor.lower(), [])
        elif campo in ("allow", "disallow"):
            abierto = False
            for a in agentes:
                if valor:
                    grupos[a].append((campo == "allow", valor))
    return grupos.get(AGENTE.split("/")[0], grupos.get("*", []))


def permitido(link: str, de: list[tuple[bool, str]]) -> bool:
    """Gana la regla más larga que calza; si empatan, la que permite."""
    u = urlsplit(link)
    ruta, mejor = (u.path or "/") + (f"?{u.query}" if u.query else ""), (0, True)
    for permite, patron in de:
        fin, p = patron.endswith("$"), patron.rstrip("$")
        if re.match(".*".join(map(re.escape, p.split("*"))) + ("$" if fin else ""), ruta):
            mejor = max(mejor, (len(patron), permite))
    return mejor[1]


class Sitio:
    """Las peticiones a un sitio: con pausa, con su robots.txt a la vista y sin salir de su dominio."""
    def __init__(self, f: dict):
        self.f, self.s, self.ultima, self.pedidas = f, requests.Session(), 0.0, 0
        self.dominio = sitio(f["direccion"])
        self.s.headers["User-Agent"] = AGENTE
        self.reglas: list | None = None

    def _pedir(self, link: str) -> tuple[int, bytes]:
        for _ in range(4):
            if prohibido(link) or sitio(link) != self.dominio or urlsplit(link).scheme != "https":
                raise NoPermitido(f"lleva a {sitio(link)}")
            if self.reglas is not None and not permitido(link, self.reglas):
                raise NoPermitido("su robots.txt no lo permite")
            time.sleep(max(0.0, self.ultima + PAUSA - time.monotonic()))
            with self.s.get(link, timeout=20, stream=True, allow_redirects=False) as r:
                cuerpo = b""
                for trozo in r.iter_content(65536):
                    cuerpo += trozo
                    if len(cuerpo) > MAX_BYTES:
                        raise NoPermitido("la respuesta es demasiado grande")
            self.ultima, self.pedidas = time.monotonic(), self.pedidas + 1
            if r.is_redirect:
                link = urljoin(link, r.headers["Location"])
                continue
            return r.status_code, cuerpo
        raise NoPermitido("da demasiadas vueltas")

    def abrir(self, link: str) -> tuple[int, bytes]:
        if self.reglas is None:
            codigo, cuerpo = self._pedir(f"https://{urlsplit(self.f['direccion']).netloc}/robots.txt")
            if codigo >= 500 or codigo in (401, 403, 429):
                raise NoPermitido(f"su robots.txt responde {codigo}")
            self.reglas = [] if codigo >= 400 or cuerpo.lstrip()[:1] == b"<" else reglas(cuerpo.decode("utf-8", "replace"))
        return self._pedir(link)


def leer_fecha(texto: str) -> date | None:
    """La fecha en Chile. Acepta la de los RSS, la ISO y '20261223130000'."""
    texto = (texto or "").strip()
    try:
        d = datetime.strptime(texto, "%Y%m%d%H%M%S") if re.fullmatch(r"\d{14}", texto) else datetime.fromisoformat(texto) if re.match(r"\d{4}-", texto) else parsedate_to_datetime(texto)
    except (ValueError, TypeError):
        return None
    return d.astimezone(CHILE).date() if d.tzinfo else d.date()


def fecha_del_link(link: str) -> date | None:
    m = re.search(r"/(20\d\d)[-/](\d\d)[-/](\d\d)/", link)
    try:
        return date(*map(int, m.groups())) if m else None
    except ValueError:
        return None


def del_link(link: str) -> str:
    """Lo que dice la dirección de una noticia: la parte con más guiones. Sirve de título cuando el índice no lo trae."""
    return max(urlsplit(link).path.split("/"), key=lambda p: p.count("-") - 9 * bool(re.fullmatch(r"[\d-]+", p))).removesuffix(".html").removesuffix(".shtml").replace("-", " ")


def entradas(cuerpo: bytes) -> list[dict]:
    """Las noticias de un RSS o de un índice: [{link, titulo, fecha, texto}]."""
    cuerpo = cuerpo.strip()
    if re.search(rb"<!(DOCTYPE|ENTITY)", cuerpo[:2000], re.I):   # un RSS no los necesita y sirven para atacar al que lee
        raise ValueError("trae definiciones que no se aceptan")
    salida = []
    for nodo in ET.fromstring(cuerpo).iter():
        if nodo.tag.split("}")[-1] not in ("item", "url", "entry") or not len(nodo):
            continue
        campos: dict[str, str] = {}
        for x in nodo.iter():
            campos.setdefault(x.tag.split("}")[-1], (x.text or "").strip())
        link = campos.get("loc") or campos.get("link") or ""
        if link.startswith("http"):
            titulo = sin_etiquetas(campos.get("title", "")) if "title" in campos else ""
            fecha = fecha_del_link(link) or leer_fecha(campos.get("pubDate") or campos.get("publication_date") or campos.get("lastmod") or campos.get("published") or "")
            salida.append({"link": link, "titulo": titulo, "fecha": fecha, "texto": campos.get("encoded") or ""})
    return salida


def partes(pagina: str) -> tuple[str, str, date | None]:
    """(título, texto, fecha de publicación) de la página de una noticia. El texto son sus párrafos."""
    def meta(p: str) -> str:
        m = re.search(rf"<meta[^>]+(?:property|name)=[\"']{p}[\"'][^>]*content=\"([^\"]*)\"", pagina) or re.search(rf"<meta[^>]+content=\"([^\"]*)\"[^>]*(?:property|name)=[\"']{p}[\"']", pagina)
        return html.unescape(m[1]) if m else ""
    publicada = meta("article:published_time") or (re.search(r'"datePublished"\s*:\s*"([^"]+)"', pagina) or ["", ""])[1]
    h1 = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", pagina)
    limpia = re.sub(r"(?is)<(script|style|noscript|aside|nav|header|footer|form)\b.*?</\1>", " ", pagina)
    return meta("og:title") or (sin_etiquetas(h1[1]) if h1 else ""), " ".join(p for x in re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", limpia) if not re.match(r"(?i)(ver|lee|mira|revisa) también|te puede interesar|foto:", p := sin_etiquetas(x)))[:9000], leer_fecha(publicada)


def leer_sitio(f: dict, desde: date, vistas: set[str], quienes: dict) -> dict:
    """Lo nuevo de una fuente, solo en memoria: los links, el texto de los que parecen un fichaje y lo que no se pudo leer."""
    s, nuevas, avisos = Sitio(f), {}, []
    try:
        for indice in f["indice"].split():
            for anio in sorted({desde.year, date.today().year}) if "{anio}" in indice else [0]:
                base = indice.replace("{anio}", str(anio))
                for n in range(1, MAX_PAGINAS + 1):
                    codigo, cuerpo = s.abrir(base if n == 1 else f"{base}?paged={n}")
                    if codigo != 200:
                        if n == 1:
                            avisos.append(f"responde {codigo}")
                        break
                    lista = [e for e in entradas(cuerpo) if sitio(e["link"]) == s.dominio]
                    recientes = [e for e in lista if e["fecha"] and e["fecha"] >= desde and identidad(e["link"]) not in vistas]
                    antes = len(nuevas)
                    for e in recientes:
                        nuevas.setdefault(identidad(e["link"]), e)
                    # Los RSS de WordPress tienen más páginas; se sigue solo mientras todo sea nuevo.
                    if b"wordpress.org" not in cuerpo[:3000] or len(recientes) < len(lista) or len(nuevas) == antes:
                        break
    except NoPermitido as e:
        avisos.append(str(e))
    except (requests.RequestException, ET.ParseError, ValueError) as e:
        avisos.append(f"no se pudo leer ({type(e).__name__})")
    leidas, abiertas, quedaron = [], 0, 0
    propio = f["nombre"] if f["tipo"] == "club" else ""
    for e in nuevas.values():
        como = f"{e['titulo'] or del_link(e['link'])} {propio}".strip()
        t = llano(como)
        e["trata"] = bool(MERCADO.search(t) and not FUERA.search(t) and not FUERA_LINK.search(e["link"]) and (
            clubes_en(como) or "fichajes" in e["link"] or any(f" {k} " in f" {clave_jugador(como)} " for k in quienes)))
        if e["trata"]:
            e["pagina"], e["texto"], e["titulo"] = e["texto"], sin_etiquetas(e["texto"]), como
            if len(e["texto"]) < 400:   # el RSS no trae la noticia completa
                if abiertas >= MAX_NOTAS:
                    quedaron += 1
                    continue
                abiertas += 1
                try:
                    codigo, cuerpo = s.abrir(e["link"])
                except (NoPermitido, requests.RequestException):
                    continue
                if codigo == 200:
                    e["pagina"] = cuerpo.decode("utf-8", "replace")
                    titulo, e["texto"], publicada = partes(e["pagina"])
                    e["titulo"], e["fecha"] = f"{titulo or como} {propio}".strip(), publicada or e["fecha"]
                # Borrada, o vieja y solo actualizada: no cuenta como fuente.
                e["trata"] = codigo == 200 and e["fecha"] >= desde
        leidas.append(e)
    if quedaron:
        avisos.append(f"quedaron {quedaron} noticias para la próxima vez")
    return {"nombre": f["nombre"], "leidas": leidas, "avisos": avisos, "pedidas": s.pedidas}


def entender(resultados: list[dict], quienes: dict, filas, equipos: list[str]) -> list[dict]:
    """Las filas para guardar. Aquí se queda el texto: solo salen link, quién informa, fecha, jugador, clubes y una palabra."""
    cargos, salida = con_cargo([e["texto"] for r in resultados for e in r["leidas"] if e["trata"]]), []
    for r in resultados:
        for e in r["leidas"]:
            movs = leer_nota(e["titulo"], e["texto"], e["pagina"], r["nombre"], quienes, filas, equipos, cargos) if e["trata"] else []
            for m in movs or [{"jugador": "", "de": "", "a": "", "dice": "", "cuentas": [r["nombre"]]}]:
                salida.append({"link": e["link"], "cuenta": "; ".join(m["cuentas"]), "fecha": e["fecha"].isoformat(), "jugador": m["jugador"],
                               "clubes": f"{m['de']} > {m['a']}" if m["jugador"] else "", "dice": m["dice"]})
    return salida


# ---------------------------------------------------------------- lo guardado
def leer_guardadas() -> list[dict]:
    if not GUARDADAS.exists():
        return []
    with open(GUARDADAS, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def guardar(filas: list[dict]) -> None:
    """Reemplaza el archivo de una vez. Bota lo de mercados anteriores y los links sin fichajes de hace más de dos meses."""
    viejo = max(ABRE_MERCADO, datetime.now(CHILE).date() - timedelta(days=61)).isoformat()
    nuevo = GUARDADAS.with_suffix(".tmp")
    with open(nuevo, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUMNAS, lineterminator="\n")
        w.writeheader()
        w.writerows(x for x in filas if x["fecha"] >= (ABRE_MERCADO.isoformat() if x["jugador"] else viejo))
    nuevo.replace(GUARDADAS)


def equipos_primera() -> list[str]:
    """Los equipos del torneo, que salen de la base. Sin ella, termina con una frase que dice qué hacer."""
    try:
        hay = bool(equipos_en_base(ANTERIOR))
    except SystemExit:   # la base no responde
        hay = False
    if not hay:
        sys.exit("❌ Este comando saca los equipos del torneo de la base de partidos y no la encuentro: préndela con docker compose up -d o créala como dice docs/uso.md.")
    return equipos_torneo()


# ---------------------------------------------------------------- novedades
GRUPOS = ("Posibles anuncios oficiales", "Rumores nuevos", "Cambios de lo ya anotado", "Contradicciones")


def cuenta_como_fuente(c: str) -> bool:
    return not c.endswith("(sin anotar)")


def nivel(filas: list[dict], pasos: list[dict], de: str, a: str) -> tuple[str, str]:
    """(nivel, por qué) con las reglas de docs/uso.md. `pasos`: el historial ya anotado de ese rumor."""
    suyos = {c for club in (de, a) if club for c in (club, *(f"{r} de {club}" for r in ("X", "Instagram", "YouTube")))}
    if club := next((c for f in filas if f["dice"] == "anuncia" for c in f["cuenta"].split("; ") if c in suyos), None):
        return "Oficial", f"lo anuncia {club}"
    dicen = {"acuerdo": set(), "negocian": set(), "interés": set()}
    for f in filas:
        if (d := "acuerdo" if f["dice"] == "anuncia" else f["dice"]) in dicen:
            dicen[d] |= {clave_jugador(c) for c in f["cuenta"].split("; ") if cuenta_como_fuente(c)}
    for h in pasos:   # quien ya informó antes sigue contando, una sola vez
        d = {"Casi listo": "acuerdo", "Negocian": "negocian", "Suena": "interés"}.get(h["nivel"])
        if d:
            dicen[d] |= {clave_jugador(o) for o in (h["origen"], h["origen_2"]) if o}
    firmes, hablan = dicen["acuerdo"], dicen["acuerdo"] | dicen["negocian"]
    todas = hablan | dicen["interés"]
    if len(firmes) >= 2:
        return "Casi listo", f"{len(firmes)} fuentes distintas informan acuerdo"
    if len(hablan) >= 2:
        return "Negocian", f"{len(hablan)} fuentes distintas informan conversaciones o acuerdo"
    return ("Suena", "una sola fuente" if len(todas) == 1 else f"{len(todas)} fuentes, solo interés") if todas else ("sin nivel", "quien lo informa no está en data/fuentes.csv")


def juntar(filas: list[dict]) -> list[dict]:
    """Lo que habla de lo mismo: un jugador y el club al que iría. Una noticia que no dice el destino se suma al único que haya."""
    casos: dict[tuple, dict] = {}
    destinos: dict[str, set] = {}
    for f in filas:
        destinos.setdefault(clave_jugador(f["jugador"]), set()).add(f["clubes"].partition(" > ")[2])
    for f in sorted(filas, key=lambda x: x["fecha"]):
        k, (de, _, a) = clave_jugador(f["jugador"]), f["clubes"].partition(" > ")
        otros = destinos[k] - {""}
        a = a or (next(iter(otros)) if len(otros) == 1 else "")
        c = casos.setdefault((k, a), {"jugador": f["jugador"], "de": "", "a": a, "filas": []})
        c["de"] = c["de"] or de
        if identidad(f["link"]) not in {identidad(x["link"]) for x in c["filas"]}:   # un link repetido cuenta una vez
            c["filas"].append(f)
    return list(casos.values())


def clasificar(caso: dict, oficiales: list[dict], rum: list[dict], historial: list[dict], quienes: dict) -> dict | None:
    """Compara un caso con lo anotado. None si no trae nada nuevo."""
    k, a = clave_jugador(caso["jugador"]), caso["a"]
    filas = caso["filas"]
    dicen = {f["dice"] for f in filas}
    pasos = [h for h in historial if clave_jugador(h["jugador"]) == k]
    suyos = [h for h in pasos if h["llega_a"] == a]
    anotado = [f for f in oficiales if clave_jugador(f["jugador"]) == k]
    igual = next((f for f in anotado if f["llega_a"] == a and a), None) or next((f for f in anotado if not a or not f["llega_a"]), None)
    n, porque = nivel(filas, suyos, caso["de"], a)
    quien = quienes.get(k, {"clubes": set(), "ids": set()})
    notas = []
    if len(quien["clubes"]) > 1 or len(quien["ids"]) > 1:
        notas.append("hay más de un jugador con ese nombre: comprueba cuál es")
    elif quien["clubes"] and not caso["de"] and a not in quien["clubes"]:
        notas.append(f"la noticia no nombra a {', '.join(sorted(quien['clubes']))}, su club: puede ser otro con el mismo nombre")
    salida = {**caso, "de": caso["de"] or (next(iter(quien["clubes"])) if len(quien["clubes"]) == 1 else ""), "nivel": n, "porque": porque, "notas": notas}
    actual = suyos[-1]["nivel"] if suyos else None

    def en(grupo: int, aviso: str = "") -> dict:
        return {**salida, "grupo": GRUPOS[grupo], "notas": [aviso, *notas] if aviso else notas}
    ultimo = {}
    for h in pasos:
        ultimo[h["llega_a"]] = h["nivel"]
    abiertos = {d for d, x in ultimo.items() if x in rumores.ABIERTOS}
    firmado = next((f for f in anotado if f["estado"] == "oficial" and f["llega_a"] and f["tipo"] != "retorno"), None)
    if firmado and a and a != firmado["llega_a"] and a not in (firmado["sale_de"],) and dicen != {"se va"}:
        return en(3, f"ya está anotado como oficial en {firmado['llega_a']}")
    if firmado and (not a or a in (firmado["llega_a"], firmado["sale_de"])):
        return None
    if "se cae" in dicen and (abiertos or (igual and igual["estado"] != "oficial")):
        return en(3, f"está anotado{' como ' + actual if actual else ''}, pero una noticia lo descarta o lo desmiente")
    if a and abiertos and a not in abiertos and dicen - {"se va", "se cae"}:
        return en(3, f"está anotado como rumor hacia {', '.join(sorted(abiertos))}")
    if n == "Oficial":
        return None if igual and igual["estado"] == "oficial" else en(0)
    if "anuncia" in dicen and not (igual and igual["estado"] == "oficial"):
        return en(0, "la prensa lo da por anunciado: falta ver la publicación en la cuenta comprobada del club")
    if actual:
        orden = ("Suena", "Negocian", "Casi listo")
        return en(2, f"está como {actual} y subiría a {n}") if n in orden and actual in orden and orden.index(n) > orden.index(actual) else None
    if igual and (igual["estado"] == "oficial" or not dicen - {"se va"}):
        return None
    if dicen <= {"se va", "se cae"}:
        return en(2, "sería una salida; no está anotada") if not a and dicen == {"se va"} else None
    return en(2, "está por confirmar en data/fichajes.csv") if igual else en(1)


def mostrar(casos: list[dict]) -> None:
    for grupo in GRUPOS:
        suyos = sorted((c for c in casos if c["grupo"] == grupo), key=lambda c: c["filas"][-1]["fecha"], reverse=True)
        print(f"\n{grupo}: {len(suyos)}")
        for c in suyos:
            ruta = f"{c['de'] or 'club sin dato'} > {c['a'] or 'destino sin dato'}"
            print(f"\n  {c['jugador']}: {ruta}\n    Nivel: {c['nivel']} ({c['porque']})")
            for n in c["notas"]:
                print(f"    Ojo: {n}")
            for f in sorted(c["filas"], key=lambda f: f["fecha"], reverse=True)[:6]:
                print(f"    {f['fecha']}  {f['dice']}, según {f['cuenta']}\n      {f['link']}")
            if len(c["filas"]) > 6:
                print(f"    y {len(c['filas']) - 6} links más")


def anotado() -> tuple[list[dict], list[dict], list[dict]]:
    return fichajes.leer_csv(fichajes.FICHAJES), rumores.leer_csv(rumores.RUMORES), rumores.leer_csv(rumores.HISTORIAL)


def recientes(dias: int) -> list[dict]:
    desde = max(ABRE_MERCADO, datetime.now(CHILE).date() - timedelta(days=dias)).isoformat()
    return [f for f in leer_guardadas() if f["fecha"] >= desde]


def sin_novedades(filas: list[dict], equipos: list[str]) -> list[str]:
    hay = {c for f in filas if f["jugador"] for c in f["clubes"].split(" > ")}
    return [e for e in equipos if e not in hay]


def novedades(dias: int = DIAS) -> list[dict]:
    empieza, fuentes, equipos = time.monotonic(), leer(), equipos_primera()
    if malos := errores(fuentes):
        sys.exit("\n".join(f"❌ {m}" for m in malos))
    desde = max(ABRE_MERCADO, datetime.now(CHILE).date() - timedelta(days=dias))
    guardadas, quienes = leer_guardadas(), conocidos()
    vistas = {identidad(f["link"]) for f in guardadas}
    leibles = [f for f in fuentes if f["lectura"] != "a mano"]
    with ThreadPoolExecutor(len(leibles)) as varios:   # cada sitio por su lado; dentro de un sitio, de a una petición
        resultados = list(varios.map(lambda f: leer_sitio(f, desde, vistas, quienes), leibles))
    guardar([*guardadas, *entender(resultados, quienes, fuentes, equipos)])
    filas = [f for f in recientes(dias) if f["jugador"]]
    oficiales, rum, historial = anotado()
    casos = [x for c in juntar(filas) if (x := clasificar(c, oficiales, rum, historial, quienes))]
    print(f"Desde el {desde}. Son propuestas: nada se anota solo. Lee la noticia antes de copiar algo a data/.")
    mostrar(casos)
    if resumenes := sorted({(f["fecha"], f["cuenta"], f["link"]) for f in recientes(dias) if f["dice"] == "resumen"}, reverse=True):
        print("\nResúmenes del mercado, con muchos jugadores. Léelos a mano:")
        for r in resumenes:
            print("  {}  {}\n    {}".format(*r))
    leidas = sum(len(r["leidas"]) for r in resultados)
    print(f"\nLeí {leidas} links nuevos de {len(leibles)} fuentes con {sum(r['pedidas'] for r in resultados)} peticiones en {time.monotonic() - empieza:.0f} segundos. "
          f"Quedaron {len({f['link'] for f in filas})} noticias de fichajes y {len(casos)} propuestas.")
    for r in resultados:
        for a in r["avisos"]:
            print(f"⚠️  {r['nombre']}: {a}.")
    if faltan := sin_novedades(filas, equipos):
        print(f"\nClubes sin cobertura, ninguna noticia de fichajes: {', '.join(faltan)}. Míralos con: python src/noticias.py revisar")
    propios = {f["nombre"] for f in leibles if f["tipo"] == "club"}
    print(f"Clubes cuyo sitio no se lee, solo por la prensa: {', '.join(e for e in equipos if e not in propios)}.")
    fichajes.cargar_avisos(equipos)
    print("A mano: las redes sociales y " + ", ".join(f["nombre"] for f in fuentes if f["red"] == "sitio" and f["lectura"] == "a mano" and f["tipo"] != "club") + ".")
    return casos


# ---------------------------------------------------------------- agregar a mano
def preguntar(texto: str, revisar, ayuda: str = "") -> str:
    """Pregunta hasta que la respuesta sirva. `revisar` devuelve el error, o None."""
    while True:
        r = " ".join(input(f"{texto}: ").split())
        if not (malo := revisar(r)):
            return r
        print(f"  {malo}{'. ' + ayuda if ayuda else ''}")


def parecida(c: str, r: str, filas) -> str | None:
    """Una cuenta comprobada que se escribe casi igual: señal de una cuenta falsa."""
    todas = {cuenta(f["direccion"]): f for f in filas if f["comprobada"] == "sí" and f["red"] == r}
    cerca = difflib.get_close_matches(c, [x for x in todas if x], n=1, cutoff=0.75)
    return f"@{cerca[0]}, de {todas[cerca[0]]['nombre']}" if cerca else None


def agregar(link: str) -> dict:
    filas, guardadas, equipos = leer(), leer_guardadas(), equipos_primera()
    link = link.strip()
    if not re.fullmatch(r"https?://[^\s/]+\.[^\s/]+/\S+", link) or any(ord(c) < 33 for c in link):
        sys.exit("❌ Eso no es el link de una publicación o noticia.")
    if prohibido(link) and not red(link):
        sys.exit(f"❌ {sitio(link)} no se usa como fuente.")
    ya = {f["jugador"] for f in guardadas if identidad(f["link"]) == identidad(link) and f["jugador"]}
    if ya:
        sys.exit(f"❌ Ese link ya está anotado, con {', '.join(sorted(ya))}. Cuenta una sola vez.")
    r = red(link)
    if r and r not in ("X", "Instagram", "YouTube"):
        sys.exit(f"❌ {r}: no hay cuentas comprobadas de esa red en data/fuentes.csv.")
    if r:
        print(f"Es de {r}: no lo abro. Responde con lo que ves en la publicación.")
        if "/" not in identidad(link) or identidad(link).startswith(sitio(link)):
            sys.exit("❌ Ese link es de una cuenta, no de una publicación.")
        c = cuenta(link)
        if not c:
            c = preguntar("El link no dice la cuenta. ¿Cuál es? (sin @)", lambda x: None if re.fullmatch(r"@?[A-Za-z0-9_.\-]{2,40}", x) else "escribe solo la cuenta").removeprefix("@")
            link = con_cuenta(link, c)
        f = duenio(link, filas)
        if not f:
            cerca = parecida(c.lower(), r, filas)
            sys.exit(f"❌ @{c} no es una cuenta comprobada de data/fuentes.csv{'. Se parece a ' + cerca + ': puede ser falsa' if cerca else ''}. No la uso.")
        link, origen = con_cuenta(link, f["direccion"].rstrip("/").split("/")[-1].removeprefix("@")), f["nombre"] if f["tipo"] == "periodista" else f"{r} de {f['nombre']}"
        print(f"Cuenta comprobada: {r} de {f['nombre']}.")
        if preguntar("¿La publicación sigue en línea y la viste en esa cuenta, no en una captura? (s/n)", lambda x: None if x.lower() in ("s", "n") else "responde s o n").lower() == "n":
            sys.exit("❌ Una publicación borrada o una captura sin link no cuenta como fuente.")
    else:
        medio = next((f["nombre"] for f in filas if f["red"] == "sitio" and sitio(f["direccion"]) == sitio(link)), MEDIOS.get(sitio(link)))
        if not medio:
            sys.exit(f"❌ {sitio(link)} no es un medio conocido. Agrégalo a data/fuentes.csv si corresponde.")
        citado = preguntar(f"¿A quién cita {medio}? (periodista o club; Enter si informa por su cuenta)", lambda x: None if not x or re.fullmatch(r"[^\W\d_][\w .'’\-]{2,40}", x) else "escribe solo el nombre")
        origen = next((f["nombre"] for f in filas if citado and f["tipo"] in ("periodista", "club") and (misma_persona(citado, f["nombre"]) or clave(citado) == clave(f["nombre"]))), f"{citado} (sin anotar)" if citado else medio)
    quienes = conocidos()
    jugador = preguntar("Jugador (nombre y apellido)", lambda x: None if re.fullmatch(r"[^\W\d_][^\W\d_ .'’\-]*(?:[ .'’\-]+[^\W\d_]+)+", x) and len(x) <= 50 else "escribe nombre y apellido, solo letras")
    k = quienes.get(clave_jugador(jugador))
    if k:
        jugador = k["j"]
        print(f"  Lo conozco: {jugador}, {', '.join(sorted(k['clubes'])) or 'sin club anotado'}.")

    def club(x: str) -> str | None:
        return "club: solo letras, hasta 40" if x and not re.fullmatch(r"[\w .'’\-]{2,40}", x) else error_club(x) if x else None
    de = preguntar("Club del que sale (Enter si no lo dice)", club)
    a = preguntar("Club al que llega (Enter si no lo dice)", club)
    if not {de, a} & set(equipos) or de == a:
        sys.exit("❌ Uno de los dos clubes tiene que ser de Primera, y no pueden ser el mismo.")
    if k and k["clubes"] and de and de not in k["clubes"] and a not in k["clubes"]:
        print(f"  Ojo: el {jugador} que conozco es de {', '.join(sorted(k['clubes']))}. Puede ser otro con el mismo nombre.")

    def dia(x: str) -> str | None:
        d = rumores.leer_fecha(x)
        return "va como AAAA-MM-DD" if d is None else "todavía no llega" if d > datetime.now(CHILE).date() else f"es de otro mercado: este empezó el {ABRE_MERCADO}" if d < ABRE_MERCADO else None
    fecha = preguntar("Fecha de la publicación (AAAA-MM-DD)", dia)
    print("¿Qué dice? " + ", ".join(f"{i}: {d}" for i, d in enumerate(DICE, 1)))
    dice = DICE[int(preguntar("Número", lambda x: None if x.isdigit() and 1 <= int(x) <= len(DICE) else f"va de 1 a {len(DICE)}")) - 1]
    if r and dice == "anuncia" and origen.partition(" de ")[2] not in (de, a) and " de " in origen:
        print("  Ojo: la cuenta no es de ninguno de los dos clubes, así que no vale como anuncio oficial.")
    fila = {"link": link, "cuenta": origen, "fecha": fecha, "jugador": jugador, "clubes": f"{de} > {a}", "dice": dice}
    guardar([*(g for g in guardadas if identidad(g["link"]) != identidad(link)), fila])
    n, porque = nivel([fila], [], de, a)
    print(f"✅ Guardado como propuesta en data/{GUARDADAS.name}. Por sí solo sería: {n} ({porque}). Para verlo junto a lo demás: python src/noticias.py novedades")
    return fila


# ---------------------------------------------------------------- revisar a mano
def revisar(dias: int = DIAS, de_a: int = 3) -> None:
    """Abre las cuentas comprobadas en el navegador de siempre. No lee nada de esas páginas."""
    filas, equipos = leer(), equipos_primera()
    fichajes.cargar_avisos(equipos)   # recuerda los vencidos: la lista de la FIFA se abre aquí
    faltan = sin_novedades([f for f in recientes(dias) if f["jugador"]], equipos)
    paginas = [(f"{f['nombre']}, {f['red']}", f["direccion"]) for e in faltan for f in filas
               if f["tipo"] == "club" and f["nombre"] == e and f["comprobada"] == "sí" and not (f["red"] == "sitio" and f["lectura"] != "a mano")]
    paginas.append(("FIFA, clubes que no pueden inscribir", next(f["direccion"] for f in filas if f["nombre"] == "FIFA")))
    print(f"{len(faltan)} clubes sin novedades en {dias} días. Son {len(paginas)} páginas, de a {de_a}. Si ves algo: python src/noticias.py agregar LINK")
    for i in range(0, len(paginas), de_a):
        for nombre, link in paginas[i:i + de_a]:
            print(f"  {nombre}: {link}")
            webbrowser.open(link)
        if i + de_a < len(paginas) and input("Enter para seguir, n para terminar: ").strip().lower() == "n":
            return


def ver_fuentes() -> None:
    filas = leer()
    if malos := errores(filas):
        sys.exit("\n".join(f"❌ {m}" for m in malos))
    print(f"✅ {len(filas)} fuentes, sin errores.")
    for titulo, cuales in (("Se leen con el programa", [f for f in filas if f["lectura"] != "a mano"]), ("Sitios a mano", [f for f in filas if f["lectura"] == "a mano" and f["red"] == "sitio"]),
                           ("Cuentas comprobadas", [f for f in filas if f["red"] != "sitio" and f["comprobada"] == "sí"]), ("Sin comprobar, no se usan", [f for f in filas if f["comprobada"] != "sí"])):
        print(f"\n{titulo}: {len(cuales)}\n  " + "\n  ".join(f"{f['nombre']}, {f['red']}: {f['direccion'] or 'sin dirección'}" + (f". {f['nota']}" if f["nota"] else "") for f in cuales))


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["novedades"]:
            novedades()
        case ["novedades", "--dias", n] if n.isdigit() and 1 <= int(n) <= 60:
            novedades(int(n))
        case ["agregar", link]:
            agregar(link)
        case ["revisar"]:
            revisar()
        case ["fuentes"]:
            ver_fuentes()
        case _:
            print(__doc__)
