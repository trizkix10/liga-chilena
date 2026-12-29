"""Descarga partidos de la API pública de ESPN (sin key) y los guarda en la base (PostgreSQL o SQLite).

Uso:
    python src/espn.py descargar 2025 2026     # partidos y resultados
    python src/espn.py goles 2025 2026         # goles y jugadores de los partidos terminados
    python src/espn.py goles 2026 --reintentar # vuelve a pedir los partidos cuyos goles no cuadraban
    python src/espn.py torneos                 # años que conviene descargar hoy (lo usa actualizar.sh)

Los años son los del torneo según ESPN, no los de la fecha: el torneo 2020 terminó en febrero de 2021.

`goles` pide el detalle (summary) solo de los partidos que todavía no tiene: los ya
descargados quedan en la tabla detalle_partidos y no se vuelven a pedir, salvo por
unos días los que no cuadran con el marcador.
"""
import calendar
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

from db import guardar, guardar_detalle, leer, partidos_futuros, torneo_en_curso
from nombres import NOMBRES, clave

URL = "https://site.api.espn.com/apis/site/v2/sports/soccer/chi.1/scoreboard"
URL_DETALLE = "https://site.api.espn.com/apis/site/v2/sports/soccer/chi.1/summary"
LIGA = 265
SESION = requests.Session()
ESPERA_GOLES = timedelta(days=14)   # hasta cuándo se vuelve a pedir un partido cuyos goles no suman el marcador
GOLES_NORMAL = timedelta(days=2)   # recién jugado, es normal que falten goles: hasta aquí no se avisa
MINIMO_DE_ANTES = 0.9   # con menos de esta parte de los partidos que ya había, la respuesta de ESPN no se guarda

# Partidos que ESPN muestra como terminados (FT) pero cuyo resultado lo fijó el Tribunal de Disciplina.
# ESPN ya trae el marcador oficial; aquí solo se cambia el estado a AWD, para que cuenten en la tabla
# de puntos pero no entrenen el modelo de partidos ni el de goleadores. Clave: id del evento en ESPN.
SECRETARIA = {
    401850416: "AWD",   # Everton 3-0 U. La Calera, 2026 (en cancha 0-1): alineación indebida de extranjeros
    401850426: "AWD",   # U. La Calera 0-3 Cobresal, 2026 (en cancha 3-1): misma causa
}


RECHAZOS = (401, 403, 429)   # ESPN no quiere atender: se deja de pedir y se avisa. No se insiste ni se prueba otro camino


class Rechazo(Exception):
    """ESPN rechazó la conexión. A propósito no es un RequestException: así ningún `except` que sigue con lo demás la deja pasar."""


def comprobar(r: requests.Response) -> None:
    if r.status_code in RECHAZOS:
        raise Rechazo(f"ESPN rechazó la conexión (código {r.status_code}). No pedí nada más.")
    r.raise_for_status()


def pedir(fechas: str) -> list:
    r = SESION.get(URL, params={"dates": fechas}, timeout=30)
    comprobar(r)
    return r.json().get("events", [])


def pedir_mes(año: int, mes: int) -> list:
    """Intenta pedir el mes completo; si ESPN no lo acepta, pide día por día."""
    ultimo = calendar.monthrange(año, mes)[1]
    try:
        return pedir(f"{año}{mes:02d}")
    except requests.HTTPError:
        eventos = []
        for dia in range(1, ultimo + 1):
            eventos += pedir(f"{año}{mes:02d}{dia:02d}")
            time.sleep(0.15)
        return eventos


def a_fila(evento: dict, temporada: int) -> tuple | None:
    comp = evento["competitions"][0]
    equipos = {c["homeAway"]: c for c in comp["competitors"]}
    if "home" not in equipos or "away" not in equipos:
        return None

    terminado = comp["status"]["type"]["completed"]
    gl = int(equipos["home"]["score"]) if terminado else None
    gv = int(equipos["away"]["score"]) if terminado else None
    estado = SECRETARIA.get(int(evento["id"]), "FT") if terminado else "NS"
    return (
        -int(evento["id"]),
        LIGA,
        temporada,
        evento["date"],
        None,
        estado,
        equipos["home"]["team"]["displayName"],
        equipos["away"]["team"]["displayName"],
        gl,
        gv,
    )


