"""Unifica nombres de equipos entre fuentes (API-Football, ESPN, ...) y nombres de jugadores.

Uso:
    python src/nombres.py      # lista los nombres en la base y cómo quedan unificados
"""
import re
import sys
import unicodedata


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
}

# Nombres que ESPN trae a medias, por su identificador. Confirmados el 22 de diciembre de 2026 en las fuentes de cada línea.
COMPLETOS = {
    "199042": "César Dutra",             # Limache. Ficha de campeonatochileno.cl (ANFP) y Emol, 9 de septiembre de 2026
    "3142611": "Gedeón Díaz",            # Colo-Colo. N.º 54 en canchallena.lanacion.com.ar y africatopsports.com, igual que en ESPN
    "422218": "Franco Garrido",          # Colo-Colo. Emol, 15 de mayo de 2026, y Al Aire Libre
    "399490": "Cristóbal Zambrano",      # D. Concepción. Ficha de campeonatochileno.cl (ANFP) y Soccerway
}
NOMBRES_JUGADORES = CON_TILDE | COMPLETOS


# ESPN junta en un id a dos personas. (id, equipo del que no es dueño del id): id propio.
DOS_PERSONAS = {
    ("222007", "Audax Italiano"): "222007-audax",   # Mario Sandoval Molina; el otro es Mario Sandoval Toro (Limache y D. Concepción)
}


def unificar_jugadores(df):
    """Recibe un DataFrame con jugador_id, jugador y equipo (ya unificado) y devuelve una copia donde:
      - las dos personas que ESPN junta en un id quedan con ids distintos (DOS_PERSONAS);
      - cada jugador_id tiene un solo nombre (mejor_nombre de sus variantes, o el de NOMBRES_JUGADORES);
      - dos ids con el mismo nombre (sin tildes ni mayúsculas) en el mismo equipo pasan a ser uno;
      - una fila sin id o con nombre abreviado ('J. Giani') toma el id del jugador del mismo equipo
        cuyo nombre coincide ('Justo Giani'), si hay uno solo. Si no, queda con id 'nombre:<clave>'.
    Los homónimos de equipos distintos (dos 'Diego García') siguen separados por su id."""
    import pandas as pd

    df = df.copy()
    df["jugador_id"] = df["jugador_id"].astype("string")
    for (ident, equipo), propio in DOS_PERSONAS.items():
        df.loc[(df["jugador_id"] == ident) & (df["equipo"] == equipo), "jugador_id"] = propio
    df["clave_j"] = df["jugador"].map(clave_jugador)

    # 1) Ids distintos con la misma clave en el mismo equipo: se queda el id con más filas.
    con_id = df[df["jugador_id"].notna()]
    filas = con_id.groupby("jugador_id").size()
    reemplazo: dict[str, str] = {}
    for _, g in con_id.groupby(["equipo", "clave_j"]):
        ids = g["jugador_id"].unique()
        if len(ids) > 1:
            principal = max(ids, key=lambda i: filas[i])
            reemplazo.update({i: principal for i in ids if i != principal})
    df["jugador_id"] = df["jugador_id"].replace(reemplazo)

    # 2) Filas sin id o abreviadas: se buscan en el mismo equipo por clave completa o por inicial + apellido.
    conocidos = df[df["jugador_id"].notna() & ~df["jugador"].fillna("").str.match(ABREVIADO)]
    por_clave = conocidos.groupby(["equipo", "clave_j"])["jugador_id"].agg(lambda x: set(x))
    def buscar(fila):
        if pd.notna(fila.jugador_id) and not ABREVIADO.match(fila.jugador or ""):
            return fila.jugador_id
        ids = por_clave.get((fila.equipo, fila.clave_j), set())
        m = ABREVIADO.match(fila.jugador or "")
        if not ids and m:
            inicial, apellido = clave_jugador(m.group(1)), clave_jugador(m.group(2))
            ids = set().union(*[v for (eq, k), v in por_clave.items()
                                if eq == fila.equipo and k.startswith(inicial) and k.endswith(" " + apellido)] or [set()])
        if len(ids) == 1:
            return next(iter(ids))
        return fila.jugador_id if pd.notna(fila.jugador_id) else f"nombre:{fila.clave_j}"
    df["jugador_id"] = [buscar(f) for f in df.itertuples()]

    # 3) Un nombre por id.
    nombres = df.groupby("jugador_id")["jugador"].agg(lambda x: mejor_nombre(list(x)))
    nombres.update(pd.Series({i: n for i, n in NOMBRES_JUGADORES.items() if i in nombres.index}, dtype="object"))
    df["jugador"] = df["jugador_id"].map(nombres)
    return df.drop(columns="clave_j")


if __name__ == "__main__":
    from db import leer
    nombres = sorted(leer("SELECT local AS n FROM partidos UNION SELECT visita FROM partidos")["n"])
    grupos: dict[str, list[str]] = {}
    for n in nombres:
        grupos.setdefault(canonico(n), []).append(n)
    for canon, originales in sorted(grupos.items()):
        print(f"{canon:<22} <- {originales}")
