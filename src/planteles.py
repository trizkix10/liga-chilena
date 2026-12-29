"""Planteles de los 16 equipos de la temporada que viene: los de ESPN, con los fichajes de data/fichajes.csv aplicados.

Uso:
    python src/planteles.py descargar     # baja los que tengan más de un día
    python src/planteles.py cobertura     # cuántos jugadores tienen cada dato, por equipo, y los valores raros
    python src/planteles.py comparar      # diferencias con data/fichajes.csv
    python src/planteles.py exportar      # genera web/planteles.js

A los equipos que suben se les completa lo que falte con su plantilla en Wikipedia (CC BY-SA 4.0). Los arreglos hechos
a mano, con su fuente, van en data/planteles.csv. A la página nunca sale la fecha de nacimiento, la estatura ni la
nacionalidad de un menor de 18 o de alguien cuya edad no se sabe: web/planteles.js es público.

Un dato que ESPN no trae queda como NULL ("sin dato"). En el mercado de pases el plantel puede estar desactualizado:
ESPN muestra el de la temporada que terminó y tarda en mover a los jugadores.
"""
import csv
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

import espn
import fichajes
from db import leer, reemplazar
from nombres import NOMBRES_JUGADORES, canonico, clave_jugador, persona
from primera_b import URL_WIKI, limpiar
from torneo import ANTERIOR, TEMPORADA, equipos_torneo

RAIZ = Path(__file__).resolve().parent.parent
CORRECCIONES = RAIZ / "data" / "planteles.csv"
SALIDA = RAIZ / "web" / "planteles.js"

URL = "https://site.api.espn.com/apis/site/v2/sports/soccer/{liga}/teams"
# Se busca primero en Primera. Los que subieron de la B no están ahí (o quedó el plantel del año en que bajaron), pero
# sí en la Copa Chile, que jugaron este año.
LIGAS = {"chi.1": "Primera División", "chi.copa_chi": "Copa Chile"}
PUESTOS = {"G": "Arquero", "D": "Defensa", "M": "Medio", "F": "Delantero"}
PAISES = {
    "Argentina": "Argentina", "Bolivia": "Bolivia", "Brazil": "Brasil", "Cape Verde Islands": "Cabo Verde",
    "Chile": "Chile", "Colombia": "Colombia", "Costa Rica": "Costa Rica", "Cuba": "Cuba",
    "Dominican Republic": "República Dominicana", "Ecuador": "Ecuador", "France": "Francia", "Germany": "Alemania",
    "Haiti": "Haití", "Honduras": "Honduras", "Italy": "Italia", "Malaysia": "Malasia", "Mexico": "México",
    "Palestine": "Palestina", "Panama": "Panamá", "Paraguay": "Paraguay", "Peru": "Perú", "Portugal": "Portugal",
    "Spain": "España", "Sweden": "Suecia", "Switzerland": "Suiza", "United States": "Estados Unidos",
    "USA": "Estados Unidos", "Uruguay": "Uruguay", "Venezuela": "Venezuela",
}
VIGENCIA = timedelta(days=1)
MINIMO = 11   # con menos jugadores la respuesta llegó cortada: ni siquiera alcanza para un equipo
# Página de Wikipedia de los equipos que suben. Al cambiar de torneo hay que agregar los nuevos.
PAGINAS = {"Cobreloa": "Club de Deportes Cobreloa", "San Luis": "San Luis de Quillota"}
PUESTOS_WIKI = {"POR": "Arquero", "DEF": "Defensa", "MED": "Medio", "DEL": "Delantero"}
PAISES_WIKI = {"CHI": "Chile", "CHILE": "Chile", "ARG": "Argentina", "URU": "Uruguay", "MEX": "México", "PAR": "Paraguay",
               "COL": "Colombia", "VEN": "Venezuela", "BRA": "Brasil", "PER": "Perú", "ECU": "Ecuador", "BOL": "Bolivia"}


def pedir(liga: str, resto: str = "") -> dict:
    r = espn.SESION.get(URL.format(liga=liga) + resto, params={"limit": 100}, timeout=30)
    espn.comprobar(r)
    return r.json()


