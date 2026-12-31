"""Unifica nombres de equipos entre fuentes (API-Football, ESPN, ...) y nombres de jugadores.

Uso:
    python src/nombres.py      # lista los nombres en la base y cómo quedan unificados
"""
import re
import sys
import unicodedata
from typing import NamedTuple


NOMBRES = {
    "colo colo": "Colo-Colo",
    "universidad de chile": "U. de Chile",
    "universidad catolica": "U. Católica",
    "universidad de concepcion": "U. de Concepción",
    "concepcion": "Deportes Concepción",
    "coquimbo unido": "Coquimbo Unido",
    "everton": "Everton",
    "union la calera": "U. La Calera",
    "la serena": "La Serena",
    "limache": "Limache",
    "nublense": "Ñublense",
    "ohiggins": "O'Higgins",
    "audax italiano": "Audax Italiano",
    "union espanola": "Unión Española",
    "iquique": "Deportes Iquique",
    "copiapo": "Deportes Copiapó",
    "curico unido": "Curicó Unido",
    "cobresal": "Cobresal",
    "huachipato": "Huachipato",
    "palestino": "Palestino",
    "antofagasta": "Antofagasta",
    "cobreloa": "Cobreloa",
    "magallanes": "Magallanes",
    "san luis": "San Luis",
    "santiago wanderers": "Santiago Wanderers",
    "melipilla": "Deportes Melipilla",
    "temuco": "Deportes Temuco",
    # Solo Primera B y Copa Chile (src/primera_b.py)
    "barnechea": "Barnechea",
    "fernandez vial": "Fernández Vial",
    "iberia": "Iberia",
    "puerto montt": "Deportes Puerto Montt",
    "rangers": "Rangers",
    "recoleta": "Deportes Recoleta",
    "san marcos de arica": "San Marcos de Arica",
    "santa cruz": "Deportes Santa Cruz",
    "santiago morning": "Santiago Morning",
    "union san felipe": "Unión San Felipe",
    "valdivia": "Deportes Valdivia",
}

ALIAS = {
    "everton de vina": "everton",
    "everton de vina del mar": "everton",
    "u catolica": "universidad catolica",
    "u de chile": "universidad de chile",
    "u de concepcion": "universidad de concepcion",
    "u la calera": "union la calera",
    "a italiano": "audax italiano",
    "d la serena": "la serena",
    "everton cd": "everton",
    "san luis de quillota": "san luis",
    "san luis quillota": "san luis",
    "coquimbo": "coquimbo unido",
    "u concepcion": "universidad de concepcion",
    "union wanderers": "santiago wanderers",
    "athletic club barnechea": "barnechea",
    "ac barnechea": "barnechea",
    "a c barnechea": "barnechea",
    "arturo fernandez vial": "fernandez vial",
    "rangers de talca": "rangers",
    "san marcos": "san marcos de arica",
    "green cross t": "temuco",          # así llama a Deportes Temuco la fuente de src/historica.py
}


def clave(nombre: str) -> str:
    """'Deportes Concepción' -> 'concepcion'; 'Colo-Colo' -> 'colo colo'."""
    s = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode()
    s = s.lower().replace("-", " ").replace(".", " ").replace("'", "")
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^(deportes|cd|club deportivo) ", "", s)
    return ALIAS.get(s, s)


_avisados: set[str] = set()


def canonico(nombre: str) -> str:
    """Nombre unificado. Si el equipo no está en NOMBRES, avisa una vez y usa el nombre tal cual."""
    k = clave(nombre)
    if k in NOMBRES:
        return NOMBRES[k]
    if nombre not in _avisados:
        _avisados.add(nombre)
        print(f"⚠️  Equipo sin unificar: '{nombre}' (clave '{k}'). Agrégalo a NOMBRES o ALIAS en src/nombres.py.",
              file=sys.stderr)
    return nombre.strip()


# ---------------------------------------------------------------- jugadores
ABREVIADO = re.compile(r"^([A-Za-zÀ-ÿÑñ])\.\s*(.+)$")   # "J. Giani"


