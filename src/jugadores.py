"""Minutos, goles, asistencias y tiros de cada jugador en cada partido de Primera, 2017 en adelante (ESPN).

Uso:
    python src/jugadores.py descargar 2017 2018   # lo que falte de esos torneos
    python src/jugadores.py fichas                # nacimiento y puesto de los jugadores que no los tengan
    python src/jugadores.py cobertura             # filas, jugadores y datos que faltan, por temporada
    python src/jugadores.py identidad             # filas y goles que cambian de jugador al separar a los homónimos

Las respuestas de ESPN quedan en respaldos/espn_jugadores (git la ignora) y no se piden dos veces. Los minutos salen de los
cambios y las rojas: en 50 partidos al azar, el 99,9 % quedó a 1 minuto o menos de los que publica ESPN. Lo que ESPN no
trae queda como NULL ("sin dato"), nunca como 0.
"""
import gzip
import json
import re
import sys
import time

import pandas as pd
import requests

import espn
from db import RAIZ, guardar_filas, leer, reemplazar
from modelo import ESTADOS_JUGADOS
from nombres import DOS_PERSONAS, canonico, unificar_jugadores

CACHE = RAIZ / "respaldos" / "espn_jugadores"
NUCLEO = "https://sports.core.api.espn.com/v2/sports/soccer/leagues/chi.1"
LADOS = {"home": "local", "away": "visita"}
PAUSA = 0.3
CAMPOS = {"goalAssists": "asistencias", "totalShots": "tiros", "shotsOnTarget": "tiros_arco"}
EDAD_MINIMA = 15.5     # si según su ficha debutó antes, la fecha de nacimiento está mala: queda sin edad
PUESTO_FICHA = {"G": "Arquero", "D": "Defensa", "M": "Medio", "F": "Delantero"}


# ---------------------------------------------------------------- lectura de un partido
def _minuto(texto: str | None) -> int | None:
    m = re.match(r"\s*(\d+)", texto or "")
    return min(int(m.group(1)), 90) if m else None


def leer_partido(partido_id: int, datos: dict, aparte: dict | None = None) -> list[dict]:
    """Una fila por jugador que entró a la cancha. `aparte`: {número: {dato de CAMPOS: valor}} para los partidos cuyo
    detalle viene sin estadísticas. Quien marcó, asistió, recibió tarjeta o fue parte de un cambio en un equipo sin
    alineación, o que no está en ella, queda con minutos NULL: jugó, pero no se sabe cuánto."""
    comp = datos["header"]["competitions"][0]
    lado = {c["team"]["id"]: LADOS[c["homeAway"]] for c in comp["competitors"]}
    entra, sale, roja, vistos = {}, {}, {}, {}
    for k in datos.get("keyEvents", []):
        quienes = [(p.get("athlete", {}).get("id"), p.get("athlete", {}).get("displayName")) for p in k.get("participants", [])]
        tipo, m, equipo = k["type"]["type"], _minuto(k.get("clock", {}).get("displayValue")), lado.get(k.get("team", {}).get("id"))
        if tipo == "substitution" and len(quienes) >= 2:
            entra[quienes[0][0], equipo], sale[quienes[1][0], equipo] = m, m
        if tipo.startswith("red-card") and quienes:
            roja[quienes[0][0], equipo] = m
        if tipo in ("substitution", "yellow-card") or tipo.startswith("red-card"):
            vistos.update({(i, equipo): n for i, n in quienes if i})

    goles: dict[tuple, list[int]] = {}
    for g in comp.get("details", []):
        quien = (g.get("participants") or [{}])[0].get("athlete", {})
        if g.get("scoringPlay") and not g.get("shootout") and not g.get("ownGoal") and quien.get("id"):
            clave = quien["id"], lado.get(g.get("team", {}).get("id"))
            goles.setdefault(clave, []).append(int(bool(g.get("penaltyKick"))))
            vistos.setdefault(clave, quien.get("displayName"))

    filas: dict[tuple, dict] = {}
    for r in datos.get("rosters", []):
        for j in r.get("roster", []):
            titular, entro = bool(j.get("starter")), bool(j.get("subbedIn"))
            clave = j["athlete"]["id"], lado[r["team"]["id"]]
            vistos.pop(clave, None)
            if not (titular or entro):
                continue
            jugadas = j.get("plays") or []
            cambios = [_minuto(x["clock"]["displayValue"]) for x in jugadas if x.get("substitution")]
            rojas = [_minuto(x["clock"]["displayValue"]) for x in jugadas if x.get("redCard")]
            desde = 0 if titular else entra.get(clave, cambios[0] if cambios else None)
            hasta = sale.get(clave, cambios[-1] if cambios else None) if j.get("subbedOut") else 90
            expulsado = [x for x in [*rojas, roja.get(clave)] if x is not None]
            if expulsado and hasta is not None:
                hasta = min(hasta, *expulsado)
            stats = {x["name"]: x.get("value") for x in j.get("stats", [])}
            datos_j = {n: stats.get(c) for c, n in CAMPOS.items()} if stats else (aparte or {}).get(clave[0], {})
            suyos = goles.get(clave, [])
            fila = {"partido_id": partido_id, "jugador_id": clave[0], "lado": clave[1], "jugador": j["athlete"].get("displayName") or "",
                    "titular": int(titular), "posicion": j.get("position", {}).get("abbreviation"),
                    "minutos": None if desde is None or hasta is None else max(0, hasta - desde), "goles": len(suyos), "penales": sum(suyos),
                    **{n: None if datos_j.get(n) is None else int(datos_j[n]) for n in CAMPOS.values()}}
            previa = filas.get(clave)   # ESPN a veces repite a un jugador en la misma planilla: gana la entrada de titular
            if previa is None or fila["titular"] > previa["titular"]:
                filas[clave] = fila
    for (ident, suyo), nombre in vistos.items():
        if suyo:
            suyos = goles.get((ident, suyo), [])
            filas[ident, suyo] = {"partido_id": partido_id, "jugador_id": ident, "lado": suyo, "jugador": nombre or "", "titular": None,
                                  "posicion": None, "minutos": None, "goles": len(suyos), "penales": sum(suyos), **dict.fromkeys(CAMPOS.values())}
    return list(filas.values())