def ids_equipos(liga: str) -> dict[str, str]:
    """Nombre unificado -> id de ESPN de los equipos de una liga."""
    return {canonico(t["team"]["displayName"]): t["team"]["id"]
            for t in pedir(liga)["sports"][0]["leagues"][0]["teams"]}


def pais(nombre: str | None) -> str | None:
    if nombre and nombre not in PAISES:
        print(f"  ⚠️  País sin traducir: '{nombre}'. Agrégalo a PAISES en src/planteles.py.", file=sys.stderr)
    return PAISES.get(nombre, nombre) or None


def a_filas(equipo: str, datos: dict, competencia: str, descargado: str) -> list[dict]:
    filas = {}
    for a in datos.get("athletes", []):
        numero = str(a.get("jersey") or "")
        filas[a["id"]] = {
            "equipo": equipo, "jugador_id": a["id"], "jugador": a["displayName"],
            "numero": int(numero) if numero.isdigit() else None,
            "puesto": PUESTOS.get(a.get("position", {}).get("abbreviation")),
            "nacimiento": (a.get("dateOfBirth") or "")[:10] or None,
            "estatura": round(a["height"] * 0.0254, 2) if a.get("height") else None,   # ESPN la da en pulgadas
            "nacionalidad": pais(a.get("citizenship")),
            "competencia": competencia, "descargado": descargado,
        }
    return list(filas.values())


def descargar() -> int:
    """Reemplaza el plantel de cada equipo. Si ESPN no responde o lo trae vacío o cortado, deja el anterior. Devuelve los que faltaron."""
    ahora = datetime.now(timezone.utc)
    ultima = leer("SELECT equipo, MAX(descargado) AS d FROM planteles GROUP BY equipo").set_index("equipo")["d"]
    equipos = [e for e in equipos_torneo() if e not in ultima or ahora - datetime.fromisoformat(ultima[e]) > VIGENCIA]
    if not equipos:
        print("Planteles: todos tienen menos de un día")
        return 0
    en_curso = set(leer("SELECT DISTINCT local FROM partidos WHERE temporada = (SELECT MAX(temporada) FROM partidos)")["local"].map(canonico))
    ids = {liga: ids_equipos(liga) for liga in LIGAS}
    sin_plantel = []
    for e in equipos:
        filas = []
        # Un equipo que no juega este año en Primera puede tener ahí un plantel antiguo: para él, solo la Copa Chile.
        for liga in LIGAS if e in en_curso else ["chi.copa_chi"]:
            if e in ids[liga]:
                try:
                    filas = a_filas(e, pedir(liga, f"/{ids[liga][e]}/roster"), LIGAS[liga], ahora.isoformat(timespec="seconds"))
                except (requests.RequestException, KeyError, TypeError, ValueError) as error:
                    print(f"  ⚠️  {e}: {type(error).__name__}")
                time.sleep(0.3)
            if len(filas) >= MINIMO:
                break
            if filas:
                print(f"  ⚠️  {e}: ESPN trajo solo {len(filas)} jugadores")
            filas = []
        if filas:
            reemplazar("planteles", filas, equipo=e)
        else:
            print(f"  ⚠️  {e}: ESPN no trae su plantel; queda el anterior, si había")
            sin_plantel.append(e)
    suben = [e for e in equipos if e in PAGINAS and e not in en_curso]
    if suben:
        try:
            sin_wiki = descargar_wiki(suben, ahora)
        except (requests.RequestException, KeyError, ValueError) as error:
            print(f"  ⚠️  Wikipedia: {type(error).__name__}")
            sin_wiki = suben
        for e in sin_wiki:
            print(f"  ⚠️  {e}: no pude leer su plantilla en Wikipedia; queda la anterior, si había")
        sin_plantel += [e for e in sin_wiki if e not in sin_plantel]
    print(f"Planteles: {len(equipos) - len(sin_plantel)} de {len(equipos)} equipos actualizados")
    return len(sin_plantel)