def clave_jugador(nombre: str) -> str:
    """'Bastián Yáñez' y 'BASTIAN YAÑEZ' -> 'bastian yanez'. Sin tildes, mayúsculas ni signos."""
    s = unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", " ", s.replace("'", ""))
    return re.sub(r"\s+", " ", s).strip()


def mejor_nombre(variantes: list[str]) -> str:
    """Entre las formas de escribir a un jugador: la completa (no 'J. Giani'), con más tildes y la más usada."""
    conteo: dict[str, int] = {}
    for v in variantes:
        v = re.sub(r"\s+", " ", (v or "").strip())
        if v:
            conteo[v] = conteo.get(v, 0) + 1
    if not conteo:
        return ""

    def puntaje(v: str):
        tildes = sum(1 for c in v if ord(c) > 127)
        return (not ABREVIADO.match(v), tildes, conteo[v], len(v))
    return max(conteo, key=puntaje)


# Nombres que ESPN escribe sin tilde, por su identificador. Solo están los confirmados en Wikipedia en español
# (plantel del club o artículo del jugador, 22 de diciembre de 2026). Cambia lo que se muestra, no la base ni los goles.
CON_TILDE = {
    "136984": "César Pinares",           # Audax Italiano
    "394551": "Benjamín Valenzuela",     # Cobresal
    "338866": "Lautaro Pastrán",         # Colo-Colo
    "379438": "Nicolás Johansen",        # Coquimbo Unido
    "274529": "Cristián Zavala",         # Coquimbo Unido
    "104321": "Joaquín Larrivey",        # Deportes Concepción
    "320589": "Josué Ovalle",            # Everton
    "168482": "Nicolás Vargas",          # Huachipato
    "287342": "Yerko González",          # Limache
    "153905": "César Fuentes",           # Limache
    "276389": "Bastián Yáñez",           # O'Higgins
    "147228": "Sebastián Gallegos",      # Palestino
    "401113": "Ian Alegría",             # Palestino
    "284213": "Matías Palavecino",       # U. Católica
    "199153": "Tomás Astaburuaga",       # U. Católica
    "101277": "Cristián Cuevas",         # U. Católica
    "345276": "Agustín Arce",            # U. de Chile
    "205198": "Fabián Hormazábal",       # U. de Chile
    "256113": "Moisés Torres",           # U. de Concepción
    "209622": "Nicolás Araya",           # Deportes Concepción
    "253932": "Matías Bórquez",          # Limache
    "286861": "José Sanhueza",           # U. de Concepción
    # Confirmados en la plantilla de 2027 del club en Wikipedia en español, 31 de diciembre de 2026
    "265882": "Óliver Rojas",            # Audax Italiano
    "200689": "Álvaro Delgado",          # Cobreloa
    "181846": "Bastián San Juan",        # Cobreloa
    "205044": "Sebastián Zúñiga",        # Cobreloa
    "382913": "Aníbal Gajardo",          # Cobresal
    "289048": "Benjamín Ramírez",        # Cobresal
    "382910": "Yair Guzmán",             # Cobresal
    "339096": "Bastián Silva",           # Colo-Colo
    "402359": "Sebastián Vega",          # Colo-Colo
    "204805": "Benjamín Gazzolo",        # Coquimbo Unido
    "421102": "Diego Chávez",            # Coquimbo Unido
    "302918": "Elvis Hernández",         # Coquimbo Unido
    "401132": "Amaro León",              # Everton
    "259195": "Benjamín Berríos",        # Everton
    "365956": "Gustavo Charrupí",        # Everton
    "205426": "Joaquín Moya",            # Everton
    "401126": "José Hernández",          # Everton
    "388813": "Álvaro Abarzúa",          # Huachipato
    "302208": "Fabricio Díaz",           # La Serena
    "308112": "Joaquín Gutiérrez",       # La Serena
    "399361": "Martín Zepeda",           # La Serena
    "297130": "Diego Carreño",           # O'Higgins
    "235829": "Omar Carabalí",           # O'Higgins
    "120602": "Ariel Martínez",          # Palestino
    "381140": "Nicolás L'Huillier",      # U. Católica
    "419731": "Agustín Korn",            # U. de Chile
    "410338": "Andrés Bolaño",           # U. de Chile
    "360439": "Elías Rojas",             # U. de Chile
    "345354": "Jhon Cortés",             # U. de Chile
    "343230": "Claudio Chandía",         # Ñublense
    "142502": "Joaquín González",        # Ñublense
}