# ---------------------------------------------------------------- descarga
def _pedir(url: str, **params) -> dict | None:
    r = espn.SESION.get(url, params=params, timeout=30)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    time.sleep(PAUSA)
    return r.json()


def _detalle(evento: int) -> dict:
    ruta = CACHE / "crudo" / f"{evento}.json.gz"
    if not ruta.exists():
        datos = _pedir(espn.URL_DETALLE, event=evento)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(ruta, "wt", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)
    with gzip.open(ruta, "rt", encoding="utf-8") as f:
        return json.load(f)


def _aparte(evento: int, datos: dict) -> dict:
    """Las estadísticas que faltan en el detalle (80 partidos de 2025), de la otra dirección de ESPN: una petición por jugador."""
    ruta = CACHE / "nucleo" / f"{evento}.json"
    if ruta.exists():
        return json.loads(ruta.read_text())
    salida = {}
    for r in datos.get("rosters", []):
        for j in r.get("roster", []):
            if j.get("starter") or j.get("subbedIn"):
                ident = j["athlete"]["id"]
                x = _pedir(f"{NUCLEO}/events/{evento}/competitions/{evento}/competitors/{r['team']['id']}/roster/{ident}/statistics/0")
                valores = {s["name"]: s["value"] for c in (x or {}).get("splits", {}).get("categories", []) for s in c["stats"]}
                if valores:
                    salida[ident] = {n: valores.get(c) for c, n in CAMPOS.items()}
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(salida))
    return salida


def descargar(temporadas: list[int]) -> int:
    """Guarda los partidos jugados de esas temporadas que aún no están. Si uno falla, sigue y queda para la próxima."""
    fallas = 0
    for t in temporadas:
        faltan = leer("SELECT e.partido_id, e.evento_id FROM enlaces_espn e JOIN partidos p ON p.id = e.partido_id "
                      "WHERE p.temporada = :t AND p.gl IS NOT NULL AND NOT EXISTS (SELECT 1 FROM jugadores_partido j WHERE j.partido_id = p.id) "
                      "ORDER BY p.fecha, p.id", t=t)
        for p in faltan.itertuples():
            try:
                datos = _detalle(p.evento_id)
                con_stats = any(j.get("stats") for r in datos.get("rosters", []) for j in r.get("roster", []))
                filas = leer_partido(p.partido_id, datos, None if con_stats else _aparte(p.evento_id, datos))
                reemplazar("jugadores_partido", filas, partido_id=p.partido_id)
            except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as e:
                fallas += 1
                print(f"  ⚠️  evento {p.evento_id}: {type(e).__name__}")
        print(f"Jugadores {t}: {len(faltan)} partidos nuevos")
    return fallas


def descargar_fichas() -> int:
    """Nacimiento y puesto de quienes no tienen ficha. ESPN la da por temporada: se pide la última en que jugó."""
    faltan = leer("SELECT j.jugador_id, MAX(p.temporada) AS temporada FROM jugadores_partido j JOIN partidos p ON p.id = j.partido_id "
                  "WHERE NOT EXISTS (SELECT 1 FROM fichas_jugador f WHERE f.jugador_id = j.jugador_id) GROUP BY j.jugador_id ORDER BY j.jugador_id")
    ruta = CACHE / "fichas.json"
    guardadas, fallas = json.loads(ruta.read_text()) if ruta.exists() else {}, 0
    for f in faltan.itertuples():
        if f.jugador_id not in guardadas:
            try:
                x = _pedir(f"{NUCLEO}/seasons/{f.temporada}/athletes/{f.jugador_id}") or {}
            except requests.RequestException:
                fallas += 1
                continue
            guardadas[f.jugador_id] = {"nacimiento": (x.get("dateOfBirth") or "")[:10] or None, "puesto": (x.get("position") or {}).get("abbreviation")}
    CACHE.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(guardadas, ensure_ascii=False))
    guardar_filas("fichas_jugador", [{"jugador_id": i, **guardadas[i]} for i in faltan["jugador_id"] if i in guardadas])
    print(f"Fichas: {len(faltan)} nuevas, {fallas} fallaron")
    return fallas


