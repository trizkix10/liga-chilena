"""Qué torneo muestra la página. Es el único archivo que hay que editar al cambiar de torneo o si cambian los
descensos: lo usan exportar.py (y con él la página), app.py, api.py, la simulación y la proyección.

Uso:
    python src/torneo.py      # muestra el torneo, sus equipos y si ya hay fixture
"""
from db import leer
from nombres import canonico

# ---------------------------------------------------------------- lo que se edita a mano
TEMPORADA = 2027
DESCENSOS = 2            # cuántos bajan al terminar TEMPORADA

# Confirmado al terminar el torneo anterior (2026). U. La Calera y Cobresal terminaron con 33 puntos y decidió la
# diferencia de gol. Hay reclamos contra Cobresal y Limache: si el fallo cambia quién baja, basta con editar aquí.
DESCIENDEN = ["U. La Calera", "U. de Concepción"]
ASCIENDEN = ["Cobreloa", "San Luis"]   # campeón de la Primera B y ganador de la Liguilla de Ascenso

# Va junto a la proyección. Las cifras salen de `experimentos.py regresion` (2023–2025) y `regresion-probar` (2026).
NOTA_ASCENDIDOS = ("Los ascendidos parten iguales porque la proyección les da a todos la misma fuerza: el promedio de los 4 más débiles que siguen en Primera. "
                   "En 2023–2026 bajaron más de lo esperado: 3 de 8, contra 1,8 esperados.")

# ---------------------------------------------------------------- lo que se deduce
ANTERIOR = TEMPORADA - 1


def equipos_en_base(temporada: int) -> set[str]:
    """Equipos con algún partido en la base, jugado o no."""
    p = leer("SELECT local, visita FROM partidos WHERE temporada = :t", t=temporada)
    return {canonico(e) for e in {*p["local"], *p["visita"]}}


def hay_fixture() -> bool:
    """True desde que la base tiene partidos de TEMPORADA. Hasta entonces se muestra la proyección."""
    return bool(leer("SELECT COUNT(*) AS n FROM partidos WHERE temporada = :t", t=TEMPORADA)["n"].iloc[0])


def vigente() -> int:
    """El torneo cuya tabla, resultados y goleadores se muestran: el anterior, ya terminado, hasta que haya fixture."""
    return TEMPORADA if hay_fixture() else ANTERIOR


def descendidos() -> list[str]:
    """DESCIENDEN con los nombres unificados. ValueError si alguno no jugó el torneo anterior."""
    bajan = [canonico(e) for e in DESCIENDEN]
    ajenos = sorted(set(bajan) - equipos_en_base(ANTERIOR))
    if ajenos or len(set(bajan)) != len(bajan):
        raise ValueError(f"Revisa DESCIENDEN en src/torneo.py: {', '.join(ajenos) + f' no jugó en {ANTERIOR}' if ajenos else 'hay un equipo repetido'}.")
    return bajan


def ascendidos(nombres: list[str] | None = None) -> list[str]:
    """ASCIENDEN (o `nombres`) con los nombres unificados, uno por cada equipo que baja. Los cupos que falten quedan
    como "Ascendido 2", etc., p. ej. si la liguilla no termina. ValueError si hay un nombre que no puede ser."""
    suben, cupos = [canonico(e) for e in (ASCIENDEN if nombres is None else nombres)], len(DESCIENDEN)
    if len(suben) > cupos:
        raise ValueError(f"Hay {len(suben)} ascendidos para {cupos} cupos. Revisa ASCIENDEN y DESCIENDEN en src/torneo.py.")
    if len(set(suben)) != len(suben):
        raise ValueError(f"Los ascendidos deben ser distintos: {', '.join(suben)}.")
    if repetidos := sorted(set(suben) & equipos_en_base(ANTERIOR)):
        raise ValueError(f"{', '.join(repetidos)} ya jugó en Primera en {ANTERIOR}; no puede ser ascendido.")
    return suben + [f"Ascendido {k + 1}" for k in range(len(suben), cupos)]


def confirmados() -> list[str]:
    """Los del torneo anterior, menos los que bajaron, más los que subieron."""
    return sorted(equipos_en_base(ANTERIOR) - set(descendidos()) | set(ascendidos()))


def equipos_torneo() -> list[str]:
    """Los equipos de TEMPORADA: los del fixture, hayan debutado o no. Sin fixture, los confirmados; y si ESPN lo
    publicó a medias y todavía no aparecen todos, los del fixture más los confirmados que faltan."""
    fixture = equipos_en_base(TEMPORADA)
    de_antes = confirmados()
    return sorted(fixture if len(fixture) >= len(de_antes) else fixture | set(de_antes))


def avisos() -> list[str]:
    """Equipos del fixture que no calzan con este archivo. Si solo faltan algunos, está publicado a medias."""
    fixture, esperados = equipos_en_base(TEMPORADA), set(confirmados())
    if fixture <= esperados:
        return []
    return [f"El fixture {TEMPORADA} y src/torneo.py no traen los mismos equipos. "
            f"Solo en el fixture: {', '.join(sorted(fixture - esperados)) or 'ninguno'}. "
            f"Solo en src/torneo.py: {', '.join(sorted(esperados - fixture)) or 'ninguno'}."]


if __name__ == "__main__":
    print(f"Torneo {TEMPORADA} ({'con' if hay_fixture() else 'todavía sin'} fixture en la base)")
    print(f"  Bajaron en {ANTERIOR}: {', '.join(descendidos())}")
    print(f"  Suben: {', '.join(ascendidos())}")
    print(f"  {len(equipos_torneo())} equipos: {', '.join(equipos_torneo())}")
    for a in avisos():
        print(f"⚠️  {a}")