# Nombres que ESPN trae a medias, por su identificador. Confirmados el 22 de diciembre de 2026 en las fuentes de cada línea.
COMPLETOS = {
    "199042": "César Dutra",             # Limache. Ficha de campeonatochileno.cl (ANFP) y Emol, 9 de septiembre de 2026
    "3142611": "Gedeón Díaz",            # Colo-Colo. N.º 54 en canchallena.lanacion.com.ar y africatopsports.com, igual que en ESPN
    "422218": "Franco Garrido",          # Colo-Colo. Emol, 15 de mayo de 2026, y Al Aire Libre
    "399490": "Cristóbal Zambrano",      # D. Concepción. Ficha de campeonatochileno.cl (ANFP) y Soccerway
}

# Jugadores que ESPN llama por un nombre y la prensa por otro. Cada uno lleva su fuente. Solo cambia lo que se muestra.
DE_PRENSA = {
    "141825": "Javier Correa",           # Colo-Colo. Pauta, 9 de noviembre de 2026, y los titulares de su propia ficha en ESPN
    "301762": "Aaron Astudillo",         # Cobresal. Ficha de campeonatochileno.cl (ANFP)
    "380433": "Ian Garguez",             # Palestino. Wikipedia en inglés y FotMob
    "272821": "Steffan Pino",            # Cobresal. Ficha de campeonatochileno.cl (ANFP) y RedGol
    "252099": "Augusto Aguirre",         # Limache. Ficha de campeonatochileno.cl (ANFP)
    "185797": "Brayan Véjar",            # D. Concepción. Wikipedia en inglés y Soccerway
    "307472": "Sergio Núñez",            # Huachipato. Al Aire Libre, al presentarlo el club
    "289045": "Daniel González",         # U. Católica. RedGol y ficha de campeonatochileno.cl (ANFP)
    "134171": "Lorenzo Reyes",           # Ñublense. Cancha Llena y FotMob
    "310726": "Nicolás Ferreyra",        # U. La Calera. PrensaFútbol. El 180904 es otro del mismo nombre (U. La Calera 2024 y La Serena 2025)
    # Wikipedia: la plantilla de 2027 del club en la edición en español, 31 de diciembre de 2026. Muchos son juveniles que ESPN trae con
    # todos sus nombres y apellidos.
    "238838": "Marco Collao",            # Audax Italiano. Wikipedia
    "399824": "Martín Jiménez",          # Audax Italiano. Wikipedia
    "3098390": "Camilo Orellana",        # Cobreloa. Su ficha en cobreloa.cl y Wikipedia
    "3098391": "Esteban Gallardo",       # Cobreloa. Wikipedia
    "222011": "Jorge Gatica",            # Cobreloa. Su ficha en cobreloa.cl y Wikipedia
    "380924": "Milan Roki",              # Cobresal. Su ficha en cdcobresal.cl y Wikipedia
    "309472": "Franco Frías",            # Cobresal. Su ficha en cdcobresal.cl y Wikipedia
    "5335746": "Maikel Peña",            # Colo-Colo. Wikipedia
    "182085": "Marcos Bolados",          # Colo-Colo. Wikipedia
    "382774": "Martín Mundaca",          # Coquimbo Unido. Su ficha en coquimbounido.cl y Wikipedia
    "3099639": "Joaquín Rojas",          # Coquimbo Unido. Wikipedia
    "5330609": "Salvador Muñoz",         # Coquimbo Unido. Wikipedia
    "3142813": "Benjamín Sepúlveda",     # Deportes Concepción. Wikipedia
    "3099021": "Claudio Toro",           # Deportes Concepción. elconce.cl y Wikipedia
    "3099655": "Tomás Carrillo",         # Deportes Concepción. elconce.cl y Wikipedia
    "3102246": "David Larrahondo",       # Huachipato. Wikipedia
    "420988": "Martin Smith",            # Limache. Wikipedia
    "306798": "Nicolás Meza",            # Palestino. Su ficha en palestino.cl y Wikipedia
    "361187": "Juan Francisco Rossel",   # U. Católica. Wikipedia
    "3101220": "Mathías Contreras",      # U. Católica. Wikipedia
    "3112746": "Diego Cofré",            # U. de Chile. Wikipedia
    "271216": "Michael Vadulli",         # Audax Italiano. audaxitaliano.cl, ficha de la ANFP y Wikipedia
    "170552": "Jovany Campusano",        # Ñublense. Ficha de campeonatochileno.cl (ANFP) y Wikipedia
}
# El nombre anterior sigue sirviendo para encontrarlos en el buscador y para los links de sus fichas.
OTROS_NOMBRES = {
    "141825": "Marcelo Correa", "301762": "Aaron Astullido", "380433": "Ian Gargues", "272821": "Stefan Pino", "252099": "Augosto Aguirre",
    "185797": "Bryan Vejar", "307472": "Sergio Ñúñez", "289045": "Daniel Gónzalez", "134171": "Lolo Reyes", "310726": "Brian Nicolas Ferreyra",
    "238838": "Marco Collao Ramos", "399824": "Martín Vicente Jiménez Salinas", "3098390": "Camilo Esteban Orellana Cornejo",
    "3098391": "Esteban Moisés Gallardo Cerda", "222011": "Jorge Gática", "380924": "Milán Roki", "309472": "Franco Farías",
    "5335746": "Maikel Jhoan Peña Mera", "182085": "Marco Bolados", "382774": "Martín Barraza", "3099639": "Joaquín Esteban Rojas Torres",
    "5330609": "Salvador Marcel Muñoz Bizien", "3142813": "Benjamín Ignacio Sepúlveda Bizama", "3099021": "Claudio Bairon Toro Soto",
    "3099655": "Tomas Alonso Carrillo Zurita", "3102246": "David Larrahondo Caicedo", "420988": "Martins Smith",
    "306798": "Nicolás Alonso Meza Muñoz", "361187": "Juan Rossel", "3101220": "Mathias Ignacio Contreras Blanco",
    "3112746": "Diego Antonio Cofré Núñez", "271216": "Michael Fuentes", "170552": "Giovanni Campusano",
}
NOMBRES_JUGADORES = CON_TILDE | COMPLETOS | DE_PRENSA