def leer_wiki(texto: str) -> list[dict]:
    """La última "Plantilla AAAA" de la página de un equipo. Lo que no trae o no se entiende queda en None."""
    secciones = re.findall(r"==+ *Plantilla (\d{4}) *==+(.*?)\{\{Equipo de fútbol fin", texto, re.S)
    if not secciones:
        return []
    filas = {}
    for linea in re.findall(r"\{\{Jugador de fútbol([^\n]*)", max(secciones)[1]):
        campo = lambda n: (re.search(r"\|\s*(?:" + n + r")\s*=\s*((?:\[\[[^\]]*\]\]|\{\{[^}]*\}\}|[^|}])*)", linea) or ["", ""])[1].strip()
        nombre = limpiar(campo("name|nombre")).strip()
        nacimiento = None
        if m := re.search(r"\{\{edad\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)", linea):
            try:
                nacimiento = datetime(int(m[3]), int(m[2]), int(m[1])).strftime("%Y-%m-%d")
            except ValueError:   # una fecha imposible, como "33 de marzo"
                pass
        if nombre:
            filas[nombre] = {"jugador": nombre, "numero": int(campo("no")) if campo("no").isdigit() else None,
                             "puesto": PUESTOS_WIKI.get(campo("pos").upper()), "nacimiento": nacimiento,
                             "nacionalidad": PAISES_WIKI.get(campo("nat|nac").upper())}
    return list(filas.values())


def descargar_wiki(equipos: list[str], ahora: datetime) -> list[str]:
    """Reemplaza la plantilla de Wikipedia de cada equipo. Devuelve los que no se pudieron leer: conservan la anterior."""
    r = requests.get(URL_WIKI, timeout=60, headers={"User-Agent": "descarga-datos-futbol/1.0 (python-requests)"}, params={
        "action": "query", "format": "json", "prop": "revisions", "rvprop": "ids|content", "rvslots": "main", "redirects": 1,
        "titles": "|".join(PAGINAS[e] for e in equipos)})
    r.raise_for_status()
    paginas = {p["title"]: p["revisions"][0] for p in r.json()["query"]["pages"].values() if "revisions" in p}
    sin_plantilla = []
    for e in equipos:
        pagina = paginas.get(PAGINAS[e])
        filas = leer_wiki(pagina["slots"]["main"]["*"]) if pagina else []
        if filas:
            reemplazar("plantillas_wiki", [f | {"equipo": e, "revision": pagina["revid"], "descargado": ahora.isoformat(timespec="seconds")}
                                           for f in filas], equipo=e)
        else:
            sin_plantilla.append(e)
    return sin_plantilla


def edad(nacimiento: str, hoy: datetime) -> int:
    n = datetime.fromisoformat(nacimiento)
    return hoy.year - n.year - ((hoy.month, hoy.day) < (n.month, n.day))


def cobertura() -> None:
    p = leer("SELECT * FROM planteles")
    t = p.groupby("equipo").agg(jugadores=("jugador", "size"), numero=("numero", "count"), puesto=("puesto", "count"),
                                nacimiento=("nacimiento", "count"), estatura=("estatura", "count"),
                                nacionalidad=("nacionalidad", "count"), competencia=("competencia", "first"),
                                descargado=("descargado", "first"))
    print(t.to_string())
    print("Total:", t.select_dtypes("number").sum().to_dict())
    hoy = datetime.now()
    p["edad"] = [edad(n, hoy) if isinstance(n, str) else None for n in p["nacimiento"]]
    print("\nMenores de 18:", int((p["edad"] < 18).sum()))
    raro = {"estatura bajo 1,62 m o sobre 1,98 m": (p["estatura"] < 1.62) | (p["estatura"] > 1.98),
            "menos de 16 años o más de 40": (p["edad"] < 16) | (p["edad"] > 40),
            "sin puesto": p["puesto"].isna(),
            "número repetido en el equipo": p["numero"].notna() & p.duplicated(["equipo", "numero"], keep=False),
            "en dos planteles": p.duplicated("jugador_id", keep=False)}
    for regla, cumple in raro.items():
        x = p[cumple].sort_values(["equipo", "numero"])
        print(f"{regla}: {len(x)}")
        for f in x.itertuples():
            print(f"    {f.equipo}: {f.jugador}, n.º {f.numero:.0f}, nacimiento {f.nacimiento}, estatura {f.estatura}")


def buscar(nombre: str, plantel: pd.DataFrame) -> pd.DataFrame:
    """Jugadores del plantel que pueden ser `nombre`: mismas palabras, sin importar segundos nombres ni apellidos de más."""
    k = set(clave_jugador(nombre).split())
    otros = plantel["jugador"].map(lambda n: set(clave_jugador(n).split()))
    return plantel[[len(k & o) >= 2 and (k <= o or o <= k) for o in otros]]


