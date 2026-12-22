"""Importa la Primera División 2017–2021 desde la base abierta chile-primera-historica.

Fuente: https://github.com/miguelcarcamov/chile-primera-historica (carpeta data/), derivada de Wikipedia
("Contribuyentes de Wikipedia"), licencia CC BY-SA 4.0. Los datos se descargan, no se guardan en este repositorio.

Solo la fase regular ("league") del campeonato: sin copas, liguillas ni partidos adjudicados. No toca 2022 en
adelante. La temporada es la de la fuente: la de 2020 terminó en febrero de 2021.

Uso:
    python src/historica.py importar
"""
import io
import sys

import pandas as pd
import requests

from db import descripcion, guardar, leer
from nombres import canonico

VERSION = "1ecf0cd961c324fc01f21def2ef4199fa163b593"   # commit de la fuente, para que los datos no cambien solos
URL = f"https://raw.githubusercontent.com/miguelcarcamov/chile-primera-historica/{VERSION}/data/"
TEMPORADAS = range(2017, 2022)
ESPERADOS = {2017: 120, 2018: 240, 2019: 194, 2020: 306, 2021: 272}   # 2019 se suspendió por el estallido social
LIGA = 265
ID_BASE = 10**15   # los ids se arman con el match_id de la fuente; así no chocan con API-Football ni ESPN
# La fuente no trae la fecha de este partido; es la de ESPN, que tiene el mismo marcador (1-2).
FECHAS = {(2020, "U. de Concepción", "U. Católica"): "2021-02-14"}


def pedir(tabla: str) -> pd.DataFrame:
    r = requests.get(f"{URL}{tabla}.csv", timeout=60)
    r.raise_for_status()
    return pd.read_csv(io.StringIO(r.content.decode("utf-8")), low_memory=False)


def a_filas(partidos: pd.DataFrame, fases: pd.DataFrame, clubes: pd.DataFrame) -> list[tuple]:
    """Filas de la tabla partidos. La fuente trae el día, no la hora: se usa el mediodía UTC (mañana en Chile)."""
    torneos = {f"{t}-campeonato": t for t in TEMPORADAS}
    p = partidos.merge(fases, on="stage_id")
    p = p[p["tournament_id"].isin(torneos) & (p["phase"] == "league") & (p["awarded"] == 0)]
    nombre = clubes.set_index("club_id")["name"]
    filas = []
    for f in p.itertuples():
        t, local, visita = torneos[f.tournament_id], canonico(nombre[f.home_club_id]), canonico(nombre[f.away_club_id])
        dia = f.match_date if isinstance(f.match_date, str) else FECHAS[t, local, visita]
        ronda = None if pd.isna(f.round) else f"Regular Season - {int(f.round)}"
        filas.append((ID_BASE + int(f.match_id, 16), LIGA, t, f"{dia}T12:00:00+00:00", ronda, "FT",
                      local, visita, int(f.home_goals), int(f.away_goals)))
    return filas


def importar() -> None:
    otros = leer("SELECT COUNT(*) AS n FROM partidos WHERE temporada BETWEEN :a AND :b AND id < :base",
                 a=min(TEMPORADAS), b=max(TEMPORADAS), base=ID_BASE)["n"].iloc[0]
    if otros:
        sys.exit(f"La base ya tiene {otros} partidos de {min(TEMPORADAS)}–{max(TEMPORADAS)} de otra fuente: quedarían duplicados.")
    filas = a_filas(pedir("matches"), pedir("stages"), pedir("clubs"))
    por_temporada = pd.Series([f[2] for f in filas]).value_counts().sort_index().to_dict()
    if por_temporada != ESPERADOS:
        sys.exit(f"La fuente cambió: esperaba {ESPERADOS} y trae {por_temporada}. No guardé nada.")
    guardar(filas)
    print(f"{len(filas)} partidos de Primera {min(TEMPORADAS)}–{max(TEMPORADAS)} en {descripcion()}: {por_temporada}")


if __name__ == "__main__":
    if sys.argv[1:] == ["importar"]:
        try:
            importar()
        except requests.RequestException as e:
            sys.exit(f"No pude descargar los datos históricos: {e}")
    else:
        print(__doc__)