class Homonimo(NamedTuple):
    """La otra persona que ESPN guarda bajo el número de alguien: su número propio y los años en que juega en ese equipo."""
    propio: str
    desde: int
    hasta: int | None = None      # None: sigue ahí
    por_confirmar: bool = False


# ESPN junta en un número a dos personas. (número, equipo del que no es su dueño): quién es. Fuera de esos años, el mismo
# número en ese equipo es el dueño. Se detectaron en las alineaciones de 2017 a 2026: el número aparece en los dos equipos
# de un partido, en dos clubes el mismo día o alternando entre clubes. Los que van "por confirmar" solo alternan una vez.
DOS_PERSONAS = {
    ("222007", "Audax Italiano"): Homonimo("222007-audax", 2024),        # Mario Sandoval Molina; el dueño es Mario Sandoval Toro
    ("202487", "Cobresal"): Homonimo("202487-cobresal", 2020, 2020),     # Facundo Castro (O'Higgins)
    ("202540", "Palestino"): Homonimo("202540-palestino", 2017, 2020),   # Sebastián Silva (Coquimbo Unido y Cobresal)
    ("116462", "San Luis"): Homonimo("116462-sanluis", 2018, 2018),      # Maximiliano Rodríguez (Huachipato)
    ("179904", "Cobresal"): Homonimo("179904-cobresal", 2024),           # Matías Sepúlveda (O'Higgins, Audax Italiano y U. de Chile)
    ("198740", "Palestino"): Homonimo("198740-palestino", 2017, 2017),   # Diego Díaz (Deportes Temuco y Curicó Unido)
    ("200569", "Palestino"): Homonimo("200569-palestino", 2019, 2019),   # Diego Oyarzún (Coquimbo Unido, Huachipato y Everton)
    ("82355", "Unión Española"): Homonimo("82355-espanola", 2018, 2018),  # Fernando Cornejo (Audax Italiano y otros)
    ("320535", "Cobresal"): Homonimo("320535-cobresal", 2022, 2022, por_confirmar=True),        # Matías Fredes (Antofagasta)
    ("312416", "Coquimbo Unido"): Homonimo("312416-coquimbo", 2024, 2024, por_confirmar=True),  # Diego Plaza (Colo-Colo)
}