class MuyPocos(Exception):
    """ESPN trajo muchos menos partidos que los que ya están guardados."""


def comprobar_cantidad(temporada: int, filas: list[tuple]) -> None:
    """Compara lo que trajo ESPN con lo guardado de ESPN en ese torneo, en total y en partidos jugados. Una respuesta vacía o a
    medias no se guarda: dejaría resultados como si no se hubieran jugado."""
    antes = leer("SELECT estado FROM partidos WHERE temporada = :t AND id < 0", t=temporada)["estado"]
    for que, habia, hay in (("partidos", len(antes), len(filas)),
                            ("partidos jugados", int((~antes.isin(["NS", "TBD", "PST"])).sum()), sum(f[5] != "NS" for f in filas))):
        if hay < habia * MINIMO_DE_ANTES:
            raise MuyPocos(f"ESPN trajo {hay} {que} del torneo {temporada} y hay {habia} guardados. No guardé nada: "
                           "puede ser una falla de ESPN. Inténtalo más tarde.")


class EquipoDesconocido(Exception):
    """ESPN trajo un equipo que no está en src/nombres.py."""


def comprobar_equipos(temporada: int, filas: list[tuple]) -> None:
    """Un nombre que no se conoce sería un equipo más, sin historia: la tabla y la simulación saldrían mal. No se guarda nada."""
    if raros := sorted({e for f in filas for e in f[6:8] if clave(e) not in NOMBRES}):
        raise EquipoDesconocido(f"ESPN trajo equipos desconocidos en el torneo {temporada}: {', '.join(raros)}. No guardé nada. "
                                "Si es un club con otro nombre, agrégalo a ALIAS en src/nombres.py.")


def descargar(temporada: int) -> None:
    """Partidos del torneo `temporada`. Si sigue después de diciembre, continúa en los meses del año siguiente."""
    filas = []
    año, mes = temporada, 1
    while True:
        eventos = [e for e in pedir_mes(año, mes) if e["season"]["year"] == temporada]
        if año > temporada and not eventos:
            break
        filas += [f for e in eventos if (f := a_fila(e, temporada))]
        print(f"  {año}-{mes:02d}: {len(eventos)} partidos")
        año, mes = (año, mes + 1) if mes < 12 else (año + 1, 1)
        time.sleep(0.5)

    comprobar_equipos(temporada, filas)
    comprobar_cantidad(temporada, filas)
    guardar(filas)
    jugados = sum(1 for f in filas if f[5] != "NS")
    print(f"Temporada {temporada}: {len(filas)} partidos ({jugados} jugados)")


def torneos_por_descargar() -> list[int]:
    """El torneo en curso y, si ya no le quedan partidos, también el siguiente (puede no estar publicado)."""
    t = torneo_en_curso()
    return [t] if len(partidos_futuros()) else [t, t + 1]


# ---------------------------------------------------------------- goles y jugadores
def minuto(texto: str) -> int | None:
    """"45'+2'" -> 45; "3'" -> 3."""
    m = re.match(r"\s*(\d+)", texto or "")
    return int(m.group(1)) if m else None


