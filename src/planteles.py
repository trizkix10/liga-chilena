"""Planteles de los 16 equipos de la temporada que viene, según ESPN.

Uso:
    python src/planteles.py descargar     # baja los que tengan más de un día
    python src/planteles.py cobertura     # cuántos jugadores tienen cada dato, por equipo, y los valores raros
    python src/planteles.py comparar      # diferencias con data/fichajes.csv

Un dato que ESPN no trae queda como NULL ("sin dato"). En el mercado de pases el plantel puede estar desactualizado:
ESPN muestra el de la temporada que terminó y tarda en mover a los jugadores.
"""
import sys
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

import espn
from db import leer, reemplazar
from nombres import canonico, clave_jugador
from torneo import equipos_torneo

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


def pedir(liga: str, resto: str = "") -> dict:
    r = espn.SESION.get(URL.format(liga=liga) + resto, params={"limit": 100}, timeout=30)
    r.raise_for_status()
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
    """Reemplaza el plantel de cada equipo. Si ESPN no responde o lo trae vacío, deja el anterior. Devuelve los que faltaron."""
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
            if filas:
                break
        if filas:
            reemplazar("planteles", filas, equipo=e)
        else:
            sin_plantel.append(e)
    print(f"Planteles: {len(equipos) - len(sin_plantel)} de {len(equipos)} equipos actualizados")
    for e in sin_plantel:
        print(f"  ⚠️  {e}: ESPN no trae su plantel; queda el anterior, si había")
    return len(sin_plantel)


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
    import fichajes
    p = leer("SELECT * FROM planteles")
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
        else:
            print(__doc__)
    except requests.RequestException as e:
        espn.error_conexion(e)