def comparar() -> pd.DataFrame:
    """Cada movimiento de data/fichajes.csv contra los planteles de ESPN."""
    p = leer("SELECT * FROM planteles")
    p["jugador"] = [NOMBRES_JUGADORES.get(i, n) for i, n in zip(p["jugador_id"], p["jugador"])]
    equipos, filas = set(p["equipo"]), []
    for m in fichajes.leer_csv(fichajes.FICHAJES):
        sale, llega = m["sale_de"], m["llega_a"]
        otro = fichajes.OTRO_NOMBRE.get((sale, clave_jugador(m["jugador"])))
        donde = set((p[p["jugador_id"] == otro] if otro else buscar(m["jugador"], p))["equipo"])
        filas.append({"jugador": m["jugador"], "tipo": m["tipo"], "estado": m["estado"], "sale_de": sale, "llega_a": llega,
                      "sigue_en_anterior": sale in donde if sale in equipos else None,
                      "ya_en_nuevo": llega in donde if llega in equipos else None,
                      "espn_lo_tiene_en": ", ".join(sorted(donde)) or "ninguno"})
    return pd.DataFrame(filas)


# ---------------------------------------------------------------- página
def leer_correcciones(ruta: Path = CORRECCIONES) -> dict[tuple[str, str], dict]:
    """{(equipo, id de ESPN): arreglo}. `campo` es "numero" (el que confirma la planilla de un partido, para cuando ESPN
    le da el mismo a dos), "quitar" (no es de ese equipo) u "homonimo" (ESPN junta a dos personas en un id, ver
    nombres.DOS_PERSONAS: sus datos personales no se usan, porque no se sabe de cuál son; `valor` es su puesto)."""
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        return {(c["equipo"], c["jugador_id"]): c for c in csv.DictReader(f)}


def _uno(nombre: str, jugadores: list[dict]) -> dict | None:
    """El jugador que se llama así, si hay uno solo."""
    if not jugadores:
        return None
    t = buscar(nombre, pd.DataFrame({"jugador": [j["jugador"] for j in jugadores]}))
    return jugadores[t.index[0]] if len(t) == 1 else None


NUEVA_FILA = {"wiki": False, "llega": None, "sale": False, "falta": False}


