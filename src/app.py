"""Página de LA CABAPIO en Streamlit.

Uso:
    streamlit run src/app.py
"""
import numpy as np
import pandas as pd
import streamlit as st

from db import RAIZ, leer
from goleadores import NOTA, modelo_actual, tabla_goleadores
from modelo import ModeloDixonColes, modelo_vigente
from porcentajes import repartir
from prediccion_2027 import proyectar_2027
from simulacion import partidos_pendientes, simular, tabla_torneo
from torneo import ANTERIOR, NOTA_ASCENDIDOS, TEMPORADA, equipos_torneo, hay_fixture, vigente

st.set_page_config(page_title="LA CABAPIO", page_icon=str(RAIZ / "web" / "icono.png"), layout="centered")


@st.cache_resource
def obtener_modelo() -> ModeloDixonColes:
    return modelo_vigente()


@st.cache_data
def obtener_simulacion(temporada: int) -> pd.DataFrame:
    return simular(temporada)


@st.cache_data
def obtener_pendientes(temporada: int) -> pd.DataFrame:
    return partidos_pendientes(temporada)


@st.cache_data
def obtener_2027():
    return proyectar_2027()


@st.cache_data
def obtener_tabla(temporada: int) -> pd.DataFrame:
    return tabla_torneo(temporada)


@st.cache_resource
def obtener_goleadores():
    """(modelo de goleadores, apariciones, partidos por equipo) o None si no hay goles descargados."""
    if leer("SELECT COUNT(*) AS n FROM detalle_partidos")["n"].iloc[0] == 0:
        return None
    return modelo_actual()


def tabla_probabilidades(df: pd.DataFrame, columnas: dict[str, str]) -> None:
    """Muestra una tabla donde las columnas de probabilidad se ven como barras."""
    config = {
        col: st.column_config.ProgressColumn(titulo, min_value=0, max_value=100, format="%.1f%%")
        for col, titulo in columnas.items()
    }
    vista = df.copy()
    for col in columnas:
        vista[col] = vista[col] * 100
    st.dataframe(vista, column_config=config, width="stretch", height=38 * (len(vista) + 1))


st.title("LA CABAPIO")
st.write("El fútbol chileno, partido a partido y con datos")
st.caption("Modelo Dixon-Coles (Poisson con corrección de marcadores bajos) entrenado con los partidos de Primera División desde 2017.")

modelo = obtener_modelo()
equipos = equipos_torneo()
en_curso, muestra = hay_fixture(), vigente()   # sin fixture: la proyección y la tabla final del torneo anterior

goleadores = obtener_goleadores()

if en_curso:
    tab_partido, tab_fecha, tab_torneo, tab_goles = st.tabs(
        ["Cruce", "Partidos pendientes", f"Campeonato {TEMPORADA}", "Goleadores"])
else:
    tab_2027, tab_final, tab_partido, tab_goles = st.tabs(
        [f"Torneo {TEMPORADA}", f"Tabla final {ANTERIOR}", "Cruce", "Goleadores"])

with tab_partido:
    col_l, col_v = st.columns(2)
    local = col_l.selectbox("Local", equipos, index=0)
    visita = col_v.selectbox("Visita", equipos, index=1)

    if local == visita:
        st.warning("Elige dos equipos distintos.")
    else:
        r = modelo.predecir(local, visita)
        gl, gv = r["goles_esperados"]

        c1, c2, c3 = st.columns(3)
        pl, pe, pv = repartir([r["p_local"], r["p_empate"], r["p_visita"]])
        c1.metric(f"Gana {local}", f"{pl}%")
        c2.metric("Empate", f"{pe}%")
        c3.metric(f"Gana {visita}", f"{pv}%")

        c1, c2, c3 = st.columns(3)
        c1.metric(f"Goles esperados {local}", f"{gl:.2f}")
        c2.metric("Marcador más probable", r["marcador_probable"])
        c3.metric(f"Goles esperados {visita}", f"{gv:.2f}")

        st.subheader("Marcadores más probables")
        goles = np.arange(6)
        matriz = modelo.matriz(local, visita)  # incluye la corrección de Dixon-Coles
        marcadores = pd.DataFrame(
            [(f"{i}-{j}", matriz[i, j] * 100) for i in goles for j in goles],
            columns=["Marcador", "Probabilidad"],
        ).nlargest(8, "Probabilidad")
        st.dataframe(
            marcadores,
            hide_index=True,
            width="stretch",
            column_config={
                "Marcador": st.column_config.TextColumn(f"{local} - {visita}"),
                "Probabilidad": st.column_config.ProgressColumn(
                    "Probabilidad", min_value=0, max_value=float(marcadores["Probabilidad"].max()), format="%.1f%%"
                ),
            },
        )

        st.subheader("Goleadores probables")
        if goleadores is None:
            st.info(f"Sin goles descargados: python src/espn.py goles {muestra}")
        else:
            modelo_gol = goleadores[0]
            col_a, col_b = st.columns(2)
            for col, equipo, lam in ((col_a, local, gl), (col_b, visita, gv)):
                tabla = modelo_gol.probables(equipo, lam)
                col.markdown(f"**{equipo}**")
                if tabla.empty:
                    col.caption("Sin datos de goles de este equipo.")
                    continue
                col.dataframe(
                    pd.DataFrame({"Jugador": tabla["jugador"], "Marca": tabla["p_marcar"] * 100}),
                    hide_index=True,
                    width="stretch",
                    column_config={"Marca": st.column_config.ProgressColumn(
                        "Prob. de marcar", min_value=0, max_value=100, format="%.0f%%")},
                )
            st.caption(f"Probabilidad de marcar al menos un gol en este partido. {NOTA}")

