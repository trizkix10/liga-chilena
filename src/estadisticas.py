"""Estadísticas por partido (ESPN), árbitro y público (chile-primera-historica) de la Primera División, 2017 en adelante.

Uso:
    python src/estadisticas.py enlazar 2017 2018     # busca en ESPN los partidos que vienen de otra fuente
    python src/estadisticas.py descargar 2017 2018   # tarjetas, córners, tapadas, tiros, faltas y posesión que falten
    python src/estadisticas.py previas               # amarilla que ya tenía cada expulsado, si falta (una vez)
    python src/estadisticas.py arbitros              # árbitro y público de 2017–2026
    python src/estadisticas.py actualizar 2027       # lo que falte de esos torneos (lo usa actualizar.sh)
    python src/estadisticas.py cobertura             # cuántos partidos tienen cada dato, por temporada
    python src/estadisticas.py raros                 # valores que conviene mirar
    python src/estadisticas.py exportar              # genera web/estadisticas.js
    python src/estadisticas.py validar 30            # compara una muestra de 2022–2024 con API-Football

No cambia la tabla `partidos`: el enlace con ESPN y los datos nuevos van en tablas aparte. Un dato que la fuente no trae
queda como NULL ("sin dato"), nunca como 0.

Fuentes: ESPN (API pública no oficial) y https://github.com/miguelcarcamov/chile-primera-historica, derivada de
Wikipedia ("Contribuyentes de Wikipedia"), licencia CC BY-SA 4.0.
"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

import espn
import historica
from db import cargar_env, guardar_filas, leer, reemplazar
from modelo import ESTADOS_JUGADOS
from nombres import canonico, clave_jugador, unificar_jugadores
from torneo import vigente

LADOS = {"home": "local", "away": "visita"}
CAMPOS = {"yellowCards": "amarillas", "redCards": "rojas", "wonCorners": "corners", "saves": "tapadas",
          "totalShots": "tiros", "shotsOnTarget": "tiros_arco", "foulsCommitted": "faltas", "possessionPct": "posesion"}
FUENTE_HISTORICA = "chile-primera-historica"
JUGADOS = "('FT', 'AET', 'PEN', 'AWD', 'WO')"
URL_EQUIPO = ("https://sports.core.api.espn.com/v2/sports/soccer/leagues/chi.1/events/{evento}/competitions/{evento}"
              "/competitors/{equipo}/statistics")
PAUSA = 0.3
SALIDA = Path(__file__).resolve().parent.parent / "web" / "estadisticas.js"
MIN_ARQUERO, MIN_ARBITRO = 10, 15   # partidos con dato para aparecer en las tablas de la página
METRICAS = ["amarillas", "rojas", "corners", "tapadas", "tiros", "tiros_arco"]   # las que muestra la página
ESPERA = timedelta(days=14)   # hasta cuándo se vuelve a pedir un partido que ESPN muestra sin estadísticas
# Partidos ganados en cancha y perdidos por secretaría: ESPN muestra el marcador del tribunal y `partidos`, el de la cancha.
# Clave: id del evento en ESPN. Valor: marcador en cancha, según los goles que trae el mismo evento.
EN_CANCHA = {660364: (2, 1)}   # Coquimbo Unido–Cobresal, 13 de marzo de 2023: 0-3 por alineación indebida

# La fuente trata como una sola persona a dos árbitros y como varias a otros. Comprobado en las fichas de árbitros de
# campeonatochileno.cl (22 de diciembre de 2026): Cristián Garay Reyes y Cristián Galaz Sepúlveda son dos personas;
# solo hay un Felipe González (Alveal) y un Diego Flores (Seguel).
OTRO_ARBITRO = {
    "cristian galaz": "Cristián Galaz",
    "felipe gonzalez": "Felipe González Alveal",
    "felipe gonzalez alveal": "Felipe González Alveal",
    "felipe andres gonzalez alveal": "Felipe González Alveal",
    "fabian esteban reyes fuenzalida": "Fabián Reyes",
    "diego flores seguel": "Diego Flores",
}


# ---------------------------------------------------------------- enlace con ESPN
def dia_chile(fecha: str) -> pd.Timestamp:
    """Día del partido en Chile. Los de 2017–2021 no tienen hora y usan el mediodía UTC, que es el mismo día."""
    return pd.to_datetime(fecha, utc=True).tz_convert("America/Santiago").tz_localize(None).normalize()


def emparejar(partidos: pd.DataFrame, eventos: list[dict]) -> tuple[list[dict], list[str]]:
    """Une partidos (id, temporada, fecha, local, visita, gl, gv) con eventos de ESPN por temporada, local y visita.
    Devuelve los enlaces y la lista de lo que no calza. Con el marcador distinto no enlaza; con la fecha distinta sí
    (es el único cruce de esa temporada con ese local), pero lo avisa."""
    por_clave: dict[tuple, list[tuple]] = {}
    for e in eventos:
        fila = espn.a_fila(e, e["season"]["year"])
        if fila and fila[5] != "NS":
            por_clave.setdefault((fila[2], canonico(fila[6]), canonico(fila[7])), []).append(fila)

    enlaces, avisos = [], []
    for p in partidos.itertuples():
        nombre = f"{p.temporada} {str(p.fecha)[:10]} {canonico(p.local)} {p.gl:.0f}-{p.gv:.0f} {canonico(p.visita)}"
        opciones = por_clave.get((p.temporada, canonico(p.local), canonico(p.visita)), [])
        if not opciones:
            avisos.append(f"{nombre}: no está en ESPN")
            continue
        iguales = [o for o in opciones if EN_CANCHA.get(-o[0], (o[8], o[9])) == (p.gl, p.gv)]
        if len(iguales) != 1:
            avisos.append(f"{nombre}: ESPN tiene " + " y ".join(f"{o[8]}-{o[9]} ({o[3][:10]})" for o in opciones)
                          + "; no lo enlazo")
            continue
        o = iguales[0]
        if -o[0] in EN_CANCHA:
            avisos.append(f"{nombre}: ESPN muestra el {o[8]}-{o[9]} del tribunal; es el mismo partido y lo enlazo")
        dias = (dia_chile(o[3]) - dia_chile(p.fecha)).days
        if dias:
            avisos.append(f"{nombre}: mismo marcador, pero en ESPN se jugó el {dia_chile(o[3]):%Y-%m-%d}; lo enlazo")
        enlaces.append({"partido_id": p.id, "evento_id": -o[0], "fecha_espn": o[3]})
    return enlaces, avisos


def eventos_torneo(temporada: int) -> list[dict]:
    """Partidos de un torneo en ESPN, sin definiciones ni liguillas."""
    eventos, año, mes = [], temporada, 1
    while True:
        del_mes = [e for e in espn.pedir_mes(año, mes) if e["season"]["year"] == temporada]
        if año > temporada and not del_mes:
            break
        eventos += [e for e in del_mes if "playoff" not in e["season"].get("slug", "")]
        año, mes = (año, mes + 1) if mes < 12 else (año + 1, 1)
        time.sleep(PAUSA)
    return eventos


def enlazar(temporada: int) -> list[str]:
    """Enlaza los partidos jugados que aún no tienen evento. Los que vienen de ESPN ya lo traen en el id."""
    faltan = leer("SELECT p.* FROM partidos p LEFT JOIN enlaces_espn e ON e.partido_id = p.id WHERE p.temporada = :t "
                  f"AND p.estado IN {JUGADOS} AND e.partido_id IS NULL ORDER BY p.fecha, p.id", t=temporada)
    propios = faltan[faltan["id"] < 0]
    guardar_filas("enlaces_espn", [{"partido_id": p.id, "evento_id": -p.id, "fecha_espn": p.fecha}
                                   for p in propios.itertuples()])
    otros = faltan[faltan["id"] > 0]
    avisos = []
    if len(otros):
        enlaces, avisos = emparejar(otros, eventos_torneo(temporada))
        guardar_filas("enlaces_espn", enlaces)
    print(f"Enlaces {temporada}: {len(faltan)} partidos sin enlazar, {len(avisos)} avisos")
    for a in avisos:
        print(f"  ⚠️  {a}")
    return avisos


# ---------------------------------------------------------------- estadísticas de ESPN
def numero(texto) -> float | None:
    """'42.2' -> 42.2; vacío o texto -> None."""
    try:
        return float(texto)
    except (TypeError, ValueError):
        return None


def entero(texto) -> int | None:
    n = numero(texto)
    return None if n is None else int(n)


def valores_equipo(estadisticas: dict) -> dict:
    """{'wonCorners': '4', ...} de ESPN -> {'corners': 4, ...}; lo que falta queda en None."""
    return {campo: (numero if campo == "posesion" else entero)(estadisticas.get(k)) for k, campo in CAMPOS.items()}


def pedir_equipos(evento: int, datos: dict) -> None:
    """A unos partidos (los de las primeras fechas de 2025) les faltan las estadísticas en el detalle, pero ESPN las tiene
    en otra dirección, un equipo por petición. Las agrega a `datos` con la forma que tendrían ahí."""
    for t in datos.get("boxscore", {}).get("teams", []):
        if not t.get("statistics"):
            r = espn.SESION.get(URL_EQUIPO.format(evento=evento, equipo=t["team"]["id"]), timeout=30)
            if r.status_code == 404:   # tampoco están ahí
                continue
            espn.comprobar(r)
            t["statistics"] = [x for c in r.json().get("splits", {}).get("categories", []) for x in c["stats"]]
            time.sleep(PAUSA)


def tarjetas_de_jugadas(datos: dict) -> dict[str, dict]:
    """Tarjetas por jugador según la lista de jugadas: {jugador_id: {'yellowCards': 1, 'redCards': 0}}. Cuenta como la
    planilla de ESPN: al expulsado no le suma la amarilla que ya tenía."""
    tarjetas: dict[str, dict] = {}
    for k in datos.get("keyEvents", []):
        tipo = k["type"]["text"]
        if tipo in ("Yellow Card", "Red Card") and k.get("participants"):
            t = tarjetas.setdefault(k["participants"][0]["athlete"]["id"], {"yellowCards": 0, "redCards": 0})
            t["yellowCards" if tipo == "Yellow Card" else "redCards"] += 1
    for t in tarjetas.values():
        if t["redCards"]:
            t["yellowCards"] = 0
    return tarjetas


def amarillas_previas(partido_id: int, datos: dict, equipos: list[dict]) -> list[dict]:
    """La amarilla que ya tenía cada expulsado y que ESPN no suma al equipo, según la lista de jugadas. Nunca corrige más
    que eso: si las jugadas difieren de la planilla por otra razón, manda la planilla. Sin jugadas y con un expulsado, None."""
    comp = datos["header"]["competitions"][0]
    lado = {c["team"]["id"]: LADOS[c["homeAway"]] for c in comp["competitors"]}
    amonestados, expulsados = {"local": set(), "visita": set()}, {"local": set(), "visita": set()}
    jugadas = datos.get("keyEvents") or []
    for k in jugadas:
        tipo, equipo = k["type"]["text"], lado.get(k.get("team", {}).get("id"))
        if tipo in ("Yellow Card", "Red Card") and k.get("participants") and equipo:
            (amonestados if tipo == "Yellow Card" else expulsados)[equipo].add(k["participants"][0]["athlete"]["id"])
    filas = []
    for e in equipos:
        a, x = amonestados[e["lado"]], expulsados[e["lado"]]
        falta = not jugadas and e["rojas"] != 0
        previas = None if falta or e["amarillas"] is None else min(max(len(a) - e["amarillas"], 0), len(a & x))
        filas.append({"partido_id": partido_id, "lado": e["lado"], "previas": previas})
    return filas


def leer_detalle(partido_id: int, datos: dict) -> tuple[list[dict], list[dict]]:
    """Del JSON de summary saca (estadísticas por equipo, arqueros que jugaron y jugadores con tarjetas)."""
    comp = datos["header"]["competitions"][0]
    lado = {c["team"]["id"]: LADOS[c["homeAway"]] for c in comp["competitors"]}
    goles = sum(entero(c.get("score")) or 0 for c in comp["competitors"])

    equipos = []
    for t in datos.get("boxscore", {}).get("teams", []):
        fila = valores_equipo({s["name"]: s.get("displayValue") for s in t.get("statistics", [])})
        if any(v is not None for v in fila.values()):
            equipos.append({"partido_id": partido_id, "lado": lado[t["team"]["id"]], **fila})
    if len(equipos) == 2:
        suma = lambda campo: sum(e[campo] or 0 for e in equipos)
        # Ni un tiro, o menos tiros que goles: ESPN no siguió el partido. No son ceros de verdad.
        if suma("tiros") == 0 or suma("tiros") < goles:
            equipos = []
        # Ninguna tapada en todo el partido, pero más tiros al arco que goles: las tapadas faltan (febrero de 2021).
        elif suma("tapadas") == 0 and suma("tiros_arco") > goles:
            for e in equipos:
                e["tapadas"] = None

    planilla = any(j.get("stats") for r in datos.get("rosters", []) for j in r.get("roster", []))
    jugadas = {} if planilla else tarjetas_de_jugadas(datos)
    jugadores: dict[str, dict] = {}
    for r in datos.get("rosters", []) if equipos else []:
        for j in r.get("roster", []):
            s = {x["name"]: x.get("value") for x in j.get("stats", [])} or jugadas.get(j["athlete"]["id"], {})
            jugo = bool(j.get("starter") or j.get("subbedIn"))
            arquero = jugo and (j.get("position", {}).get("abbreviation") == "G" or "saves" in s)
            if not (arquero or s.get("yellowCards") or s.get("redCards")):
                continue
            fila = {"partido_id": partido_id, "jugador_id": j["athlete"]["id"], "jugador": j["athlete"]["displayName"],
                    "lado": lado[r["team"]["id"]], "arquero": int(arquero), "titular": int(bool(j.get("starter"))),
                    "tapadas": entero(s.get("saves")) if arquero else None,
                    "deducida": 0, "recibidos": entero(s.get("goalsConceded")) if arquero else None,
                    "amarillas": entero(s.get("yellowCards")), "rojas": entero(s.get("redCards"))}
            previa = jugadores.get(fila["jugador_id"])   # ESPN a veces repite un jugador: gana la entrada de titular
            if previa is None or fila["titular"] > previa["titular"]:
                jugadores[fila["jugador_id"]] = fila

    # En muchos partidos (casi todo 2021 y 2022) ESPN da las tapadas del equipo, pero deja al arquero en 0. Si atajó uno
    # solo, las del equipo son suyas y se marcan como deducidas; si atajaron dos, no se sabe cómo repartirlas: sin dato.
    for e in equipos:
        arqueros = [j for j in jugadores.values() if j["arquero"] and j["lado"] == e["lado"]]
        if sum(j["tapadas"] or 0 for j in arqueros) != e["tapadas"]:
            for j in arqueros:
                j["tapadas"], j["deducida"] = (e["tapadas"], 1) if len(arqueros) == 1 and e["tapadas"] is not None else (None, 0)
    return equipos, list(jugadores.values())


def guardar_detalle(partido_id: int, datos: dict) -> bool:
    """Guarda las estadísticas de un partido y lo marca como descargado. Devuelve si ESPN las traía. Si no las traía y el
    partido es reciente, queda pendiente: ESPN puede publicarlas después."""
    equipos, jugadores = leer_detalle(partido_id, datos)
    reemplazar("estadisticas_equipo", equipos, partido_id=partido_id)
    reemplazar("estadisticas_jugador", jugadores, partido_id=partido_id)
    reemplazar("amarillas_previas", amarillas_previas(partido_id, datos, equipos), partido_id=partido_id)
    info = datos.get("gameInfo", {})
    oficiales = sorted(info.get("officials") or [], key=lambda o: o.get("order", 99))
    previo = leer("SELECT * FROM arbitro_publico WHERE partido_id = :p", p=partido_id)
    a = previo.iloc[0].to_dict() if len(previo) else {}
    # ESPN escribe 0 cuando no sabe el público, así que ese 0 es "sin dato". La fuente histórica manda si ya está.
    if a.get("arbitro_fuente") != FUENTE_HISTORICA:
        conocidos = {clave_jugador(n): n for n in leer("SELECT DISTINCT arbitro FROM arbitro_publico WHERE arbitro_fuente = :f",
                                                      f=FUENTE_HISTORICA)["arbitro"]}
        a["arbitro"] = arbitro(oficiales[0]["fullName"], conocidos) if oficiales else None
        a["arbitro_fuente"] = "ESPN" if oficiales else None
    if a.get("publico_fuente") != FUENTE_HISTORICA:
        a["publico"] = info.get("attendance") or None
        a["publico_fuente"] = "ESPN" if a["publico"] else None
    reemplazar("arbitro_publico", [{"partido_id": partido_id, "arbitro": a["arbitro"], "arbitro_fuente": a["arbitro_fuente"],
                                    "publico": None if pd.isna(a["publico"]) else int(a["publico"]),
                                    "publico_fuente": a["publico_fuente"]}], partido_id=partido_id)
    enlace = leer("SELECT * FROM enlaces_espn WHERE partido_id = :p", p=partido_id).iloc[0].to_dict()
    ahora = datetime.now(timezone.utc)
    reciente = ahora - pd.to_datetime(enlace["fecha_espn"], utc=True) < ESPERA
    enlace["descargado"] = None if reciente and not equipos else ahora.isoformat(timespec="seconds")
    reemplazar("enlaces_espn", [enlace], partido_id=partido_id)
    return bool(equipos)


def completar_previas() -> int:
    """Pide de nuevo el detalle de los partidos que ya tienen estadísticas, pero no amarillas_previas (los descargados
    antes de que existiera esa tabla). Devuelve cuántos fallaron."""
    faltan = leer("SELECT DISTINCT x.partido_id, x.evento_id FROM enlaces_espn x JOIN estadisticas_equipo e ON e.partido_id = x.partido_id "
                  "LEFT JOIN amarillas_previas a ON a.partido_id = x.partido_id WHERE a.partido_id IS NULL ORDER BY x.partido_id")
    equipos, fallas = leer("SELECT * FROM estadisticas_equipo"), 0
    for k, p in enumerate(faltan.itertuples(), 1):
        try:
            r = espn.SESION.get(espn.URL_DETALLE, params={"event": p.evento_id}, timeout=30)
            espn.comprobar(r)
            suyas = [{c: None if pd.isna(v) else v for c, v in f.items()} for f in equipos[equipos["partido_id"] == p.partido_id].to_dict("records")]
            filas = amarillas_previas(p.partido_id, r.json(), suyas)
            reemplazar("amarillas_previas", [f | {"previas": None if f["previas"] is None else int(f["previas"])} for f in filas],
                       partido_id=int(p.partido_id))
        except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as e:
            fallas += 1
            print(f"  ⚠️  evento {p.evento_id}: {type(e).__name__}")
        if k % 100 == 0:
            print(f"  {k}/{len(faltan)}")
        time.sleep(PAUSA)
    print(f"Amarillas previas: {len(faltan)} partidos por completar, {fallas} fallaron")
    return fallas


def descargar(temporada: int) -> int:
    """Pide el detalle de los partidos enlazados que aún no lo tienen. Si uno falla, sigue con los demás y lo deja
    pendiente para la próxima vez. Devuelve cuántos fallaron."""
    faltan = leer("SELECT e.partido_id, e.evento_id FROM enlaces_espn e JOIN partidos p ON p.id = e.partido_id "
                  "WHERE p.temporada = :t AND e.descargado IS NULL ORDER BY p.fecha", t=temporada)
    sin_datos, fallas = [], []
    for k, p in enumerate(faltan.itertuples(), 1):
        try:
            r = espn.SESION.get(espn.URL_DETALLE, params={"event": p.evento_id}, timeout=30)
            espn.comprobar(r)
            datos = r.json()
            pedir_equipos(p.evento_id, datos)
            if not guardar_detalle(p.partido_id, datos):
                sin_datos.append(p.evento_id)
        except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as e:
            fallas.append(f"evento {p.evento_id}: {type(e).__name__}")
            if len(fallas) >= 5 and len(fallas) == k:
                print("  ⚠️  Los primeros 5 fallaron: ESPN no responde o cambió. Lo dejo para la próxima vez.")
                break
        if k % 50 == 0:
            print(f"  {temporada}: {k}/{len(faltan)}")
        time.sleep(PAUSA)
    print(f"Estadísticas {temporada}: {len(faltan)} partidos por bajar, {len(sin_datos)} sin estadísticas en ESPN, "
          f"{len(fallas)} fallaron")
    for f in fallas[:10]:
        print(f"  ⚠️  {f}")
    return len(fallas)


# ---------------------------------------------------------------- árbitro y público
def arbitro(nombre: str, registro: dict[str, str] | None = None) -> str:
    """Nombre unificado. `registro`: clave_jugador(variante) -> nombre, sacado de la fuente histórica."""
    k = clave_jugador(nombre)
    return OTRO_ARBITRO.get(k) or (registro or {}).get(k) or nombre.strip()


def filas_arbitros(mios: pd.DataFrame, partidos: pd.DataFrame, fases: pd.DataFrame, clubes: pd.DataFrame,
                   nombres: pd.DataFrame, variantes: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, str]]:
    """Árbitro y público de mis partidos según la fuente, unidos por temporada, local y visita, y el registro de nombres."""
    oficial = nombres.set_index("referee_id")["name"]
    registro = {clave_jugador(v.name): oficial[v.referee_id] for v in variantes.itertuples(index=False)}
    p = partidos.merge(fases, on="stage_id")
    p["temporada"] = p["tournament_id"].str[:4].astype(int)
    p = p[p["tournament_id"].str.endswith("-campeonato") & (p["phase"] == "league")
          & (p["temporada"] >= min(historica.TEMPORADAS))].copy()
    club = clubes[clubes["club_id"].isin(p["home_club_id"])].set_index("club_id")["name"].map(canonico)
    p["local"], p["visita"] = p["home_club_id"].map(club), p["away_club_id"].map(club)
    p["arbitro"] = [None if pd.isna(x) else arbitro(x, registro) for x in p["referee_raw"]]
    m = mios.assign(local=mios["local"].map(canonico), visita=mios["visita"].map(canonico))
    return m.merge(p[["temporada", "local", "visita", "arbitro", "attendance", "home_goals", "away_goals"]],
                   on=["temporada", "local", "visita"], how="inner", validate="one_to_one"), registro


def importar_arbitros() -> None:
    """Guarda árbitro y público de la fuente histórica. Donde no los trae, queda lo que diga ESPN."""
    mios = leer(f"SELECT id, temporada, local, visita FROM partidos WHERE estado IN {JUGADOS}")
    filas, registro = filas_arbitros(mios, *(historica.pedir(t) for t in ("matches", "stages", "clubs", "referees", "referee_names")))
    previo = leer("SELECT * FROM arbitro_publico").set_index("partido_id").to_dict("index")
    nuevas = []
    for f in filas.itertuples():
        a = previo.get(f.id, {})
        de_espn = lambda dato: a.get(dato) if a.get(f"{dato}_fuente") == "ESPN" else None
        hay_arbitro, hay_publico = isinstance(f.arbitro, str), pd.notna(f.attendance)
        arb = f.arbitro if hay_arbitro else de_espn("arbitro")
        pub = f.attendance if hay_publico else de_espn("publico")
        nuevas.append({"partido_id": f.id, "arbitro": arb,
                       "arbitro_fuente": FUENTE_HISTORICA if hay_arbitro else "ESPN" if arb else None,
                       "publico": None if pd.isna(pub) else int(pub),
                       "publico_fuente": FUENTE_HISTORICA if hay_publico else None if pd.isna(pub) else "ESPN"})
    guardar_filas("arbitro_publico", nuevas)
    # Los partidos que solo tiene ESPN también usan el nombre unificado.
    for pid, a in previo.items():
        if pid not in set(filas["id"]) and a["arbitro"]:
            guardar_filas("arbitro_publico", [{"partido_id": pid, **a, "arbitro": arbitro(a["arbitro"], registro)}])
    print(f"Árbitro y público: {len(nuevas)} de {len(mios)} partidos, versión {historica.VERSION[:7]} de la fuente")


# ---------------------------------------------------------------- revisión
def tabla_cobertura() -> pd.DataFrame:
    """Partidos jugados por temporada y cuántos tienen cada dato en los dos equipos."""
    campos = list(CAMPOS.values())
    p = leer(f"SELECT id, temporada FROM partidos WHERE estado IN {JUGADOS}").set_index("id")
    e = leer("SELECT * FROM estadisticas_equipo")
    completos = e[campos].notna().groupby(e["partido_id"]).agg(["sum"]).droplevel(1, axis=1) == 2
    j = leer("SELECT partido_id, arquero, tapadas, lado FROM estadisticas_jugador WHERE arquero = 1")
    por_lado = j["tapadas"].notna().groupby([j["partido_id"], j["lado"]]).all().groupby(level=0).sum() == 2
    # Las tarjetas por jugador están completas si suman las del equipo en los dos lados.
    t = leer("SELECT partido_id, lado, SUM(amarillas) AS a, SUM(rojas) AS r FROM estadisticas_jugador GROUP BY partido_id, lado")
    t = e[["partido_id", "lado", "amarillas", "rojas"]].merge(t, on=["partido_id", "lado"], how="left").fillna({"a": 0, "r": 0})
    cuadran = ((t["amarillas"] == t["a"]) & (t["rojas"] == t["r"])).groupby(t["partido_id"]).sum() == 2
    a = leer("SELECT partido_id, arbitro, publico FROM arbitro_publico").set_index("partido_id")
    enlace = leer("SELECT partido_id FROM enlaces_espn")["partido_id"]
    t = p.assign(partidos=True, enlazados=p.index.isin(enlace)).join(completos)
    t["arqueros"], t["tarjetas_jugador"] = por_lado, cuadran
    t["arbitro"], t["publico"] = a["arbitro"].notna(), a["publico"].notna()
    return t.fillna(False).infer_objects().groupby("temporada").sum().astype(int)


def raros() -> list[str]:
    """Valores imposibles o muy poco comunes, para mirarlos a mano."""
    d = leer("SELECT p.temporada, p.fecha, p.local, p.visita, p.gl, p.gv, p.estado, e.* FROM estadisticas_equipo e "
             "JOIN partidos p ON p.id = e.partido_id ORDER BY p.fecha")
    d["goles"] = d["gl"].where(d["lado"] == "local", d["gv"])
    rival = d[["partido_id", "lado", "tiros_arco", "goles", "posesion"]].assign(lado=d["lado"].map({"local": "visita", "visita": "local"}))
    d = d.merge(rival, on=["partido_id", "lado"], suffixes=("", "_rival"))
    reglas = {
        "más tiros al arco que tiros": d["tiros_arco"] > d["tiros"],
        "posesión que no suma 100": (d["posesion"] + d["posesion_rival"] - 100).abs() > 1,
        "más tapadas que tiros al arco del rival": d["tapadas"] > d["tiros_arco_rival"],
        "faltan 3 o más tapadas (tiros al arco del rival − goles)": d["tiros_arco_rival"] - d["goles_rival"] - d["tapadas"] >= 3,
        "8 o más amarillas": d["amarillas"] >= 8,
        "3 o más rojas": d["rojas"] >= 3,
        "18 o más córners": d["corners"] >= 18,
        "14 o más tapadas": d["tapadas"] >= 14,
        "35 o más tiros": d["tiros"] >= 35,
        "sin un solo tiro": d["tiros"] == 0,
        "menos de 3 faltas": d["faltas"] < 3,
        "30 o más faltas": d["faltas"] >= 30,
        "posesión de menos de 20": d["posesion"] < 20,
    }
    salida = []
    for regla, cumple in reglas.items():
        x = d[cumple]
        salida.append(f"{regla}: {len(x)} equipos-partido {x.groupby('temporada').size().to_dict() if len(x) else ''}")
        for f in x.head(4).itertuples():
            salida.append(f"    {f.fecha[:10]} {canonico(f.local)}–{canonico(f.visita)} ({f.lado}): tiros {f.tiros:.0f}, al arco "
                          f"{f.tiros_arco:.0f}, tapadas {f.tapadas:.0f}, córners {f.corners:.0f}, faltas {f.faltas:.0f}, "
                          f"amarillas {f.amarillas:.0f}, rojas {f.rojas:.0f}, posesión {f.posesion}")
    return salida


def validar(n: int) -> None:
    """Compara una muestra al azar (siempre la misma) de 2022–2024 con API-Football. Gasta una petición por partido."""
    import datos
    cargar_env()
    cuota = datos.pedir("status")["response"]["requests"]
    if cuota["limit_day"] - cuota["current"] < n + 5:
        sys.exit(f"Quedan {cuota['limit_day'] - cuota['current']} peticiones hoy en API-Football y hacen falta {n + 5}. Prueba mañana.")
    p = leer(f"SELECT id, temporada, local, visita FROM partidos WHERE temporada BETWEEN 2022 AND 2024 AND estado IN {JUGADOS} "
             "AND id IN (SELECT partido_id FROM estadisticas_equipo) ORDER BY id")
    muestra = pd.concat([g.sample(n // 3, random_state=2027) for _, g in p.groupby("temporada")])
    claves = {"Yellow Cards": "amarillas", "Red Cards": "rojas", "Corner Kicks": "corners", "Goalkeeper Saves": "tapadas",
              "Total Shots": "tiros", "Shots on Goal": "tiros_arco", "Fouls": "faltas", "Ball Possession": "posesion"}
    filas = []
    for m in muestra.itertuples():
        mias = leer("SELECT * FROM estadisticas_equipo WHERE partido_id = :p", p=m.id).set_index("lado")
        for t in datos.pedir("fixtures/statistics", fixture=m.id).get("response", []):
            lado = "local" if canonico(t["team"]["name"]) == canonico(m.local) else "visita"
            suyas = {claves[s["type"]]: s["value"] for s in t["statistics"] if s["type"] in claves}
            for campo in claves.values():
                v = suyas.get(campo)
                filas.append({"partido": f"{m.temporada} {canonico(m.local)}–{canonico(m.visita)}", "lado": lado, "campo": campo,
                              "espn": mias.at[lado, campo], "api": numero(str(v).rstrip("%")) if v is not None else None})
        time.sleep(6.5)   # el plan gratis acepta 10 por minuto
    d = pd.DataFrame(filas)
    print(f"\n{d['partido'].nunique()} partidos con estadísticas en API-Football, de {len(muestra)} pedidos")
    d["dif"] = (d["espn"] - d["api"]).abs()
    r = d.groupby("campo").agg(con_dato=("dif", "count"), sin_dato_api=("api", lambda s: int(s.isna().sum())),
                               iguales=("dif", lambda s: int((s < 0.51).sum())), a_uno=("dif", lambda s: int((s <= 1).sum())),
                               dif_media=("dif", "mean"), dif_max=("dif", "max"))
    print(r.round(2).to_string())
    print(d[d["dif"] > 2].to_string(index=False))


def actualizar(temporadas: list[int]) -> None:
    fallas = 0
    for t in temporadas:
        enlazar(t)
        fallas += descargar(t)
    if fallas:
        sys.exit(f"Quedaron {fallas} partidos sin estadísticas; se piden de nuevo la próxima vez.")


# ---------------------------------------------------------------- página
def por_equipo(e: pd.DataFrame) -> dict:
    """{equipo: {métrica: [partidos, a favor, en contra] de local + [ídem] de visita}}. `e`: una fila por equipo y partido, con
    partido_id, equipo, lado y METRICAS. Un partido cuenta solo si están los dos valores, el suyo y el del rival."""
    rival = e[["partido_id", "lado", *METRICAS]].assign(lado=e["lado"].map({"local": "visita", "visita": "local"}))
    x = e.merge(rival, on=["partido_id", "lado"], suffixes=("", "_rival"))
    salida: dict[str, dict] = {}
    for equipo, g in x.groupby("equipo"):
        salida[equipo] = {}
        for m in METRICAS:
            salida[equipo][m] = fila = []
            for lado in ("local", "visita"):
                d = g.loc[g["lado"] == lado, [m, f"{m}_rival"]].dropna()
                fila += [len(d), *(None if d.empty else round(float(v), 2) for v in (d[m].mean(), d[f"{m}_rival"].mean()))]
    return salida


def arqueros(j: pd.DataFrame, minimo: int = MIN_ARQUERO) -> list[dict]:
    """Arqueros con `minimo` partidos con dato, del que ataja mayor parte de los tiros al arco al que menos. `j`: una fila por
    arquero y partido, en orden de fecha: jugador_id, jugador, equipo, tapadas, recibidos (sin autogoles) y deducida."""
    filas = []
    for _, g in j.dropna(subset=["tapadas", "recibidos"]).groupby("jugador_id"):
        tapadas, goles = int(g["tapadas"].sum()), int(g["recibidos"].sum())
        if len(g) >= minimo and tapadas + goles:
            filas.append({"jugador": g["jugador"].iloc[-1], "equipo": g["equipo"].iloc[-1], "pj": len(g), "tapadas": tapadas, "goles": goles,
                          "atajado": round(tapadas / (tapadas + goles), 4), "deducidas": int(g.loc[g["deducida"] == 1, "tapadas"].sum())})
    return sorted(filas, key=lambda f: (-f["atajado"], -f["tapadas"], f["jugador"]))


def arbitros(a: pd.DataFrame, minimo: int = MIN_ARBITRO) -> list[dict]:
    """Tarjetas por partido de cada árbitro con `minimo` partidos con dato, del que más amarillas saca al que menos.
    `a`: una fila por partido, con temporada, arbitro, amarillas y rojas de los dos equipos juntos."""
    filas = [{"arbitro": nombre, "pj": len(g), "amarillas": round(float(g["amarillas"].mean()), 2), "rojas": round(float(g["rojas"].mean()), 2),
              "ultimo": int(g["temporada"].max())}
             for nombre, g in a.dropna().groupby("arbitro") if len(g) >= minimo]
    return sorted(filas, key=lambda f: (-f["amarillas"], f["arbitro"]))


def publico_local(p: pd.DataFrame) -> dict:
    """{equipo: [partidos, promedio]} de local. Los partidos sin hinchas (0) y los sin dato no entran."""
    p = p[p["publico"] > 0]
    return {e: [len(g), round(float(g["publico"].mean()))] for e, g in p.groupby("equipo")}


def exportar() -> None:
    """Equipos, arqueros y público del torneo que muestra la página; árbitros, desde 2017. Sin los partidos resueltos por
    secretaría, igual que los goleadores."""
    anio, jugados = vigente(), ", ".join(f"'{x}'" for x in ESTADOS_JUGADOS)
    partidos = leer(f"SELECT id AS partido_id, temporada, fecha, local, visita FROM partidos WHERE estado IN ({jugados}) ORDER BY fecha, id")
    for c in ("local", "visita"):
        partidos[c] = partidos[c].map(canonico)
    e = leer("SELECT * FROM estadisticas_equipo ORDER BY partido_id, lado").merge(partidos, on="partido_id")
    e["equipo"] = e["local"].where(e["lado"] == "local", e["visita"])
    if e.empty:
        sys.exit("La base no tiene estadísticas: mira python src/estadisticas.py")

    j = leer("SELECT * FROM estadisticas_jugador WHERE arquero = 1 ORDER BY partido_id, jugador_id").merge(partidos[partidos["temporada"] == anio], on="partido_id")
    j["equipo"] = j["local"].where(j["lado"] == "local", j["visita"])
    # Un autogol no es un tiro al arco que el arquero pudo atajar. En `goles`, el equipo de un autogol es el que lo recibe a favor.
    propios = leer("SELECT partido_id, equipo AS favorecido FROM goles WHERE autogol = 1")
    propios = propios.assign(favorecido=propios["favorecido"].map(canonico)).groupby(["partido_id", "favorecido"]).size().rename("propios")
    j["favorecido"] = j["visita"].where(j["lado"] == "local", j["local"])
    j = j.join(propios, on=["partido_id", "favorecido"])
    solo = j.groupby(["partido_id", "lado"])["jugador_id"].transform("size") == 1   # si jugaron dos, no se sabe a quién se lo hicieron
    j["recibidos"] = j["recibidos"] - j["propios"].where(solo, 0).fillna(0)
    j = unificar_jugadores(j).assign(orden=pd.to_datetime(j["fecha"], utc=True, format="mixed")).sort_values(["orden", "partido_id", "jugador_id"])

    tarjetas = e.groupby("partido_id").agg(amarillas=("amarillas", lambda x: x.sum(min_count=2)), rojas=("rojas", lambda x: x.sum(min_count=2)))
    a = leer("SELECT partido_id, arbitro, publico FROM arbitro_publico ORDER BY partido_id").merge(partidos, on="partido_id")
    con_tarjetas = a.join(tarjetas, on="partido_id")[["temporada", "arbitro", "amarillas", "rojas"]]
    completos = con_tarjetas.dropna()
    p = a[a["temporada"] == anio]
    sin_hinchas = p[p["publico"] == 0].groupby("local").size()

    datos = {"temporada": anio, "actualizado": pd.Timestamp.now(tz="America/Santiago").strftime("%Y-%m-%d"),
             "min_arquero": MIN_ARQUERO, "min_arbitro": MIN_ARBITRO, "desde": int(partidos["temporada"].min()),
             "liga": {"pj": len(completos), "amarillas": round(float(completos["amarillas"].mean()), 2), "rojas": round(float(completos["rojas"].mean()), 2)},
             "equipos": por_equipo(e[e["temporada"] == anio]), "publico": publico_local(p.rename(columns={"local": "equipo"})),
             "sin_hinchas": {k: int(v) for k, v in sin_hinchas.items()}, "arqueros": arqueros(j), "arbitros": arbitros(con_tarjetas)}
    # Una línea por equipo, arquero o árbitro: se lee en un diff y pesa poco.
    compacto = lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"))
    def bloque(v):
        if isinstance(v, dict) and v and isinstance(next(iter(v.values())), dict):
            return "{\n" + ",\n".join(f"  {compacto(k)}: {compacto(x)}" for k, x in v.items()) + "}"
        return "[\n" + ",\n".join(f"  {compacto(x)}" for x in v) + "]" if isinstance(v, list) and v else compacto(v)
    SALIDA.write_text("// Se genera con: python src/estadisticas.py exportar. Fuentes: ESPN y chile-primera-historica (CC BY-SA 4.0).\n"
                      "window.ESTADISTICAS = {\n" + ",\n".join(f" \"{k}\": {bloque(v)}" for k, v in datos.items()) + "\n};\n", encoding="utf-8")
    print(f"Listo: {SALIDA} (torneo {anio}, {len(datos['equipos'])} equipos, {len(datos['arqueros'])} arqueros, {len(datos['arbitros'])} árbitros)")


if __name__ == "__main__":
    orden, resto = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    try:
        if orden in ("enlazar", "descargar") and resto:
            for t in resto:
                {"enlazar": enlazar, "descargar": descargar}[orden](int(t))
        elif orden == "actualizar" and resto:
            actualizar([int(t) for t in resto])
        elif orden == "previas":
            sys.exit(1 if completar_previas() else 0)
        elif orden == "arbitros":
            importar_arbitros()
        elif orden == "cobertura":
            print(tabla_cobertura().to_string())
        elif orden == "exportar":
            exportar()
        elif orden == "raros":
            print("\n".join(raros()))
        elif orden == "validar":
            validar(int(resto[0]) if resto else 30)
        else:
            print(__doc__)
    except (requests.RequestException, espn.Rechazo) as e:
        espn.error_conexion(e)