def armar_plantel(equipo: str, espn_: dict[str, list[dict]], wiki: list[dict], movimientos: list[dict],
                  correcciones: dict, temporada: pd.DataFrame, en_primera: bool) -> tuple[list[dict], list[str]]:
    """El plantel de `equipo` con los fichajes aplicados, y los avisos de lo que no calzó. `espn_`: {equipo: filas de ESPN}.

    El que se fue (oficial) no aparece; si falta confirmarlo, aparece con `sale`. `llega`: "nuevo" o "vuelve" (de un
    préstamo). `primero`: jugó en Primera el año anterior o es refuerzo; en un equipo que sube, también quien está en su
    plantilla de Wikipedia, porque de la Primera B no hay partidos por jugador."""
    avisos, jugadores = [], []
    for f in espn_.get(equipo, []):
        arreglo = correcciones.get((equipo, f["jugador_id"]))
        if arreglo and arreglo["campo"] == "quitar":
            continue
        jugadores.append(f | {"jugador": NOMBRES_JUGADORES.get(f["jugador_id"], f["jugador"])} | NUEVA_FILA)
    for (e, id), arreglo in correcciones.items():
        if e == equipo and arreglo["campo"] == "homonimo":
            j = next((j for j in jugadores if j["jugador_id"] == id), None)
            if j is None:
                jugadores.append(j := {"jugador": arreglo["jugador"], "jugador_id": id, "numero": None, "puesto": arreglo["valor"]} | NUEVA_FILA)
            propio = persona(id, equipo)   # si sus partidos siguen con el id de ESPN, se busca con ese
            j.update(nacimiento=None, estatura=None, nacionalidad=None, puesto=arreglo["valor"] or j["puesto"],
                     jugador_id=propio if (temporada["jugador_id"] == propio).any() else id)

    for w in wiki:
        j = _uno(w["jugador"], jugadores)
        if j is None:
            jugadores.append(w | {"jugador_id": None, "estatura": None} | NUEVA_FILA | {"wiki": True})
            continue
        j["wiki"] = True
        if j["nacimiento"] and w["nacimiento"] and j["nacimiento"] != w["nacimiento"]:
            j["nacimiento"] = None   # las dos fuentes no coinciden: no se sabe
            j["dudoso"] = True
        for c in ("numero", "puesto", "nacimiento", "nacionalidad"):
            if j[c] is None and not (c == "nacimiento" and j.get("dudoso")):
                j[c] = w[c]

    # Un número repetido es de quien lo confirme la planilla; si no, de nadie.
    veces = Counter(j["numero"] for j in jugadores)
    for j in jugadores:
        if j["numero"] is not None and veces[j["numero"]] > 1:
            arreglo = correcciones.get((equipo, j["jugador_id"]))
            j["numero"] = int(arreglo["valor"]) if arreglo and arreglo["campo"] == "numero" else None

    for m in (m for m in movimientos if m["sale_de"] == equipo):
        otro = fichajes.OTRO_NOMBRE.get((equipo, clave_jugador(m["jugador"])))
        j = next((x for x in jugadores if x["jugador_id"] == otro), None) if otro else _uno(m["jugador"], jugadores)
        if j is None:
            avisos.append(f"{equipo}: {m['jugador']} ({m['estado']}) no está en el plantel de ESPN")
        elif m["estado"] == "oficial":
            jugadores.remove(j)
        else:
            j["sale"] = True

    for m in (m for m in movimientos if m["llega_a"] == equipo):
        j = _uno(m["jugador"], jugadores)
        if j is None:
            origen = _uno(m["jugador"], [x | {"jugador": NOMBRES_JUGADORES.get(x["jugador_id"], x["jugador"])} for x in espn_.get(m["sale_de"], [])]) or {}
            j = {"jugador": m["jugador"], "jugador_id": origen.get("jugador_id"), "numero": None, "puesto": m["puesto"] or origen.get("puesto"),
                 "nacimiento": origen.get("nacimiento"), "estatura": origen.get("estatura"), "nacionalidad": origen.get("nacionalidad")} | NUEVA_FILA
            jugadores.append(j)
        j["llega"], j["falta"] = "vuelve" if m["tipo"] == "retorno" else "nuevo", m["estado"] != "oficial"
        quien, duda = fichajes.buscar_jugador(m, temporada)
        j["jugador_id"] = j["jugador_id"] or quien
        j["duda"] = duda and quien is None

    for j in jugadores:
        suyo = temporada[temporada["jugador_id"] == j["jugador_id"]]
        j["pj"], j["goles"] = (int(suyo["pj"].sum()), int(suyo["goles"].sum())) if len(suyo) else (None, None)
        j["primero"] = len(suyo) > 0 or j["llega"] == "nuevo" or (not en_primera and j["wiki"])
    return jugadores, avisos


def fila_publica(j: dict, hoy: datetime) -> list:
    """Lo que sale a la página, en el orden de COLUMNAS. Sin fecha de nacimiento, estatura ni nacionalidad si es menor o
    si no se sabe su edad. `edad`: la fecha de nacimiento de un adulto, la edad de un menor o None."""
    anios = edad(j["nacimiento"], hoy) if j["nacimiento"] else None
    adulto = anios is not None and anios >= 18
    marcas = "".join(letra for letra, si in (("n", j["llega"] == "nuevo"), ("v", j["llega"] == "vuelve"), ("c", j["falta"]), ("s", j["sale"]),
                                             ("d", j.get("duda")), ("p", j["primero"])) if si)
    return [j["jugador"], j["puesto"], j["numero"], j["nacimiento"] if adulto else anios, j["estatura"] if adulto else None,
            j["nacionalidad"] if adulto else None, j["pj"], j["goles"], marcas]


COLUMNAS = ["jugador", "puesto", "numero", "edad", "estatura", "nacionalidad", "pj", "goles", "marcas"]


def _por_equipo(t: pd.DataFrame) -> dict[str, list[dict]]:
    """{equipo: filas}, con None en lo que falta y el número entero."""
    filas = {}
    for f in t.to_dict("records"):
        f = {c: None if pd.isna(v) else v for c, v in f.items()}
        filas.setdefault(f["equipo"], []).append(f | {"numero": None if f["numero"] is None else int(f["numero"])})
    return filas