# Dos números de ESPN que son la misma persona: {número que se deja: número que queda}. Solo entra aquí un caso revisado a
# mano, con su fuente. En 2017–2026 no hay ninguno: los cuatro pares con igual nombre y equipo son personas distintas.
MISMA_PERSONA: dict[str, str] = {}


def persona(ident: str, equipo: str, temporada: int | None = None) -> str:
    """El número propio de quien usa el número `ident` en `equipo` ese año. Sin año, el del homónimo que sigue ahí."""
    h = DOS_PERSONAS.get((ident, equipo))
    if h and (h.hasta is None if temporada is None else h.desde <= temporada <= (h.hasta or temporada)):
        return h.propio
    return MISMA_PERSONA.get(ident, ident)


def unificar_jugadores(df, sin_separar=frozenset()):
    """Recibe un DataFrame con jugador_id, jugador, equipo (ya unificado) y temporada, y devuelve una copia donde:
      - manda el número de ESPN: dos números distintos solo se juntan si están en MISMA_PERSONA;
      - las dos personas que ESPN junta en un número quedan con números distintos (DOS_PERSONAS), salvo `sin_separar`;
      - una fila sin número, con el nombre completo o abreviado ('J. Giani'), toma el del jugador que calza ('Justo Giani')
        en ese equipo y ese año, si hay uno solo. Si no, queda como 'nombre:<clave>:<equipo>';
      - cada jugador tiene un solo nombre (mejor_nombre de sus variantes, o el de NOMBRES_JUGADORES)."""
    import pandas as pd

    df = df.copy()
    df["jugador_id"] = df["jugador_id"].astype("string")
    con_numero = df["jugador_id"].notna()
    df.loc[con_numero, "jugador_id"] = [i if (i, e) in sin_separar else persona(i, e, int(t)) for i, e, t in
                                        zip(df.loc[con_numero, "jugador_id"], df.loc[con_numero, "equipo"], df.loc[con_numero, "temporada"])]
    if not con_numero.all():
        plantel: dict[tuple, dict[str, set]] = {}
        for i, n, e, t in df.loc[con_numero, ["jugador_id", "jugador", "equipo", "temporada"]].drop_duplicates().itertuples(index=False):
            if not ABREVIADO.match(n or ""):
                plantel.setdefault((e, t), {}).setdefault(clave_jugador(n), set()).add(i)

        def buscar(nombre: str, equipo: str, temporada: int) -> str:
            suyos, k = plantel.get((equipo, temporada), {}), clave_jugador(nombre)
            ids, m = suyos.get(k, set()), ABREVIADO.match(nombre or "")
            if m:
                inicial, apellido = clave_jugador(m.group(1)), clave_jugador(m.group(2))
                ids = set().union(*(v for c, v in suyos.items() if c.startswith(inicial) and c.endswith(" " + apellido)))
            return next(iter(ids)) if len(ids) == 1 else f"nombre:{k}:{clave(equipo)}"
        sin = ~con_numero
        df.loc[sin, "jugador_id"] = [buscar(n, e, t) for n, e, t in zip(df.loc[sin, "jugador"], df.loc[sin, "equipo"], df.loc[sin, "temporada"])]

    nombres = df.groupby("jugador_id")["jugador"].agg(lambda x: mejor_nombre(list(x)))
    nombres.update(pd.Series({i: n for i, n in NOMBRES_JUGADORES.items() if i in nombres.index}, dtype="object"))
    df["jugador"] = df["jugador_id"].map(nombres)
    return df


if __name__ == "__main__":
    from db import leer
    nombres = sorted(leer("SELECT local AS n FROM partidos UNION SELECT visita FROM partidos")["n"])
    grupos: dict[str, list[str]] = {}
    for n in nombres:
        grupos.setdefault(canonico(n), []).append(n)
    for canon, originales in sorted(grupos.items()):
        print(f"{canon:<22} <- {originales}")