def detalle_a_filas(partido_id: int, datos: dict) -> tuple[list[dict], list[dict], dict[str, int]]:
    """Del JSON de summary saca (goles, apariciones, goles por equipo según ESPN).
    No cuenta los penales de una definición a penales (shootout)."""
    comp = datos["header"]["competitions"][0]
    nombre_equipo = {c["id"]: c["team"]["displayName"] for c in comp["competitors"]}

    goles = []
    for d in comp.get("details", []):
        if not d.get("scoringPlay") or d.get("shootout"):
            continue
        atleta = (d.get("participants") or [{}])[0].get("athlete", {})
        reloj = d.get("clock", {}).get("displayValue", "")
        goles.append({
            "partido_id": partido_id,
            "orden": len(goles) + 1,
            "jugador_id": atleta.get("id"),
            "jugador": atleta.get("displayName"),
            "equipo": nombre_equipo.get(d.get("team", {}).get("id"), d.get("team", {}).get("displayName")),
            "minuto": minuto(reloj),
            "minuto_texto": reloj,
            "penal": int(bool(d.get("penaltyKick"))),
            "autogol": int(bool(d.get("ownGoal"))),
        })

    apariciones = []
    for r in datos.get("rosters", []):
        equipo = r["team"]["displayName"]
        for j in r.get("roster", []):
            if not (j.get("starter") or j.get("subbedIn")):
                continue  # en la banca sin entrar
            apariciones.append({
                "partido_id": partido_id,
                "jugador_id": j["athlete"]["id"],
                "jugador": j["athlete"].get("displayName"),
                "equipo": equipo,
                "posicion": j.get("position", {}).get("abbreviation"),
                "titular": int(bool(j.get("starter"))),
            })

    # ESPN a veces repite un jugador en las dos planillas: se queda la entrada de titular (o la primera).
    unicas: dict[str, dict] = {}
    for a in apariciones:
        previa = unicas.get(a["jugador_id"])
        if previa is None or (a["titular"] and not previa["titular"]):
            unicas[a["jugador_id"]] = a
    apariciones = list(unicas.values())

    por_equipo = {nombre: 0 for nombre in nombre_equipo.values()}
    for g in goles:
        por_equipo[g["equipo"]] = por_equipo.get(g["equipo"], 0) + 1
    return goles, apariciones, por_equipo


def cambiados(temporada: int) -> pd.DataFrame:
    """Partidos cuyos goles ya sumaban el marcador y ahora no, porque ESPN cambió el resultado después o los trae otra vez por jugar."""
    p = leer(
        "SELECT p.id, p.estado, p.local, p.visita, p.gl, p.gv, "
        "SUM(CASE WHEN g.equipo = p.local THEN 1 ELSE 0 END) AS goles_l, SUM(CASE WHEN g.equipo = p.visita THEN 1 ELSE 0 END) AS goles_v "
        "FROM partidos p JOIN detalle_partidos d ON d.partido_id = p.id LEFT JOIN goles g ON g.partido_id = p.id "
        "WHERE p.temporada = :t AND p.id < 0 AND d.cuadra = 1 AND p.estado IN ('FT', 'NS') "
        "GROUP BY p.id, p.estado, p.local, p.visita, p.gl, p.gv", t=temporada)
    return p[(p["estado"] == "NS") | (p["gl"] != p["goles_l"]) | (p["gv"] != p["goles_v"])]


