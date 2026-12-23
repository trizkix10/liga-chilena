"""Cómo se muestran juntos los porcentajes de local, empate y visita: siempre suman 100.

Es solo para mostrarlos. El modelo, la API, el registro y la comparación con la página usan los valores exactos.
La página hace la misma cuenta en `enteros()` (web/index.html); tests/test_porcentajes.py comprueba que coinciden.
"""
import math


def repartir(probabilidades, decimales: int = 0) -> list[float]:
    """Porcentajes que suman 100: se redondea hacia abajo y lo que falta va a los que tienen el decimal más alto."""
    total = 100 * 10 ** decimales
    exactos = [p * total for p in probabilidades]
    partes = [math.floor(x) for x in exactos]
    orden = sorted(range(len(partes)), key=lambda k: partes[k] - exactos[k])   # si empatan, el primero
    for k in orden[:total - sum(partes)]:
        partes[k] += 1
    return [n / 10 ** decimales for n in partes] if decimales else partes
