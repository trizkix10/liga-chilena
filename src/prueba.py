"""Prueba hacia atrás del modelo contra la base: qué habría dicho en torneos que ya terminaron.

Antes de cada día de partidos se entrena solo con lo jugado hasta ese momento, como hace la página. La base son las
frecuencias históricas de local, empate y visita. No son predicciones publicadas antes de los partidos: esas están en
el registro (src/predicciones.py).

Uso:
    python src/prueba.py     # rehace data/prueba.json (lo lee src/exportar.py) y docs/resultado.svg (el gráfico del README)
"""
import json
from pathlib import Path

from comparar import Frecuencias, Vigente, ic_bootstrap, metricas, movil, por_partido, resultado
from modelo import cargar_partidos
from torneo import ANTERIOR

RAIZ = Path(__file__).resolve().parent.parent
SALIDA, GRAFICO = RAIZ / "data" / "prueba.json", RAIZ / "docs" / "resultado.svg"
DESDE = 2023


def medir(df, oficiales, temporada: int) -> dict:
    t = df[df["temporada"] == temporada]
    y, p, b = resultado(t["gl"], t["gv"]), movil(df, Vigente, temporada, oficiales), movil(df, Frecuencias, temporada)
    r = {"anio": temporada, "partidos": len(t)}
    for nombre, x in (("modelo", p), ("base", b)):
        m = metricas(x, y)
        r[nombre] = {"log_loss": round(m["log loss"], 4), "acierto": round(m["acierto"], 4)}
    dif, bajo, alto = ic_bootstrap(por_partido(p, y), por_partido(b, y), t["dia"])
    return r | {"dif": round(dif, 4), "ic": [round(bajo, 4), round(alto, 4)]}


def leer(anio: int) -> dict | None:
    """La prueba de `anio`, o None si todavía no se ha hecho."""
    if not SALIDA.exists():
        return None
    return next((r for r in json.loads(SALIDA.read_text(encoding="utf-8")) if r["anio"] == anio), None)


def dibujar(filas: list[dict]) -> str:
    """Un punto por torneo con su intervalo; a la izquierda del cero va mejor el modelo."""
    def signo(x):
        return ("+" if x > 0 else "−" if x < 0 else "") + f"{abs(x):.3f}".replace(".", ",")
    izq, der, arriba, alto_fila = 90, 560, 92, 44
    tope = max(0.05, max(abs(v) for f in filas for v in f["ic"])) * 1.1
    def x(v):
        return izq + (v + tope) / (2 * tope) * (der - izq)
    abajo = arriba + alto_fila * len(filas)
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {abajo + 48}" font-family="Helvetica, Arial, sans-serif" fill="#16110d" role="img" aria-labelledby="t">',
         "<title id=\"t\">Diferencia de log loss entre el modelo y la base, por torneo: "
         + "; ".join(f"{f['anio']}: {signo(f['dif'])}, de {signo(f['ic'][0])} a {signo(f['ic'][1])}" for f in filas) + "</title>",
         f'<rect width="760" height="{abajo + 48}" fill="#fbf6ee"/>',
         '<text x="24" y="34" font-size="18" font-weight="700">Modelo contra base, torneo por torneo</text>',
         '<text x="24" y="56" font-size="14">Diferencia de log loss, con intervalo del 95 %</text>',
         f'<text x="{x(0) - 10:.0f}" y="82" font-size="14" text-anchor="end">Mejor el modelo</text><text x="{x(0) + 10:.0f}" y="82" font-size="14">Mejor la base</text>',
         f'<path d="M{x(0):.1f} 70V{abajo + 6}" stroke="#16110d" stroke-width="1.5"/>']
    for paso in (-0.05, 0.05):
        s.append(f'<path d="M{x(paso):.1f} {arriba}V{abajo + 6}" stroke="#d9cfc2"/>')
    for v in (-0.05, 0, 0.05):
        s.append(f'<text x="{x(v):.1f}" y="{abajo + 26}" font-size="14" text-anchor="middle">{"0" if not v else signo(v)[:-1]}</text>')
    for i, f in enumerate(filas):
        y = arriba + alto_fila * (i + 0.5)
        a, b = f["ic"]
        s.append(f'<text x="24" y="{y + 5:.0f}" font-size="16" font-weight="700">{f["anio"]}</text>'
                 f'<path d="M{x(a):.1f} {y:.0f}H{x(b):.1f}" stroke="#8a0f12" stroke-width="3" stroke-linecap="round"/>'
                 f'<circle cx="{x(f["dif"]):.1f}" cy="{y:.0f}" r="7" fill="#8a0f12" stroke="#fbf6ee" stroke-width="2"/>'
                 f'<text x="580" y="{y + 5:.0f}" font-size="14"><tspan font-weight="700">{signo(f["dif"])}</tspan> [{signo(a)}, {signo(b)}]</text>')
    return "\n".join(s) + "\n</svg>\n"


def main() -> None:
    df, oficiales = cargar_partidos(), cargar_partidos(con_secretaria=True)
    for d in (df, oficiales):
        d["dia"] = d["fecha"].dt.tz_convert("America/Santiago").dt.date
    filas = [medir(df, oficiales, t) for t in range(DESDE, ANTERIOR + 1)]
    SALIDA.write_text(json.dumps(filas, indent=1) + "\n", encoding="utf-8")
    GRAFICO.parent.mkdir(exist_ok=True)
    GRAFICO.write_text(dibujar(filas), encoding="utf-8")
    for f in filas:
        print(f"{f['anio']}: {f['partidos']} partidos, log loss {f['modelo']['log_loss']:.4f} contra {f['base']['log_loss']:.4f}, "
              f"acierto {f['modelo']['acierto']:.1%} contra {f['base']['acierto']:.1%}, diferencia {f['dif']:+.4f} [{f['ic'][0]:+.4f}, {f['ic'][1]:+.4f}]")
    print(f"Listo: {SALIDA} y {GRAFICO}")


if __name__ == "__main__":
    main()
