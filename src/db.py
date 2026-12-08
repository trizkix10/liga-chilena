"""Conexión a la base de datos.

Si en .env existe DATABASE_URL se usa PostgreSQL (el de Docker).
Si no, se usa el archivo SQLite data/liga.db. El resto del código no cambia.
"""
import os
import sys
from functools import lru_cache
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

RAIZ = Path(__file__).resolve().parent.parent
RUTA_SQLITE = RAIZ / "data" / "liga.db"
COLUMNAS = ["id", "liga", "temporada", "fecha", "ronda", "estado", "local", "visita", "gl", "gv"]


def cargar_env() -> None:
    """Lee .env (CLAVE=valor) y lo pasa a variables de entorno. Acepta valores entre comillas."""
    ruta = RAIZ / ".env"
    if not ruta.exists():
        return
    for linea in ruta.read_text().splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, valor = linea.split("=", 1)
            valor = valor.strip()
            if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
                valor = valor[1:-1]
            os.environ.setdefault(clave.strip(), valor)


@lru_cache
def motor() -> Engine:
    cargar_env()
    url = os.environ.get("DATABASE_URL")
    if not url:
        RUTA_SQLITE.parent.mkdir(exist_ok=True)
        url = f"sqlite:///{RUTA_SQLITE}"
    return create_engine(url)


def sin_conexion(error: OperationalError) -> None:
    """Termina con un mensaje claro (sin mostrar la contraseña) cuando la base no responde."""
    url = motor().url
    destino = url.render_as_string(hide_password=True)
    if url.get_backend_name() == "postgresql":
        sys.exit(
            f"No pude conectarme a PostgreSQL en {destino}.\n"
            f"  Motivo: {str(error.orig).strip().splitlines()[0]}\n"
            "  Revisa que Docker esté corriendo (docker compose up -d) y que DATABASE_URL en .env\n"
            "  use el puerto 5433. Para usar SQLite (data/liga.db), borra la línea DATABASE_URL."
        )
    sys.exit(f"No pude abrir la base {destino}: {error.orig}")


TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS partidos (
        id         BIGINT PRIMARY KEY,    -- id del partido (negativo = viene de ESPN)
        liga       INTEGER,
        temporada  INTEGER,
        fecha      TEXT,
        ronda      TEXT,
        estado     TEXT,                  -- FT = terminado, NS = no empezado
        local      TEXT,
        visita     TEXT,
        gl         INTEGER,
        gv         INTEGER
    )
    """,
    # Goles de cada partido (ESPN). equipo = equipo al que se le suma el gol:
    # en un autogol es el rival del jugador que lo hizo.
    """
    CREATE TABLE IF NOT EXISTS goles (
        partido_id    BIGINT,
        orden         INTEGER,            -- 1, 2, ... en el orden del partido
        jugador_id    TEXT,               -- id de ESPN del jugador
        jugador       TEXT,
        equipo        TEXT,
        minuto        INTEGER,            -- minuto base (45'+2' -> 45)
        minuto_texto  TEXT,
        penal         INTEGER,            -- 1 = de penal
        autogol       INTEGER,            -- 1 = autogol
        PRIMARY KEY (partido_id, orden)
    )
    """,
    # Jugadores que entraron a la cancha (titulares y los que entraron desde la banca).
    """
    CREATE TABLE IF NOT EXISTS apariciones (
        partido_id  BIGINT,
        jugador_id  TEXT,
        jugador     TEXT,
        equipo      TEXT,
        posicion    TEXT,                 -- abreviatura de ESPN (G, CD-L, AM, F, SUB...)
        titular     INTEGER,              -- 1 = titular, 0 = entró desde la banca
        PRIMARY KEY (partido_id, jugador_id)
    )
    """,
    # Partidos cuyo detalle ya se descargó, para no pedirlos otra vez.
    """
    CREATE TABLE IF NOT EXISTS detalle_partidos (
        partido_id  BIGINT PRIMARY KEY,
        descargado  TEXT,                 -- fecha y hora de la descarga (UTC)
        cuadra      INTEGER               -- 1 = los goles suman el marcador del partido
    )
    """,
]


@lru_cache
def asegurar_tabla() -> None:
    """Crea las tablas que falten. Se ejecuta una sola vez por proceso."""
    try:
        with motor().begin() as con:
            for sql in TABLAS:
                con.execute(text(sql))
    except OperationalError as e:
        sin_conexion(e)


def guardar(filas: list[tuple]) -> int:
    """Inserta partidos; si el id ya existe, lo actualiza (upsert)."""
    if not filas:
        return 0
    asegurar_tabla()
    actualizar = ", ".join(f"{c} = excluded.{c}" for c in COLUMNAS[1:])
    sql = text(
        f"INSERT INTO partidos ({', '.join(COLUMNAS)}) "
        f"VALUES ({', '.join(':' + c for c in COLUMNAS)}) "
        f"ON CONFLICT (id) DO UPDATE SET {actualizar}"
    )
    try:
        with motor().begin() as con:
            con.execute(sql, [dict(zip(COLUMNAS, f)) for f in filas])
    except OperationalError as e:
        sin_conexion(e)
    return len(filas)


def guardar_detalle(partido_id: int, goles: list[dict], apariciones: list[dict], cuadra: bool,
                    descargado: str) -> None:
    """Guarda los goles y apariciones de un partido (reemplaza lo anterior) y lo marca como descargado."""
    asegurar_tabla()
    try:
        with motor().begin() as con:
            for tabla in ("goles", "apariciones"):
                con.execute(text(f"DELETE FROM {tabla} WHERE partido_id = :p"), {"p": partido_id})
            if goles:
                con.execute(text(
                    "INSERT INTO goles (partido_id, orden, jugador_id, jugador, equipo, minuto, minuto_texto, penal, autogol) "
                    "VALUES (:partido_id, :orden, :jugador_id, :jugador, :equipo, :minuto, :minuto_texto, :penal, :autogol)"
                ), goles)
            if apariciones:
                con.execute(text(
                    "INSERT INTO apariciones (partido_id, jugador_id, jugador, equipo, posicion, titular) "
                    "VALUES (:partido_id, :jugador_id, :jugador, :equipo, :posicion, :titular)"
                ), apariciones)
            con.execute(text(
                "INSERT INTO detalle_partidos (partido_id, descargado, cuadra) VALUES (:p, :d, :c) "
                "ON CONFLICT (partido_id) DO UPDATE SET descargado = excluded.descargado, cuadra = excluded.cuadra"
            ), {"p": partido_id, "d": descargado, "c": int(cuadra)})
    except OperationalError as e:
        sin_conexion(e)


def leer(sql: str, **params) -> pd.DataFrame:
    """Ejecuta un SELECT y devuelve un DataFrame. Parámetros con :nombre."""
    asegurar_tabla()
    try:
        with motor().connect() as con:
            return pd.read_sql(text(sql), con, params=params)
    except OperationalError as e:
        sin_conexion(e)


def descripcion() -> str:
    url = motor().url
    return "PostgreSQL" if url.get_backend_name() == "postgresql" else f"SQLite ({RUTA_SQLITE.name})"
