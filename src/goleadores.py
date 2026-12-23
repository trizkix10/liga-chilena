"""Goleadores: tabla de la temporada, rachas y probabilidad de que cada jugador marque.

Modelo (no cambia el modelo de partidos; usa su λ):
    goles esperados del jugador = λ del equipo (Dixon-Coles) × parte × p_juega
    parte   = (G + ALFA · prior) / (GT + ALFA)
        G      goles del jugador para ese equipo, sin autogoles (los de penal sí cuentan),
               ponderados por antigüedad con la misma vida media del modelo (365 días)
        GT     goles del equipo en los partidos que jugó el jugador, con el mismo peso
        prior  parte típica de un jugador de su puesto (arquero, defensa, medio, delantero o suplente)
        ALFA   cuánto pesa el prior: con 1 o 2 goles la parte queda cerca de la de su puesto
    p_juega = probabilidad de jugar el partido según cuántos de los últimos 5 de su equipo jugó (P_JUEGA).
              Si no jugó ninguno de los últimos 5, su probabilidad baja a P_JUEGA[0] y no aparece en las listas.
    P(marcar) = 1 − exp(−goles esperados)

ALFA y P_JUEGA se midieron en la segunda mitad de 2025 (`evaluar` los vuelve a calcular y los muestra);
la evaluación es en 2026, sin datos del futuro.

Uso:
    python src/goleadores.py tabla [2026]
    python src/goleadores.py probables "Colo-Colo" "U. de Chile"
    python src/goleadores.py evaluar
"""
import sys

import numpy as np
import pandas as pd

from db import leer
from modelo import ESTADOS_JUGADOS, VIDA_MEDIA_DIAS, buscar_equipo, cargar_partidos, modelo_torneo, modelo_vigente
from nombres import canonico, unificar_jugadores

ALFA = 20.0                 # medido con `evaluar` (log loss mínimo en la segunda mitad de 2025)
P_JUEGA = {0: 0.08, 1: 0.30, 2: 0.49, 3: 0.63, 4: 0.74, 5: 0.84}   # ídem: P(juega | jugó n de los últimos 5)
ULTIMOS = 5                 # partidos del equipo que se miran para la racha y para p_juega
PLANTEL_DIAS = 365          # un jugador sigue en el plantel si jugó por el equipo en este plazo
DURACION = pd.Timedelta(minutes=115)   # lo que dura un partido con entretiempo y descuentos
MOSTRAR = 5                 # jugadores por equipo que se exportan a la página
NOTA = "No considera alineaciones, lesiones ni suspensiones."

# Separar a los dos Matías Sepúlveda (nombres.DOS_PERSONAS) cambia el puesto típico y mueve en 1 punto 11 cruces de la
# página. Mientras no se apruebe ese cambio, este modelo los sigue contando como uno.
SIN_SEPARAR = frozenset({("179904", "Cobresal")})

PUESTOS = {
    "G": "Arquero",
    "CD": "Defensa", "CB": "Defensa", "LB": "Defensa", "RB": "Defensa", "D": "Defensa", "LWB": "Defensa", "RWB": "Defensa", "SW": "Defensa",
    "DM": "Medio", "CM": "Medio", "LM": "Medio", "RM": "Medio", "AM": "Medio", "M": "Medio",
    "F": "Delantero", "CF": "Delantero", "ST": "Delantero", "LW": "Delantero", "RW": "Delantero", "LF": "Delantero", "RF": "Delantero", "W": "Delantero",
}


def puesto(abreviatura: str | None) -> str | None:
    """'CD-L' -> 'Defensa'; 'SUB' o desconocido -> None."""
    return PUESTOS.get((abreviatura or "").split("-")[0])


