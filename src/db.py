"""Conexión a la base de datos.

Si en .env existe DATABASE_URL se usa PostgreSQL (el de Docker).
Si no, se usa el archivo SQLite data/liga.db. El resto del código no cambia.
"""
import os
import sys
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

import correcciones

RAIZ = Path(__file__).resolve().parent.parent
RUTA_SQLITE = RAIZ / "data" / "liga.db"
COLUMNAS_OTROS = ["id", "competencia", "temporada", "fecha", "ronda", "division_local", "division_visita", "neutral",
                  "local", "visita", "gl", "gv"]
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
    # Primera B y Copa Chile (src/primera_b.py). Van aparte de `partidos` a propósito: la tabla de posiciones, la
    # simulación, los goleadores, el registro y las frecuencias históricas leen `partidos`, que es solo Primera.
    """
    CREATE TABLE IF NOT EXISTS otros_partidos (
        id               BIGINT PRIMARY KEY,
        competencia      TEXT NOT NULL,      -- 'Primera B' o 'Copa Chile'
        temporada        INTEGER NOT NULL,
        fecha            TEXT NOT NULL,
        ronda            TEXT,
        division_local   INTEGER NOT NULL,   -- división del equipo esa temporada: 1 = Primera, 2 = Primera B
        division_visita  INTEGER NOT NULL,
        neutral          INTEGER NOT NULL,   -- 1 = cancha neutral
        local            TEXT NOT NULL,
        visita           TEXT NOT NULL,
        gl               INTEGER NOT NULL,   -- a los 90 minutos y en cancha
        gv               INTEGER NOT NULL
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
    # Qué evento de ESPN corresponde a cada partido (los de 2017–2024 vienen de otras fuentes). src/estadisticas.py
    """
    CREATE TABLE IF NOT EXISTS enlaces_espn (
        partido_id  BIGINT PRIMARY KEY,
        evento_id   BIGINT NOT NULL UNIQUE,
        fecha_espn  TEXT NOT NULL,        -- inicio del partido según ESPN (UTC)
        descargado  TEXT                  -- fecha y hora en que se bajaron sus estadísticas (UTC); NULL = faltan
    )
    """,
    # Estadísticas de cada equipo en cada partido (ESPN). NULL = sin dato; nunca se guarda un 0 inventado.
    """
    CREATE TABLE IF NOT EXISTS estadisticas_equipo (
        partido_id  BIGINT NOT NULL,
        lado        TEXT NOT NULL,        -- 'local' o 'visita'
        amarillas   INTEGER,
        rojas       INTEGER,
        corners     INTEGER,
        tapadas     INTEGER,
        tiros       INTEGER,
        tiros_arco  INTEGER,
        faltas      INTEGER,
        posesion    DOUBLE PRECISION,     -- porcentaje
        PRIMARY KEY (partido_id, lado)
    )
    """,
    # Los arqueros que jugaron y los jugadores con tarjetas (ESPN).
    """
    CREATE TABLE IF NOT EXISTS estadisticas_jugador (
        partido_id  BIGINT NOT NULL,
        jugador_id  TEXT NOT NULL,        -- id de ESPN del jugador
        jugador     TEXT NOT NULL,
        lado        TEXT NOT NULL,        -- 'local' o 'visita'
        arquero     INTEGER NOT NULL,     -- 1 = jugó de arquero
        titular     INTEGER NOT NULL,
        tapadas     INTEGER,              -- solo arqueros
        deducida    INTEGER NOT NULL,     -- 1 = ESPN no se la dio al arquero: es la del equipo, porque atajó uno solo
        recibidos   INTEGER,              -- goles recibidos, solo arqueros
        amarillas   INTEGER,
        rojas       INTEGER,
        PRIMARY KEY (partido_id, jugador_id)
    )
    """,
    # Amarillas que ESPN no suma al equipo: la que ya tenía un expulsado. NULL = no se sabe.
    """
    CREATE TABLE IF NOT EXISTS amarillas_previas (
        partido_id  BIGINT NOT NULL,
        lado        TEXT NOT NULL,        -- 'local' o 'visita'
        previas     INTEGER,              -- amarillas totales = estadisticas_equipo.amarillas + previas
        PRIMARY KEY (partido_id, lado)
    )
    """,
    # Árbitro (nombre unificado) y público de cada partido, con la fuente de cada dato. NULL = sin dato.
    """
    CREATE TABLE IF NOT EXISTS arbitro_publico (
        partido_id      BIGINT PRIMARY KEY,
        arbitro         TEXT,
        arbitro_fuente  TEXT,
        publico         INTEGER,          -- 0 = la fuente dice que se jugó sin público
        publico_fuente  TEXT
    )
    """,
    # Plantel actual de cada equipo de la temporada que viene (ESPN). src/planteles.py
    """
    CREATE TABLE IF NOT EXISTS planteles (
        equipo        TEXT NOT NULL,
        jugador_id    TEXT NOT NULL,      -- id de ESPN del jugador
        jugador       TEXT NOT NULL,
        numero        INTEGER,
        puesto        TEXT,               -- Arquero, Defensa, Medio o Delantero
        nacimiento    TEXT,               -- AAAA-MM-DD
        estatura      DOUBLE PRECISION,   -- metros
        nacionalidad  TEXT,               -- en español
        competencia   TEXT NOT NULL,      -- liga de ESPN de donde sale el plantel
        descargado    TEXT NOT NULL,      -- fecha y hora de la descarga (UTC)
        PRIMARY KEY (equipo, jugador_id)
    )
    """,
    # Plantilla que muestra Wikipedia de los equipos que suben: apoyo para lo que ESPN no trae. src/planteles.py
    """
    CREATE TABLE IF NOT EXISTS plantillas_wiki (
        equipo        TEXT NOT NULL,
        jugador       TEXT NOT NULL,
        numero        INTEGER,
        puesto        TEXT,
        nacimiento    TEXT,               -- AAAA-MM-DD
        nacionalidad  TEXT,
        revision      BIGINT NOT NULL,    -- revisión de la página de donde sale
        descargado    TEXT NOT NULL,
        PRIMARY KEY (equipo, jugador)
    )
    """,
    # Lo que hizo cada jugador en cada partido, desde 2017 (ESPN). src/jugadores.py. NULL = sin dato: por ejemplo, de Santiago
    # Wanderers 2020 se sabe quiénes marcaron o recibieron tarjetas, pero no cuánto jugaron.
    """
    CREATE TABLE IF NOT EXISTS jugadores_partido (
        partido_id   BIGINT NOT NULL,
        jugador_id   TEXT NOT NULL,       -- número de ESPN, como viene (ver nombres.persona)
        lado         TEXT NOT NULL,       -- 'local' o 'visita'
        jugador      TEXT NOT NULL,
        titular      INTEGER,
        posicion     TEXT,                -- abreviatura de ESPN; 'SUB' si entró desde la banca
        minutos      INTEGER,             -- de 0 a 90, sin los descuentos
        goles        INTEGER NOT NULL,    -- sin autogoles; los de penal sí cuentan
        penales      INTEGER NOT NULL,
        asistencias  INTEGER,
        tiros        INTEGER,
        tiros_arco   INTEGER,
        PRIMARY KEY (partido_id, jugador_id, lado)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS fichas_jugador (
        jugador_id  TEXT PRIMARY KEY,     -- número de ESPN
        nacimiento  TEXT,                 -- AAAA-MM-DD, como lo trae ESPN: puede estar malo (ver jugadores.cargar)
        puesto      TEXT                  -- G, D, M o F
    )
    """,
    # Registro de predicciones: solo se agregan filas (ver solo_agregar) y siempre antes de que empiece
    # el partido. Las dos fechas van en UTC con el mismo formato, por eso se pueden comparar como texto.
    """
    CREATE TABLE IF NOT EXISTS predicciones (
        partido_id      BIGINT NOT NULL,
        hecha_en        TEXT NOT NULL,    -- fecha y hora en que se hizo (UTC)
        temporada       INTEGER NOT NULL, -- año del torneo
        fecha_partido   TEXT NOT NULL,    -- inicio del partido conocido al hacerla (UTC)
        local           TEXT NOT NULL,
        visita          TEXT NOT NULL,
        p_local         DOUBLE PRECISION NOT NULL,
        p_empate        DOUBLE PRECISION NOT NULL,
        p_visita        DOUBLE PRECISION NOT NULL,
        goles_local     DOUBLE PRECISION NOT NULL,   -- goles esperados
        goles_visita    DOUBLE PRECISION NOT NULL,
        version_modelo  TEXT NOT NULL,    -- versión del modelo y hash del commit
        PRIMARY KEY (partido_id, hecha_en),
        CHECK (hecha_en < fecha_partido)
    )
    """,
    # Lo mismo para córners y amarillas (src/registro_conteos.py). Las dos bases quedan escritas junto con el modelo: la
    # comparación también se fija antes del partido.
    """
    CREATE TABLE IF NOT EXISTS predicciones_conteos (
        partido_id         BIGINT NOT NULL,
        estadistica        TEXT NOT NULL,    -- 'corners' o 'amarillas'
        hecha_en           TEXT NOT NULL,
        temporada          INTEGER NOT NULL,
        fecha_partido      TEXT NOT NULL,
        local              TEXT NOT NULL,
        visita             TEXT NOT NULL,
        esperado_local     DOUBLE PRECISION NOT NULL,
        esperado_visita    DOUBLE PRECISION NOT NULL,
        dispersion         DOUBLE PRECISION NOT NULL,   -- varianza = media + dispersion * media^2
        minimo_local       INTEGER NOT NULL,            -- rango probable
        maximo_local       INTEGER NOT NULL,
        minimo_visita      INTEGER NOT NULL,
        maximo_visita      INTEGER NOT NULL,
        liga_local         DOUBLE PRECISION NOT NULL,   -- base: promedio de la liga
        liga_visita        DOUBLE PRECISION NOT NULL,
        liga_dispersion    DOUBLE PRECISION NOT NULL,
        equipo_local       DOUBLE PRECISION NOT NULL,   -- base: promedio del equipo
        equipo_visita      DOUBLE PRECISION NOT NULL,
        equipo_dispersion  DOUBLE PRECISION NOT NULL,
        version_modelo     TEXT NOT NULL,
        PRIMARY KEY (partido_id, estadistica, hecha_en),
        CHECK (hecha_en < fecha_partido)
    )
    """,
]
COLUMNAS_PREDICCION = ["partido_id", "hecha_en", "temporada", "fecha_partido", "local", "visita", "p_local", "p_empate",
                       "p_visita", "goles_local", "goles_visita", "version_modelo"]

COLUMNAS_CONTEO = ["partido_id", "estadistica", "hecha_en", "temporada", "fecha_partido", "local", "visita", "esperado_local",
                   "esperado_visita", "dispersion", "minimo_local", "maximo_local", "minimo_visita", "maximo_visita", "liga_local",
                   "liga_visita", "liga_dispersion", "equipo_local", "equipo_visita", "equipo_dispersion", "version_modelo"]


def solo_agregar(tabla: str, motor_sql: str) -> list[str]:
    """Lo que hace que la propia base rechace modificar o borrar una predicción guardada en `tabla`."""
    if motor_sql == "sqlite":
        return [f"""CREATE TRIGGER IF NOT EXISTS {tabla}_sin_{accion.lower()} BEFORE {accion} ON {tabla}
                BEGIN SELECT RAISE(ABORT, 'las predicciones guardadas no se modifican ni se borran'); END"""
                for accion in ("UPDATE", "DELETE")]
    return ["""CREATE OR REPLACE FUNCTION predicciones_solo_agregar() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'las predicciones guardadas no se modifican ni se borran'; END $$""",
            f"""CREATE TRIGGER {tabla}_solo_agregar BEFORE UPDATE OR DELETE OR TRUNCATE ON {tabla}
            FOR EACH STATEMENT EXECUTE FUNCTION predicciones_solo_agregar()"""]


@lru_cache
def asegurar_tabla() -> None:
    """Crea las tablas que falten. Se ejecuta una sola vez por proceso."""
    try:
        with motor().begin() as con:
            for sql in TABLAS:
                con.execute(text(sql))
            motor_sql = con.dialect.name
            for tabla in ("predicciones", "predicciones_conteos"):
                falta = motor_sql == "sqlite" or not con.execute(
                    text("SELECT 1 FROM pg_trigger WHERE tgname = :n"), {"n": f"{tabla}_solo_agregar"}).first()
                for sql in solo_agregar(tabla, motor_sql) if falta else []:
                    con.execute(text(sql))
    except OperationalError as e:
        sin_conexion(e)


def guardar(filas: list[tuple]) -> int:
    """Inserta partidos; si el id ya existe, lo actualiza (upsert). Aplica las fechas de data/correcciones.csv."""
    if not filas:
        return 0
    asegurar_tabla()
    malas = correcciones.leer_csv()
    id, fecha, local, visita = (COLUMNAS.index(c) for c in ("id", "fecha", "local", "visita"))
    filas = [(*f[:fecha], correcciones.fecha_corregida(malas, f[id], f[fecha], f[local], f[visita]), *f[fecha + 1:]) for f in filas]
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


def guardar_otros(filas: list[tuple]) -> int:
    """Reemplaza todos los partidos de Primera B y Copa Chile (se importan completos cada vez)."""
    asegurar_tabla()
    try:
        with motor().begin() as con:
            con.execute(text("DELETE FROM otros_partidos"))
            con.execute(text(f"INSERT INTO otros_partidos ({', '.join(COLUMNAS_OTROS)}) "
                             f"VALUES ({', '.join(':' + c for c in COLUMNAS_OTROS)})"),
                        [dict(zip(COLUMNAS_OTROS, f)) for f in filas])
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


def guardar_filas(tabla: str, filas: list[dict]) -> int:
    """Agrega filas a `tabla`; si la clave (la primera columna) ya existe, actualiza las demás."""
    if not filas:
        return 0
    asegurar_tabla()
    clave, *otras = filas[0]
    try:
        with motor().begin() as con:
            con.execute(text(f"INSERT INTO {tabla} ({', '.join(filas[0])}) VALUES ({', '.join(':' + c for c in filas[0])}) "
                             f"ON CONFLICT ({clave}) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in otras)}"), filas)
    except OperationalError as e:
        sin_conexion(e)
    return len(filas)


def reemplazar(tabla: str, filas: list[dict], **donde) -> int:
    """Borra las filas de `tabla` que cumplen `donde` y guarda las nuevas, todo o nada."""
    asegurar_tabla()
    try:
        with motor().begin() as con:
            con.execute(text(f"DELETE FROM {tabla} WHERE " + " AND ".join(f"{c} = :{c}" for c in donde)), donde)
            if filas:
                con.execute(text(f"INSERT INTO {tabla} ({', '.join(filas[0])}) "
                                 f"VALUES ({', '.join(':' + c for c in filas[0])})"), filas)
    except OperationalError as e:
        sin_conexion(e)
    return len(filas)


DEMORA_NORMAL = timedelta(minutes=1)   # entre que se calcula una predicción y se guarda. Con más, el Mac se durmió entremedio


class Atrasada(Exception):
    """Entre calcular y guardar pasó demasiado, o ya empezó un partido: no se guardó nada y hay que calcular de nuevo."""


def guardar_predicciones(filas: list[dict], tabla: str = "predicciones", columnas: list[str] = COLUMNAS_PREDICCION, nuevas: bool = False) -> int:
    """Agrega predicciones. Nunca reemplaza: si la fila ya existe, la deja como está. Con `nuevas`, mira el reloj otra vez justo
    antes de confirmar: `hecha_en` se anotó al calcular, y si el Mac se durmió después, el partido puede haber empezado."""
    if not filas:
        return 0
    asegurar_tabla()
    sql = text(f"INSERT INTO {tabla} ({', '.join(columnas)}) "
               f"VALUES ({', '.join(':' + c for c in columnas)}) ON CONFLICT DO NOTHING")
    try:
        with motor().begin() as con:
            con.execute(sql, filas)
            ahora = datetime.now(timezone.utc)
            if nuevas and any(ahora >= datetime.fromisoformat(f["fecha_partido"]) or ahora - datetime.fromisoformat(f["hecha_en"]) > DEMORA_NORMAL
                              for f in filas):
                raise Atrasada("Pasó demasiado entre calcular las predicciones y guardarlas: no guardé ninguna.")   # deshace lo insertado
    except OperationalError as e:
        sin_conexion(e)
    return len(filas)


def registrar_a_tiempo(registrar) -> int:
    """Corre `registrar` y, si quedó atrasada, la repite con la hora nueva: los partidos que ya empezaron quedan fuera."""
    for _ in range(2):
        try:
            return registrar()
        except Atrasada as e:
            print(f"⚠️  {e} Las calculo de nuevo.")
    return registrar()


def leer(sql: str, **params) -> pd.DataFrame:
    """Ejecuta un SELECT y devuelve un DataFrame. Parámetros con :nombre."""
    asegurar_tabla()
    try:
        with motor().connect() as con:
            return pd.read_sql(text(sql), con, params=params)
    except OperationalError as e:
        sin_conexion(e)


def partidos_futuros() -> pd.DataFrame:
    """temporada y fecha de los partidos por jugar que empiezan de ahora en adelante."""
    p = leer("SELECT temporada, fecha FROM partidos WHERE estado IN ('NS', 'TBD', 'PST')")
    return p[pd.to_datetime(p["fecha"], utc=True, format="mixed") > datetime.now(timezone.utc)]


def torneo_en_curso() -> int:
    """Año del torneo en curso, que puede no ser el año de hoy: el de 2020 terminó en febrero de 2021 y en enero
    el siguiente puede no estar publicado. Es el más antiguo con partidos por jugar de hoy en adelante; si no
    queda ninguno, el último que hay en la base."""
    futuros = partidos_futuros()
    if len(futuros):
        return int(futuros["temporada"].min())
    ultimo = leer("SELECT MAX(temporada) AS t FROM partidos")["t"].iloc[0]
    return datetime.now().year if pd.isna(ultimo) else int(ultimo)


def descripcion() -> str:
    url = motor().url
    return "PostgreSQL" if url.get_backend_name() == "postgresql" else f"SQLite ({RUTA_SQLITE.name})"
