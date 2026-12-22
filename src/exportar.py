"""Calcula todo y lo guarda en web/datos.js para la página HTML.

La página (web/index.html) no necesita servidor: lee datos.js y calcula
la predicción de cualquier partido en el navegador.

Uso:
    python src/exportar.py
    open web/index.html
"""
import json
from datetime import date
from pathlib import Path

import pandas as pd

from db import leer, torneo_en_curso
from goleadores import MOSTRAR, NOTA, modelo_actual, tabla_goleadores
from modelo import ESTADOS_PENDIENTES, ModeloDixonColes, cargar_partidos
from nombres import canonico
from prediccion_2027 import proyectar_2027
from predicciones import resumen
from simulacion import estadisticas, simular

TEMPORADA = 2026
RESULTADOS_RECIENTES = 24
# Ascendidos a Primera 2027. Cobreloa: campeón de la Primera B 2026. San Luis: ganador de la Liguilla de Ascenso.
ASCENDIDOS_2027 = ["Cobreloa", "San Luis"]
RUTA_SALIDA = Path(__file__).resolve().parent.parent / "web" / "datos.js"


def dia_chile(fechas: pd.Series) -> pd.Series:
    return (pd.to_datetime(fechas, utc=True, format="mixed")
            .dt.tz_convert("America/Santiago").dt.strftime("%Y-%m-%d"))


def pendientes_con_fecha(temporada: int) -> pd.DataFrame:
    lista = ", ".join(f"'{e}'" for e in ESTADOS_PENDIENTES)
    df = leer(
        f"SELECT fecha, local, visita FROM partidos WHERE temporada = :t AND estado IN ({lista}) ORDER BY fecha",
        t=temporada,
    )
    df["local"] = df["local"].map(canonico)
    df["visita"] = df["visita"].map(canonico)
    df["fecha"] = dia_chile(df["fecha"])
    return df


def a_registros(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.reset_index(names="equipo").to_json(orient="records"))


def goleadores(equipos: list[str]) -> dict | None:
    """Tabla de goleadores de la temporada y, por equipo, los jugadores con más probabilidad de marcar.
    La página calcula la probabilidad con el λ del partido: p = 1 − exp(−λ · t)."""
    if leer("SELECT COUNT(*) AS n FROM detalle_partidos")["n"].iloc[0] == 0:
        print("⚠️  Sin goles descargados: la página no mostrará goleadores (python src/espn.py goles 2026).")
        return None
    modelo_gol, apar, eqp = modelo_actual()
    j = modelo_gol.jugadores.assign(tasa=modelo_gol.tasas())
    j = j[j["n5"] > 0]   # no jugó ninguno de los últimos 5 partidos de su equipo: fuera de la lista
    probables = {e: [{"j": f.jugador, "t": round(float(f.tasa), 5)}
                     for f in j[j["equipo"] == e].nlargest(MOSTRAR, "tasa").itertuples()]
                 for e in equipos}
    tabla = tabla_goleadores(apar, eqp, TEMPORADA).drop(columns="jugador_id")
    return {"nota": NOTA, "probables": probables, "tabla": json.loads(tabla.to_json(orient="records"))}


if __name__ == "__main__":
    if (torneo := torneo_en_curso()) != TEMPORADA:
        print(f"⚠️  El torneo en curso es {torneo}, pero la página sigue en {TEMPORADA}. "
              "Mira en el README la sección «Cuando empiece un torneo nuevo».")
    partidos = cargar_partidos()
    modelo = ModeloDixonColes().entrenar(partidos)
    base, local, f = modelo.fuerzas()

    # La tabla incluye los partidos ganados por secretaría (AWD, WO); el modelo no.
    con_secretaria = cargar_partidos(con_secretaria=True)
    actuales = con_secretaria[con_secretaria["temporada"] == TEMPORADA]
    equipos = sorted(set(actuales["local"]) | set(actuales["visita"]))

    sim = simular(TEMPORADA)
    tabla = estadisticas(actuales).join(sim[["pts_esperados", "campeon", "top3", "desciende"]])
    tabla = tabla.sort_values(["pts", "dif", "gf"], ascending=False)

    recientes = actuales.sort_values("fecha", ascending=False).head(RESULTADOS_RECIENTES)
    resultados = pd.DataFrame({
        "fecha": dia_chile(recientes["fecha"]),
        "local": recientes["local"],
        "visita": recientes["visita"],
        "gl": recientes["gl"].astype(int),
        "gv": recientes["gv"].astype(int),
    })

    res27, bajan, suben = proyectar_2027(ASCENDIDOS_2027)
    pendientes = pendientes_con_fecha(TEMPORADA)

    # Control: la página repite el modelo en JavaScript (funciona sin servidor). Estas probabilidades,
    # calculadas aquí en Python, le permiten comprobar al cargar que su cálculo sigue dando lo mismo.
    # Además de los pendientes, cada equipo juega una vez de local y una de visita: así el control nunca
    # queda vacío (al terminar el torneo no hay pendientes) y cubre las fuerzas de todos los equipos.
    cruces = list(zip(pendientes["local"], pendientes["visita"])) + list(zip(equipos, equipos[1:] + equipos[:1]))
    control = []
    for l, v in dict.fromkeys(cruces):
        if l in f.index and v in f.index:
            r = modelo.predecir(l, v)
            control.append({"local": l, "visita": v,
                            "p": [round(r["p_local"], 4), round(r["p_empate"], 4), round(r["p_visita"], 4)]})

    datos = {
        "generado": date.today().isoformat(),
        "temporada": TEMPORADA,
        "partidos_usados": len(partidos),
        "temporadas": sorted(int(t) for t in partidos["temporada"].unique()),
        "base": round(float(base), 4),
        "local": round(float(local), 4),
        "rho": round(float(modelo.rho), 4),
        "fuerzas": {e: {"a": round(float(f.loc[e, "ataque"]), 4), "d": round(float(f.loc[e, "defensa"]), 4)}
                    for e in equipos},
        "pendientes": pendientes.to_dict(orient="records"),
        "resultados": resultados.to_dict(orient="records"),
        "tabla": a_registros(tabla),
        "torneo2027": {"bajan": bajan, "suben": suben, "tabla": a_registros(res27)},
        "control": control,
        "goleadores": goleadores(equipos),
        "registro": resumen(),
    }

    RUTA_SALIDA.parent.mkdir(exist_ok=True)
    RUTA_SALIDA.write_text("const DATOS = " + json.dumps(datos, ensure_ascii=False, indent=1) + ";\n", encoding="utf-8")
    print(f"Listo: {RUTA_SALIDA} ({len(equipos)} equipos, {len(datos['pendientes'])} partidos pendientes)")
