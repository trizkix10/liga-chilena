"""Calcula todo y lo guarda en web/datos.js para la página HTML.

La página (web/index.html) no necesita servidor: lee datos.js y calcula
la predicción de cualquier partido en el navegador.

Uso:
    python src/exportar.py
    open web/index.html
"""
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

import fichajes
import prueba
import registro_conteos
from conteos import PRUEBA, PRUEBA_CSV, Vigente, cargar
from db import leer, partidos_futuros, torneo_en_curso
from goleadores import MOSTRAR, NOTA, modelo_actual, tabla_goleadores
from modelo import ESTADOS_PENDIENTES, cargar_partidos, modelo_vigente
from nombres import canonico
from prediccion_2027 import proyectar_2027
from predicciones import resumen
from simulacion import sin_programar, tabla_torneo
from torneo import ANTERIOR, DESCENSOS, NOTA_ASCENDIDOS, TEMPORADA, avisos, equipos_torneo, hay_fixture, vigente

RESULTADOS_RECIENTES = 24
ULTIMOS_CRUCES = 5
POCOS_DATOS = 10   # con menos partidos con estadísticas en dos años, la página avisa que el equipo casi no aporta lo suyo
RUTA_SALIDA = Path(__file__).resolve().parent.parent / "web" / "datos.js"


def dia_chile(fechas: pd.Series) -> pd.Series:
    return (pd.to_datetime(fechas, utc=True, format="mixed")
            .dt.tz_convert("America/Santiago").dt.strftime("%Y-%m-%d"))


def pendientes_con_fecha(temporada: int) -> pd.DataFrame:
    lista = ", ".join(f"'{e}'" for e in ESTADOS_PENDIENTES)
    df = leer(
        f"SELECT fecha, local, visita FROM partidos WHERE temporada = :t AND estado IN ({lista}) ORDER BY fecha, id",
        t=temporada,
    )
    df["local"] = df["local"].map(canonico)
    df["visita"] = df["visita"].map(canonico)
    df["fecha"] = dia_chile(df["fecha"])
    return df


def a_registros(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.reset_index(names="equipo").to_json(orient="records"))


def salidas(apar: pd.DataFrame) -> dict[tuple[str, str], str]:
    """{(jugador, equipo): estado} de quienes se van según data/fichajes.csv. Quien ya jugó por ese equipo en TEMPORADA sigue ahí.
    Un error en el archivo no detiene la página: se avisa, y src/fichajes.py dice cuál es."""
    try:
        salen, dudas = fichajes.salidas(fichajes.leer_csv(fichajes.FICHAJES), fichajes.por_temporada(ANTERIOR))
    except (ValueError, OSError) as e:
        print(f"⚠️  {e} Quién marca sale sin descontar a los que se van.")
        return {}
    if dudas:
        print(f"⚠️  Quién marca: no descuento a {', '.join(dudas)}, por dudas con el nombre.")
    actual = apar[apar["temporada"] == TEMPORADA]
    siguen = set(zip(actual["jugador_id"], actual["equipo"]))
    return {k: estado for k, estado in salen.items() if k not in siguen}


def probables(j: pd.DataFrame, equipos: list[str], salen: dict[tuple[str, str], str]) -> dict[str, list[dict]]:
    """Los MOSTRAR jugadores de cada equipo con más probabilidad de marcar, sin los que tienen su salida oficial: entran los que
    siguen en la lista. `s`: salida por confirmar. No agrega refuerzos."""
    estado = pd.Series([salen.get(k) for k in zip(j["jugador_id"], j["equipo"])], index=j.index, dtype=object)
    j = j.assign(estado=estado)[estado != "oficial"]
    return {e: [{"j": f.jugador, "t": round(float(f.tasa), 5)} | ({"s": 1} if isinstance(f.estado, str) else {})
                for f in j[j["equipo"] == e].nlargest(MOSTRAR, "tasa").itertuples()]
            for e in equipos}


