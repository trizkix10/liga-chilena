"""Fechas de partidos que la fuente trae mal, corregidas a mano en data/correcciones.csv.

Uso:
    python src/correcciones.py aplicar     # corrige los partidos que ya están en la base

db.guardar() pasa por aquí, así que volver a descargar no devuelve la fecha mala. Las fechas van en UTC, como en la base.
Cada fila lleva dos fuentes que coinciden entre sí en día y hora de Chile. Solo se cambia la fecha, y solo si la fuente
sigue trayendo la fecha mala: si un día la arregla, se respeta la suya.
"""
import csv
import sys
from datetime import datetime
from pathlib import Path

from nombres import canonico

RUTA = Path(__file__).resolve().parent.parent / "data" / "correcciones.csv"


def leer_csv(ruta: Path = RUTA) -> dict[int, dict]:
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        return {int(c["partido_id"]): c for c in csv.DictReader(f)}


def fecha_corregida(correcciones: dict[int, dict], id: int, fecha: str, local: str, visita: str) -> str:
    """La fecha buena si el partido está en el archivo, con los mismos equipos y todavía con la fecha mala."""
    c = correcciones.get(id)
    if c is None or (canonico(local), canonico(visita)) != (c["local"], c["visita"]):
        return fecha
    return c["fecha"] if datetime.fromisoformat(fecha) == datetime.fromisoformat(c["fecha_mala"]) else fecha


def aplicar() -> None:
    from db import guardar, leer
    p = leer("SELECT * FROM partidos")
    p = p[p["id"].isin(list(leer_csv()))].astype(object)
    antes = dict(zip(p["id"], p["fecha"]))
    guardar(list(p.where(p.notna(), None).itertuples(index=False, name=None)))
    ahora = leer("SELECT id, temporada, fecha, local, visita FROM partidos ORDER BY fecha")
    n = 0
    for f in ahora[ahora["id"].isin(list(antes))].itertuples():
        if f.fecha != antes[f.id]:
            n += 1
            print(f"  {f.temporada} {canonico(f.local)}–{canonico(f.visita)}: {antes[f.id]} pasa a {f.fecha}")
    print(f"{n} fechas corregidas; {len(antes) - n} ya estaban bien")


if __name__ == "__main__":
    if sys.argv[1:] == ["aplicar"]:
        aplicar()
    else:
        print(__doc__)