# ---------------------------------------------------------------- para el modelo
def cargar(separar: bool = True) -> pd.DataFrame:
    """Una fila por jugador y partido jugado en cancha (sin los resueltos por secretaría), con la identidad corregida:
    jugador_id, jugador, equipo, rival, temporada, fecha, puesto_partido, minutos, goles, tiros_arco, nacimiento, puesto_ficha…

    `nacimiento` queda vacío si con esa fecha habría debutado antes de los 15 años y medio, y también para los números que
    ESPN usa para dos personas: no se sabe de cuál de las dos es."""
    estados = ", ".join(f"'{e}'" for e in ESTADOS_JUGADOS)
    d = leer("SELECT j.*, p.temporada, p.fecha, p.local, p.visita, p.gl, p.gv, e.tiros_arco AS arco_equipo, f.nacimiento, f.puesto AS puesto_ficha "
             "FROM jugadores_partido j JOIN partidos p ON p.id = j.partido_id "
             "LEFT JOIN estadisticas_equipo e ON e.partido_id = j.partido_id AND e.lado = j.lado "
             f"LEFT JOIN fichas_jugador f ON f.jugador_id = j.jugador_id WHERE p.estado IN ({estados}) ORDER BY p.fecha, p.id, j.jugador_id, j.lado")
    d["fecha"] = pd.to_datetime(d["fecha"], utc=True, format="mixed")
    for c in ("local", "visita"):
        d[c] = d[c].map(canonico)
    es_local = d["lado"] == "local"
    d["equipo"], d["rival"] = d["local"].where(es_local, d["visita"]), d["visita"].where(es_local, d["local"])
    d["goles_equipo"] = d["gl"].where(es_local, d["gv"])
    d["numero_espn"] = d["jugador_id"]
    d = unificar_jugadores(d, frozenset() if separar else frozenset(DOS_PERSONAS))
    d["jugador_id"] = d["jugador_id"].astype(object)
    d["nacimiento"] = pd.to_datetime(d["nacimiento"], utc=True, errors="coerce")
    debut = (d["fecha"] - d["nacimiento"]).dt.days.groupby(d["numero_espn"]).transform("min") / 365.25
    compartido = d["numero_espn"].isin({i for i, _ in DOS_PERSONAS})
    d.loc[(debut < EDAD_MINIMA) | compartido, "nacimiento"] = pd.NaT
    d["puesto_ficha"] = d["puesto_ficha"].map(PUESTO_FICHA)
    for c in ("minutos", "titular", "tiros_arco", "tiros", "asistencias", "arco_equipo"):
        d[c] = d[c].astype(float)
    return d.drop(columns=["local", "visita", "gl", "gv"]).sort_values(["fecha", "partido_id", "jugador_id"], kind="stable").reset_index(drop=True)


def cobertura() -> pd.DataFrame:
    d = cargar()
    g = d.groupby("temporada")
    return pd.DataFrame({"partidos": g["partido_id"].nunique(), "filas": g.size(), "jugadores": g["jugador_id"].nunique(), "goles": g["goles"].sum(),
                         "sin_minutos": g["minutos"].apply(lambda s: int(s.isna().sum())), "sin_tiros": g["tiros_arco"].apply(lambda s: int(s.isna().sum()))})


def identidad() -> pd.DataFrame:
    """Lo que cambia de jugador al separar a los homónimos, por número de ESPN y equipo."""
    d = cargar()
    c = d[d["jugador_id"] != d["numero_espn"]]
    t = c.groupby(["numero_espn", "jugador", "equipo", "jugador_id"]).agg(filas=("partido_id", "size"), minutos=("minutos", "sum"), goles=("goles", "sum"),
                                                                          desde=("temporada", "min"), hasta=("temporada", "max")).reset_index()
    t["por_confirmar"] = [DOS_PERSONAS[n, e].por_confirmar for n, e in zip(t["numero_espn"], t["equipo"])]
    return t


if __name__ == "__main__":
    orden, resto = (sys.argv[1:2] or [""])[0], sys.argv[2:]
    if orden == "descargar" and resto:
        sys.exit(1 if descargar([int(t) for t in resto]) else 0)
    elif orden == "fichas":
        sys.exit(1 if descargar_fichas() else 0)
    elif orden == "cobertura":
        print(cobertura().to_string())
    elif orden == "identidad":
        t = identidad()
        print(t.to_string(index=False))
        print(f"Total: {t['filas'].sum()} filas y {t['goles'].sum()} goles")
    else:
        print(__doc__)