def goleadores(equipos: list[str], temporada: int) -> dict | None:
    """Tabla de goleadores de `temporada` y, por equipo, los jugadores con más probabilidad de marcar.
    La página calcula la probabilidad con el λ del partido: p = 1 − exp(−λ · t)."""
    if leer("SELECT COUNT(*) AS n FROM detalle_partidos")["n"].iloc[0] == 0:
        print(f"⚠️  Sin goles descargados: la página no mostrará goleadores (python src/espn.py goles {temporada}).")
        return None
    modelo_gol, apar, eqp = modelo_actual()
    j = modelo_gol.jugadores.assign(tasa=modelo_gol.tasas())
    j = j[j["n5"] > 0]   # no jugó ninguno de los últimos 5 partidos de su equipo: fuera de la lista
    tabla = tabla_goleadores(apar, eqp, temporada).drop(columns="jugador_id")
    return {"nota": NOTA + " Tampoco incluye refuerzos; quienes tienen su salida oficial ya no están.", "probables": probables(j, equipos, salidas(apar)), "tabla": json.loads(tabla.to_json(orient="records"))}


def historial(partidos: pd.DataFrame, equipos: list[str]) -> dict:
    """Los partidos de Primera entre cada par de `equipos`. En la clave "A|B", A va primero en orden alfabético:
    `g` son los que ganó A, `e` los empates, `p` los que perdió y `ultimos` los más recientes primero. Un par que
    nunca se ha enfrentado no aparece."""
    p = partidos[partidos["local"].isin(equipos) & partidos["visita"].isin(equipos)].sort_values("fecha", ascending=False, kind="stable")
    cruces: dict[str, dict] = {}
    for dia, local, visita, gl, gv in zip(dia_chile(p["fecha"]), p["local"], p["visita"], p["gl"].astype(int), p["gv"].astype(int)):
        a, b = sorted((local, visita))
        c = cruces.setdefault(f"{a}|{b}", {"g": 0, "e": 0, "p": 0, "ultimos": []})
        de_a, de_b = (gl, gv) if local == a else (gv, gl)
        c["g" if de_a > de_b else "e" if de_a == de_b else "p"] += 1
        if len(c["ultimos"]) < ULTIMOS_CRUCES:
            c["ultimos"].append({"fecha": dia, "local": local, "gl": gl, "gv": gv})
    return {"desde": min(dia_chile(partidos["fecha"])), "cruces": dict(sorted(cruces.items()))}


def corners(equipos: list[str], cruces: list[tuple[str, str]]) -> dict | None:
    """Los números del modelo de córners: la página calcula con ellos los esperados y el rango probable de cualquier cruce.
    `medido` es lo que dio la prueba de 2026 y `control`, lo que calcula Python, igual que con los goles."""
    d = cargar(TEMPORADA)
    if d.empty:
        print("⚠️  Sin estadísticas por partido: la página no mostrará córners (python src/estadisticas.py).")
        return None
    m = Vigente(d, "corners", TEMPORADA)
    p = pd.read_csv(PRUEBA_CSV)
    p = p[(p["estadistica"] == "corners") & (p["variante"] == "principal")].iloc[0]
    control = [{"local": l, "visita": v, "esperados": [round(x, 4) for x in m.esperados(l, v)], "rangos": m.rangos(l, v)} for l, v in cruces]
    return {"hasta": f"{m.hasta:%Y-%m-%d}", "base": m.base, "local": m.local, "dispersion": m.alfa,
            "equipos": {e: [m.equipo.get(e, 0), m.rival.get(e, 0)] for e in equipos},
            "pocos": [e for e in equipos if m.recientes.get(e, 0) < POCOS_DATOS],
            "medido": {"anio": PRUEBA, "dentro": round(float(p["cubre_80"]), 4), "modelo": round(float(p["eam"]), 4),
                       "liga": round(float(p["eam_liga"]), 4), "equipo": round(float(p["eam_equipo"]), 4)},
            "registro": registro_conteos.resumen("corners"), "control": control}


