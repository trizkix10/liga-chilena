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


@lru_cache
def asegurar_tabla() -> None:
    """Crea la tabla si no existe. Se ejecuta una sola vez por proceso."""
    try:
        with motor().begin() as con:
            con.execute(text("""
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
            """))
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