if en_curso:
    with tab_fecha:
        pendientes = obtener_pendientes(TEMPORADA)
        if pendientes.empty:
            st.info(f"No quedan partidos por jugar en {TEMPORADA}.")
        else:
            filas = []
            for p in pendientes.itertuples():
                r = modelo.predecir(p.local, p.visita)
                pl, pe, pv = repartir([r["p_local"], r["p_empate"], r["p_visita"]], 1)   # la tabla muestra un decimal
                filas.append({
                    "Local": p.local,
                    "Visita": p.visita,
                    "Marcador": r["marcador_probable"],
                    "p_local": pl / 100,
                    "p_empate": pe / 100,
                    "p_visita": pv / 100,
                })
            st.write(f"Quedan **{len(filas)} partidos** por jugar. Predicción de cada uno:")
            tabla_probabilidades(
                pd.DataFrame(filas).set_index("Local"),
                {"p_local": "Gana local", "p_empate": "Empate", "p_visita": "Gana visita"},
            )

    with tab_torneo:
        sim = obtener_simulacion(TEMPORADA)
        st.write(
            f"Se juegan los **{sim.attrs.get('pendientes', len(obtener_pendientes(TEMPORADA)))} partidos** "
            "que faltan 10.000 veces y se cuenta dónde termina cada equipo."
        )
        tabla = sim.rename(columns={"pts_actuales": "Pts hoy", "pts_esperados": "Pts finales (esperados)"})
        tabla_probabilidades(tabla, {"campeon": "Campeón", "top3": "Top 3", "desciende": "Desciende"})

with tab_goles:
    if goleadores is None:
        st.info(f"Todavía no hay goles descargados. Corre python src/espn.py goles {muestra} y recarga.")
    else:
        _, apar, eqp = goleadores
        tabla = tabla_goleadores(apar, eqp, muestra)
        st.write(f"Goleadores de la temporada {muestra} (sin autogoles; los penales ya están incluidos en Goles).")
        st.dataframe(
            tabla.drop(columns="jugador_id").rename(columns={
                "jugador": "Jugador", "equipo": "Equipo", "goles": "Goles", "penales": "Penales", "pj": "PJ",
                "ult5": "Goles últ. 5", "seguidos": "Partidos seguidos marcando"}),
            hide_index=True,
            width="stretch",
        )
        st.caption("Goles últ. 5: goles en los últimos 5 partidos de su equipo. " + NOTA)

if not en_curso:
    with tab_2027:
        st.write(
            f"Proyección del torneo {TEMPORADA} completo, todos contra todos. No considera fichajes ni cambios de DT: "
            "tómala como una referencia."
        )
        res, bajan, suben = obtener_2027()
        st.write(f"**Bajaron en {ANTERIOR}:** {', '.join(bajan)} · **Suben:** {', '.join(suben)}")
        tabla = res.rename(columns={"pts_esperados": "Pts esperados", "pos_media": "Posición media"})
        tabla_probabilidades(tabla, {"campeon": "Campeón", "top3": "Top 3", "desciende": "Desciende"})
        st.caption(NOTA_ASCENDIDOS)

    with tab_final:
        final = obtener_tabla(ANTERIOR)
        final["Desciende"] = final["desciende"].eq(1).map({True: "Sí", False: ""})
        st.dataframe(final[["pj", "g", "e", "p", "gf", "gc", "dif", "pts", "Desciende"]].rename(columns=str.upper),
                     width="stretch", height=38 * (len(final) + 1))