def construir() -> dict:
    """Todo lo que muestra la página. Sin fixture de TEMPORADA: la proyección y la tabla final del torneo anterior.
    Con fixture, aunque no se haya jugado nada: el torneo, sin la proyección."""
    partidos = cargar_partidos()
    modelo = modelo_vigente()
    base, local, f = modelo.fuerzas()
    equipos, muestra = equipos_torneo(), vigente()
    # Un equipo sin partidos en la base recibe la misma fuerza que le da el modelo, en la escala centrada de f.
    medias = pd.Series(modelo.att).mean(), pd.Series(modelo.dfn).mean()
    for e in equipos:
        if e not in f.index:
            f.loc[e] = modelo.att_nuevo - medias[0], modelo.dfn_nuevo - medias[1]

    # La tabla incluye los partidos ganados por secretaría (AWD, WO); el modelo no.
    con_secretaria = cargar_partidos(con_secretaria=True)
    recientes = (con_secretaria[con_secretaria["temporada"] == muestra]
                 .sort_values("fecha", ascending=False, kind="stable").head(RESULTADOS_RECIENTES))
    resultados = pd.DataFrame({
        "fecha": dia_chile(recientes["fecha"]),
        "local": recientes["local"],
        "visita": recientes["visita"],
        "gl": recientes["gl"].astype(int),
        "gv": recientes["gv"].astype(int),
    })

    proyeccion = None
    if not hay_fixture():
        res, bajan, suben = proyectar_2027()
        proyeccion = {"bajan": bajan, "suben": suben, "nota": NOTA_ASCENDIDOS, "tabla": a_registros(res)}
    pendientes = pendientes_con_fecha(TEMPORADA)

    # Los córners son un extra: si fallan, la página sale sin ese bloque y con todo lo demás.
    def corners_o_nada(cruces):
        try:
            return corners(equipos, cruces)
        except Exception as e:
            print(f"⚠️  Córners: {type(e).__name__}: {e}. La página sale sin ese bloque.")
            return None

    # Control: la página repite el modelo en JavaScript (funciona sin servidor). Estas probabilidades,
    # calculadas aquí en Python, le permiten comprobar al cargar que su cálculo sigue dando lo mismo.
    # Además de los pendientes, cada equipo juega una vez de local y una de visita: así el control nunca
    # queda vacío (al terminar el torneo no hay pendientes) y cubre las fuerzas de todos los equipos.
    cruces = list(zip(pendientes["local"], pendientes["visita"])) + list(zip(equipos, equipos[1:] + equipos[:1]))
    control = []
    for l, v in dict.fromkeys(cruces):
        r = modelo.predecir(l, v)
        control.append({"local": l, "visita": v,
                        "p": [round(r["p_local"], 4), round(r["p_empate"], 4), round(r["p_visita"], 4)]})

    return {
        "generado": date.today().isoformat(),
        "temporada": TEMPORADA,
        "temporada_tabla": muestra,          # la de la tabla, los resultados y los goleadores
        "descensos": DESCENSOS,
        "partidos_usados": len(partidos),
        "temporadas": sorted(int(t) for t in partidos["temporada"].unique()),
        "base": round(float(base), 4),
        "local": round(float(local), 4),
        "rho": round(float(modelo.rho), 4),
        "fuerzas": {e: {"a": round(float(f.loc[e, "ataque"]), 4), "d": round(float(f.loc[e, "defensa"]), 4)}
                    for e in equipos},
        "pendientes": pendientes.to_dict(orient="records"),
        "sin_programar": 0 if proyeccion else len(sin_programar(TEMPORADA)),
        "resultados": resultados.to_dict(orient="records"),
        "tabla": a_registros(tabla_torneo(muestra)),
        "proyeccion": proyeccion,
        "control": control,
        "goleadores": goleadores(equipos, muestra),
        "historial": historial(con_secretaria, equipos),
        "registro": resumen(),
        "prueba": prueba.leer(ANTERIOR),     # hacia atrás: se muestra mientras no haya partidos evaluados
        "corners": corners_o_nada(list(dict.fromkeys(cruces))),
    }


if __name__ == "__main__":
    if (torneo := torneo_en_curso()) not in (ANTERIOR, TEMPORADA) or (torneo == ANTERIOR and len(partidos_futuros())):
        print(f"⚠️  El torneo en curso es {torneo}, pero la página está en {TEMPORADA}. "
              "Mira en docs/uso.md la sección «Cuando empiece un torneo nuevo».")
    for a in avisos():
        print(f"⚠️  {a}")
    try:
        datos = construir()
    except ValueError as e:
        sys.exit(str(e))
    if datos["sin_programar"]:
        print(f"⚠️  Al fixture {TEMPORADA} le faltan {datos['sin_programar']} partidos: se simulan igual, sin fecha.")
    RUTA_SALIDA.parent.mkdir(exist_ok=True)
    RUTA_SALIDA.write_text("const DATOS = " + json.dumps(datos, ensure_ascii=False, indent=1) + ";\n", encoding="utf-8")
    print(f"Listo: {RUTA_SALIDA} (torneo {TEMPORADA}, {'proyección' if datos['proyeccion'] else 'en curso'}, "
          f"{len(datos['fuerzas'])} equipos, {len(datos['pendientes'])} partidos pendientes)")