def exportar() -> None:
    movimientos, _, equipos = fichajes.cargar(con_red=False)
    p, w = leer("SELECT * FROM planteles ORDER BY equipo, jugador_id"), leer("SELECT * FROM plantillas_wiki ORDER BY equipo, jugador")
    if p.empty:
        sys.exit("La base no tiene planteles: python src/planteles.py descargar")
    por_equipo, wiki = _por_equipo(p), _por_equipo(w)
    temporada, correcciones, hoy = fichajes.por_temporada(ANTERIOR), leer_correcciones(), datetime.now()
    en_primera = set(leer("SELECT DISTINCT local FROM partidos WHERE temporada = :t", t=ANTERIOR)["local"].map(canonico))
    salida, faltan = {}, []
    for e in equipos:
        if e not in por_equipo:
            print(f"⚠️  {e}: sin plantel")
            continue
        suya = wiki.get(e, [])
        jugadores, avisos = armar_plantel(e, por_equipo, suya, movimientos, correcciones, temporada, e in en_primera)
        faltan += avisos
        jugadores.sort(key=lambda j: (-(j["pj"] or 0), j["numero"] or 999, clave_jugador(j["jugador"])))
        # La estatura se cuenta sobre los adultos: a los demás no se les muestra.
        filas = [fila_publica(j, hoy) for j in jugadores]
        adultos = [f for f in filas if isinstance(f[3], str)]
        con_estatura = sum(f[4] is not None for f in adultos) * 2 >= len(adultos)
        if not con_estatura:
            for f in filas:
                f[4] = None
        salida[e] = {"actualizado": pd.Timestamp(por_equipo[e][0]["descargado"]).tz_convert("America/Santiago").strftime("%Y-%m-%d"),
                     "primera": e in en_primera, "estatura": con_estatura,
                     "wiki": f"https://es.wikipedia.org/w/index.php?oldid={suya[0]['revision']}" if suya else None, "jugadores": filas}
    lineas = ",\n".join(
        f" {json.dumps(e, ensure_ascii=False)}: {{\n  \"actualizado\": \"{d['actualizado']}\",\n  \"primera\": {json.dumps(d['primera'])}, "
        f"\"estatura\": {json.dumps(d['estatura'])}, \"wiki\": {json.dumps(d['wiki'])},\n  \"jugadores\": [\n"
        + ",\n".join(json.dumps(f, ensure_ascii=False, separators=(",", ":")) for f in d["jugadores"]) + "]}" for e, d in salida.items())
    SALIDA.write_text("// Se genera con: python src/planteles.py exportar. Datos de ESPN, data/fichajes.csv y Wikipedia (CC BY-SA 4.0).\n"
                      f"window.PLANTELES = {{\"temporada\": {TEMPORADA}, \"anio\": {ANTERIOR}, \"columnas\": {json.dumps(COLUMNAS)}, \"equipos\": {{\n{lineas}}}}};\n",
                      encoding="utf-8")
    n = sum(len(d["jugadores"]) for d in salida.values())
    print(f"Listo: {SALIDA}. {n} jugadores de {len(salida)} equipos.")
    for a in faltan:
        print(f"⚠️  {a}")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["descargar"]:
            sys.exit(1 if descargar() else 0)
        elif sys.argv[1:] == ["cobertura"]:
            cobertura()
        elif sys.argv[1:] == ["comparar"]:
            t = comparar()
            print(t.to_string(index=False))
            sale, llega = t[t["sigue_en_anterior"].notna()], t[t["ya_en_nuevo"].notna()]
            print(f"\nSalen de uno de los 16: {len(sale)}; ESPN todavía los tiene ahí: {int(sale['sigue_en_anterior'].sum())}")
            print(f"Llegan a uno de los 16: {len(llega)}; ESPN ya los tiene ahí: {int(llega['ya_en_nuevo'].sum())}")
        elif sys.argv[1:] == ["exportar"]:
            exportar()
        else:
            print(__doc__)
    except (requests.RequestException, espn.Rechazo) as e:
        espn.error_conexion(e)