# ---------------------------------------------------------------- datos
def cargar_detalle() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Devuelve (apariciones, partidos_equipo) de los partidos con detalle de ESPN.

    apariciones: una fila por jugador y partido jugado, con sus goles (sin autogoles), penales y
                 los goles de su equipo en ese partido (gt, autogoles a favor incluidos).
    partidos_equipo: una fila por equipo y partido (para rachas y para "los últimos 5")."""
    # Solo partidos jugados: los resueltos por secretaría (AWD, WO) no cuentan como partido jugado.
    estados = ", ".join(f"'{e}'" for e in ESTADOS_JUGADOS)
    partidos = leer(
        "SELECT p.id AS partido_id, p.temporada, p.fecha, p.local, p.visita "
        f"FROM partidos p JOIN detalle_partidos d ON d.partido_id = p.id WHERE p.estado IN ({estados}) ORDER BY p.id"
    )
    partidos["fecha"] = pd.to_datetime(partidos["fecha"], utc=True, format="mixed")
    for c in ("local", "visita"):
        partidos[c] = partidos[c].map(canonico)
    goles = leer("SELECT partido_id, jugador_id, jugador, equipo, penal, autogol FROM goles ORDER BY partido_id, orden")
    apar = leer("SELECT partido_id, jugador_id, jugador, equipo, posicion, titular FROM apariciones ORDER BY partido_id, jugador_id")
    goles["equipo"] = goles["equipo"].map(canonico)
    apar["equipo"] = apar["equipo"].map(canonico)
    goles, apar = (t[t["partido_id"].isin(partidos["partido_id"])].reset_index(drop=True) for t in (goles, apar))

    eqp = pd.concat([
        partidos.rename(columns={"local": "equipo", "visita": "rival"}).assign(es_local=True),
        partidos.rename(columns={"visita": "equipo", "local": "rival"}).assign(es_local=False),
    ])[["partido_id", "temporada", "fecha", "equipo", "rival", "es_local"]]
    gt = goles.groupby(["partido_id", "equipo"]).size().rename("gt")
    eqp = eqp.join(gt, on=["partido_id", "equipo"]).fillna({"gt": 0}).sort_values(["fecha", "partido_id", "equipo"]).reset_index(drop=True)

    # Nombres unificados con apariciones y goles juntos (los autogoles no: su equipo es el rival).
    propios = goles[goles["autogol"] == 0].reset_index(drop=True)
    juntos = pd.concat([apar, propios], ignore_index=True)[["partido_id", "jugador_id", "jugador", "equipo"]]
    juntos["temporada"] = juntos["partido_id"].map(partidos.set_index("partido_id")["temporada"])
    juntos = unificar_jugadores(juntos, SIN_SEPARAR)
    apar[["jugador_id", "jugador"]] = juntos.iloc[:len(apar)][["jugador_id", "jugador"]].to_numpy()
    propios[["jugador_id", "jugador"]] = juntos.iloc[len(apar):][["jugador_id", "jugador"]].to_numpy()

    por_jugador = propios.groupby(["partido_id", "jugador_id", "equipo"]).agg(
        goles=("penal", "size"), penales=("penal", "sum"), nombre=("jugador", "first"))
    # Un goleador que no figura en la planilla (error de ESPN) igual cuenta como que jugó.
    faltan = por_jugador.index.difference(apar.set_index(["partido_id", "jugador_id", "equipo"]).index)
    if len(faltan):
        extra = por_jugador.loc[faltan].reset_index()
        apar = pd.concat([apar, pd.DataFrame({
            "partido_id": extra["partido_id"], "jugador_id": extra["jugador_id"], "jugador": extra["nombre"],
            "equipo": extra["equipo"], "posicion": None, "titular": 0})], ignore_index=True)

    apar = apar.join(por_jugador[["goles", "penales"]], on=["partido_id", "jugador_id", "equipo"])
    apar[["goles", "penales"]] = apar[["goles", "penales"]].fillna(0).astype(int)
    apar = apar.merge(eqp[["partido_id", "equipo", "temporada", "fecha", "gt"]], on=["partido_id", "equipo"])
    return apar.sort_values(["fecha", "partido_id", "jugador_id"]).reset_index(drop=True), eqp


# ---------------------------------------------------------------- tabla y rachas
def tabla_goleadores(apar: pd.DataFrame, eqp: pd.DataFrame, temporada: int) -> pd.DataFrame:
    """Goles, penales y partidos de la temporada, más la racha: goles en los últimos 5 partidos de su
    equipo y partidos seguidos marcando (contando hacia atrás desde el último partido del equipo)."""
    a = apar[apar["temporada"] == temporada]
    if a.empty:
        return pd.DataFrame(columns=["jugador_id", "jugador", "equipo", "goles", "penales", "pj", "ult5", "seguidos"])
    ultimo = a.sort_values("fecha").groupby("jugador_id").tail(1).set_index("jugador_id")
    t = a.groupby("jugador_id").agg(goles=("goles", "sum"), penales=("penales", "sum"), pj=("partido_id", "size"))
    t["jugador"] = ultimo["jugador"]
    t["equipo"] = ultimo["equipo"]
    t = t[t["goles"] > 0]

    goles_en = a.set_index(["jugador_id", "partido_id"])["goles"]
    partidos_de = {e: g.sort_values("fecha")["partido_id"].tolist()
                   for e, g in eqp[eqp["temporada"] == temporada].groupby("equipo")}
    ult5, seguidos = [], []
    for j, fila in t.iterrows():
        marcados = [int(goles_en.get((j, p), 0)) for p in partidos_de.get(fila["equipo"], [])]
        ult5.append(sum(marcados[-ULTIMOS:]))
        racha = 0
        for g in reversed(marcados):
            if g == 0:
                break
            racha += 1
        seguidos.append(racha)
    t["ult5"], t["seguidos"] = ult5, seguidos
    t = t.reset_index().sort_values(["goles", "penales", "pj", "jugador", "jugador_id"], ascending=[False, True, True, True, True])
    return t[["jugador_id", "jugador", "equipo", "goles", "penales", "pj", "ult5", "seguidos"]].reset_index(drop=True)


# ---------------------------------------------------------------- modelo
class Goleadores:
    """Calcula, para una fecha `hasta`, los rasgos de cada jugador con los partidos ya terminados en esa fecha."""

    def __init__(self, apar: pd.DataFrame, eqp: pd.DataFrame, vida_media_dias: float = VIDA_MEDIA_DIAS):
        self.apar, self.eqp, self.vida = apar, eqp, vida_media_dias

    def ajustar(self, hasta: pd.Timestamp) -> "Goleadores":
        h = self.apar[self.apar["fecha"] < hasta - DURACION]
        w = 0.5 ** ((hasta - h["fecha"]).dt.total_seconds().to_numpy() / 86400 / self.vida)
        h = h.assign(w=w, wg=w * h["goles"], wgt=w * h["gt"])

        # Puesto: el más frecuente cuando fue titular; si nunca fue titular, "Suplente".
        tit = h[h["titular"] == 1].assign(p=lambda d: d["posicion"].map(puesto)).dropna(subset=["p"])
        grupo = tit.groupby("jugador_id")["p"].agg(lambda s: s.value_counts().index[0])

        j = h.groupby(["jugador_id", "equipo"]).agg(
            jugador=("jugador", "last"), G=("wg", "sum"), GT=("wgt", "sum"), ultima=("fecha", "max"))
        j = j.reset_index()
        j["grupo"] = j["jugador_id"].map(grupo).fillna("Suplente")
        j = j[(hasta - j["ultima"]).dt.days <= PLANTEL_DIAS]

        # Prior: parte de los goles del equipo que hace un jugador típico de cada puesto (con todos los equipos).
        hp = h.assign(grupo=h["jugador_id"].map(grupo).fillna("Suplente")).groupby("grupo")[["wg", "wgt"]].sum()
        self.prior = (hp["wg"] / hp["wgt"].where(hp["wgt"] > 0)).fillna(0)
        j["prior"] = j["grupo"].map(self.prior).fillna(0)

        # Cuántos de los últimos 5 partidos de su equipo jugó.
        previos = self.eqp[self.eqp["fecha"] < hasta - DURACION]
        ult = previos.groupby("equipo").tail(ULTIMOS)[["partido_id", "equipo"]]
        jugo = h.merge(ult, on=["partido_id", "equipo"]).groupby(["jugador_id", "equipo"]).size().rename("n5")
        j = j.join(jugo, on=["jugador_id", "equipo"]).fillna({"n5": 0})
        j["n5"] = j["n5"].astype(int)
        self.jugadores = j.reset_index(drop=True)
        return self

    def tasas(self, alfa: float = ALFA, p_juega: dict[int, float] | None = P_JUEGA) -> pd.Series:
        """Goles esperados del jugador por cada gol esperado de su equipo (parte × p_juega)."""
        j = self.jugadores
        parte = (j["G"] + alfa * j["prior"]) / (j["GT"] + alfa)
        if p_juega is not None:
            parte = parte * j["n5"].map(p_juega)
        return parte

    def probables(self, equipo: str, lam: float, n: int = 3) -> pd.DataFrame:
        """Los n jugadores del equipo con más probabilidad de marcar en un partido con λ = lam.
        Quedan fuera los que no jugaron ninguno de los últimos 5 partidos del equipo."""
        j = self.jugadores.assign(tasa=self.tasas())
        j = j[(j["equipo"] == equipo) & (j["n5"] > 0)].nlargest(n, "tasa")
        return j.assign(goles_esperados=lam * j["tasa"], p_marcar=1 - np.exp(-lam * j["tasa"]))


def modelo_actual() -> tuple[Goleadores, pd.DataFrame, pd.DataFrame]:
    """Modelo ajustado con todo lo jugado, más (apariciones, partidos_equipo). El peso de cada partido se cuenta desde el
    final del último, como en el modelo de partidos y el de córners: las tasas cambian solo si hay datos nuevos."""
    apar, eqp = cargar_detalle()
    hasta = pd.Timestamp.now(tz="UTC") if eqp.empty else eqp["fecha"].max() + DURACION + pd.Timedelta(seconds=1)
    return Goleadores(apar, eqp).ajustar(hasta), apar, eqp


# ---------------------------------------------------------------- evaluación
def registros(apar, eqp, partidos, temporada: int, desde: str | None = None) -> pd.DataFrame:
    """Una fila por (partido, jugador del plantel) de `temporada`: rasgos calculados solo con lo
    terminado antes del partido (también el λ de Dixon-Coles, reentrenado con esos partidos) y si marcó."""
    objetivo = eqp[eqp["temporada"] == temporada]
    if desde:
        objetivo = objetivo[objetivo["fecha"] >= pd.Timestamp(desde, tz="UTC")]
    g = Goleadores(apar, eqp)
    torneo, oficiales = partidos[partidos["temporada"] == temporada], cargar_partidos(con_secretaria=True)
    equipos = {*torneo["local"], *torneo["visita"]}
    jugaron = apar.set_index(["partido_id", "jugador_id", "equipo"])["goles"]
    filas = []
    for hasta, grupo in objetivo.groupby("fecha"):
        g.ajustar(hasta)
        dc = modelo_torneo(partidos[partidos["fecha"] < hasta - DURACION], oficiales[oficiales["fecha"] < hasta - DURACION], temporada, equipos)
        for p in grupo.itertuples():
            if p.es_local:
                lam = dc.goles_esperados(p.equipo, p.rival)[0]
            else:
                lam = dc.goles_esperados(p.rival, p.equipo)[1]
            j = g.jugadores[g.jugadores["equipo"] == p.equipo]
            goles = [jugaron.get((p.partido_id, i, p.equipo), None) for i in j["jugador_id"]]
            filas.append(j.assign(
                partido_id=p.partido_id, fecha=hasta, lam=lam,
                jugo=[x is not None for x in goles], marco=[(x or 0) > 0 for x in goles]))
    return pd.concat(filas, ignore_index=True)


def metricas(p: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))), float(np.mean((p - y) ** 2))


def prob_modelo(r: pd.DataFrame, alfa: float, p_juega: dict[int, float] | None) -> np.ndarray:
    parte = (r["G"] + alfa * r["prior"]) / (r["GT"] + alfa)
    if p_juega is not None:
        parte = parte * r["n5"].map(p_juega)
    return (1 - np.exp(-r["lam"] * parte)).to_numpy()


def evaluar() -> None:
    apar, eqp = cargar_detalle()
    partidos = cargar_partidos()
    temporadas = sorted(eqp["temporada"].unique())
    if len(temporadas) < 2:
        sys.exit("Hacen falta goles de al menos dos temporadas (python src/espn.py goles 2025 2026).")
    previa, prueba = temporadas[-2], temporadas[-1]

    # 1) Ajuste en la segunda mitad de la temporada previa (los datos de goles parten en esa temporada).
    ajuste = registros(apar, eqp, partidos, previa, desde=f"{previa}-07-01")
    p_juega = ajuste.groupby("n5")["jugo"].mean().round(2).to_dict()
    p_juega = {n: p_juega.get(n, 0.0) for n in range(ULTIMOS + 1)}
    y_aj = ajuste["marco"].to_numpy(float)
    alfas = [1, 2, 3, 5, 8, 12, 20, 30, 50, 80]
    perdidas = {a: metricas(prob_modelo(ajuste, a, p_juega), y_aj)[0] for a in alfas}
    alfa = min(perdidas, key=perdidas.get)
    constante = float(y_aj.mean())
    print(f"Ajuste ({previa}, desde julio): {len(ajuste):,} filas jugador-partido")
    print(f"  P_JUEGA medido: {p_juega}")
    print("  log loss por ALFA: " + ", ".join(f"{a}: {v:.4f}" for a, v in perdidas.items()) + f"  -> ALFA = {alfa}")

    # 2) Prueba en la temporada siguiente completa.
    r = registros(apar, eqp, partidos, prueba)
    y = r["marco"].to_numpy(float)

    # Base: parte de los goles del equipo en la temporada previa × goles por partido del equipo en esa temporada.
    ap_prev = apar[apar["temporada"] == previa]
    goles_prev = ap_prev.groupby(["jugador_id", "equipo"])["goles"].sum()
    eq_prev = eqp[eqp["temporada"] == previa].groupby("equipo")["gt"].agg(["sum", "size"])
    parte_prev = np.array([goles_prev.get((i, e), 0) / eq_prev["sum"].get(e, np.nan) if e in eq_prev.index else 0.0
                           for i, e in zip(r["jugador_id"], r["equipo"])])
    por_partido = r["equipo"].map(eq_prev["sum"] / eq_prev["size"]).fillna(0).to_numpy()
    p_base = np.clip(1 - np.exp(-np.nan_to_num(parte_prev) * por_partido), 0.01, 0.99)

    modelos = {
        "Modelo (λ × parte suavizada × p_juega)": prob_modelo(r, alfa, p_juega),
        "Modelo sin ajuste por últimos 5": prob_modelo(r, alfa, None),
        f"Base: parte de los goles {previa}": p_base,
        "Base: misma probabilidad para todos": np.full(len(r), constante),
    }
    goles_prueba = apar[apar["temporada"] == prueba]
    cubiertos = r["marco"].sum()
    marcadores = (goles_prueba.assign(m=goles_prueba["goles"] > 0)).groupby(["partido_id", "jugador_id"])["m"].any().sum()
    print(f"\nPrueba ({prueba}, sin datos del futuro): {len(r):,} filas jugador-partido, "
          f"{int(cubiertos)} de {int(marcadores)} veces que alguien marcó caen dentro del plantel previsto\n")
    print(f"{'':42}{'log loss':>10}{'Brier':>10}{'marcadores esp.':>17}")
    for nombre, p in modelos.items():
        ll, br = metricas(p, y)
        esperado = p.sum()
        print(f"{nombre:42}{ll:>10.4f}{br:>10.4f}{esperado:>17.0f}")
    print(f"{'(jugadores que marcaron de verdad)':42}{'':>10}{'':>10}{int(y.sum()):>17}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["tabla"]:
        apar, eqp = cargar_detalle()
        t = tabla_goleadores(apar, eqp, int(args[1]) if len(args) > 1 else int(eqp["temporada"].max()))
        print(t.drop(columns="jugador_id").head(25).to_string())
    elif args[:1] == ["probables"] and len(args) == 3:
        g, _, _ = modelo_actual()
        dc = modelo_vigente()
        local, visita = (buscar_equipo(a, list(dc.att)) for a in args[1:3])
        lam_l, lam_v = dc.goles_esperados(local, visita)
        for equipo, lam in ((local, lam_l), (visita, lam_v)):
            print(f"\n{equipo} (λ = {lam:.2f})")
            for f in g.probables(equipo, lam).itertuples():
                print(f"  {f.jugador:<28} {f.p_marcar:6.1%}")
        print(f"\n{NOTA}")
    elif args[:1] == ["evaluar"]:
        evaluar()
    else:
        print(__doc__)
