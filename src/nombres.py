"""Unifica nombres de equipos entre fuentes (API-Football, ESPN, ...).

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


if __name__ == "__main__":
    from db import leer
    nombres = sorted(leer("SELECT local AS n FROM partidos UNION SELECT visita FROM partidos")["n"])
    grupos: dict[str, list[str]] = {}
    for n in nombres:
        grupos.setdefault(canonico(n), []).append(n)
    for canon, originales in sorted(grupos.items()):
        print(f"{canon:<22} <- {originales}")