def descargar_goles(temporada: int, reintentar: bool = False) -> list[str]:
    """Pide el detalle de los partidos terminados de ESPN que aún no están en detalle_partidos y, por unos días, el de los que no
    cuadraron: recién terminado un partido, ESPN puede traer el marcador y todavía no todos los goles. También el de los que
    cuadraban y cambiaron de marcador; si sigue sin cuadrar, conserva los goles que ya estaban. Devuelve los que hay que revisar:
    a ESPN le faltan goles, cambió un resultado o lo fijó el Tribunal (ver SECRETARIA)."""
    otros = cambiados(temporada)
    por_revisar = [f"{p.local} - {p.visita}: ya se había jugado y ESPN lo trae por jugar" for p in otros[otros["estado"] == "NS"].itertuples()]
    otros = set(otros.loc[otros["estado"] == "FT", "id"])
    condicion = "d.partido_id IS NULL OR d.cuadra = 0" if reintentar else "d.partido_id IS NULL OR (d.cuadra = 0 AND p.fecha > :desde)"
    if otros:
        condicion += f" OR p.id IN ({', '.join(str(int(i)) for i in otros)})"
    faltan = leer(
        "SELECT p.id, p.fecha, p.local, p.visita, p.gl, p.gv FROM partidos p "
        "LEFT JOIN detalle_partidos d ON d.partido_id = p.id "
        f"WHERE p.temporada = :t AND p.estado = 'FT' AND p.id < 0 AND ({condicion}) ORDER BY p.fecha",
        t=temporada, **({} if reintentar else {"desde": (datetime.now(timezone.utc) - ESPERA_GOLES).strftime("%Y-%m-%d")}),
    )
    for linea in por_revisar:
        print(f"  ⚠️  {linea}")
    if faltan.empty:
        print(f"Goles {temporada}: nada nuevo que descargar")
        return por_revisar

    no_cuadran = []
    limite = (datetime.now(timezone.utc) - GOLES_NORMAL).strftime("%Y-%m-%d")
    for k, p in enumerate(faltan.itertuples(), 1):
        r = SESION.get(URL_DETALLE, params={"event": -p.id}, timeout=30)
        comprobar(r)
        goles, apariciones, por_equipo = detalle_a_filas(p.id, r.json())
        cuadra = (por_equipo.get(p.local) == p.gl and por_equipo.get(p.visita) == p.gv)
        if not cuadra:
            no_cuadran.append(f"{p.local} {p.gl}-{p.gv} {p.visita} (ESPN: {por_equipo})")
            if p.fecha < limite or p.id in otros:
                por_revisar.append(no_cuadran[-1])
        if cuadra or p.id not in otros:
            guardar_detalle(p.id, goles, apariciones, cuadra, datetime.now(timezone.utc).isoformat(timespec="seconds"))
        if k % 20 == 0:
            print(f"  {temporada}: {k}/{len(faltan)} partidos")
        time.sleep(0.3)

    print(f"Goles {temporada}: {len(faltan)} partidos descargados, {len(no_cuadran)} no cuadran con el marcador")
    for linea in no_cuadran:
        print(f"  ⚠️  {linea}")
    return por_revisar


def error_conexion(e: requests.RequestException | Rechazo) -> None:
    """Termina con un mensaje claro cuando ESPN no responde, rechaza la conexión o cambia su respuesta. actualizar.sh distingue el código."""
    if isinstance(e, Rechazo):
        print(e, file=sys.stderr)
        sys.exit(6)
    if isinstance(e, (requests.ConnectionError, requests.Timeout)):
        print("No pude conectarme a ESPN (site.api.espn.com). Revisa tu conexión a internet e inténtalo de nuevo.", file=sys.stderr)
        sys.exit(7)
    sys.exit(f"ESPN respondió con un error: {e}. La API no es oficial y puede haber cambiado; inténtalo más tarde.")


if __name__ == "__main__":
    args = sys.argv[1:]
    reintentar = "--reintentar" in args
    args = [a for a in args if a != "--reintentar"]
    try:
        if len(args) >= 2 and args[0] == "descargar":
            for t in args[1:]:
                descargar(int(t))
        elif len(args) >= 2 and args[0] == "goles":
            if [x for t in args[1:] for x in descargar_goles(int(t), reintentar)]:
                print("Hay que revisar esos partidos: a ESPN le faltan goles hace más de dos días o cambió un resultado. Si lo fijó el "
                      "Tribunal, agrégalo a SECRETARIA, en src/espn.py.", file=sys.stderr)
                sys.exit(5)   # actualizar.sh sigue, pero avisa
        elif args == ["torneos"]:
            print(*torneos_por_descargar())
        else:
            print(__doc__)
    except MuyPocos as e:
        print(e, file=sys.stderr)
        sys.exit(3)   # actualizar.sh lo distingue de los demás errores
    except EquipoDesconocido as e:
        print(e, file=sys.stderr)
        sys.exit(4)   # ídem
    except (requests.RequestException, Rechazo) as e:
        error_conexion(e)
    except (KeyError, IndexError, TypeError, ValueError) as e:
        sys.exit(f"La respuesta de ESPN no tiene el formato esperado ({type(e).__name__}: {e}). "
                 "La API no es oficial y puede haber cambiado.")
