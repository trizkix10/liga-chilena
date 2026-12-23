# Proyección de jugadores

[Volver al README](../README.md).

## Proyección de jugadores para la temporada siguiente

`src/proyeccion.py` proyecta los goles por 90 minutos, los minutos y los goles totales de cada jugador. La página muestra solo los goles por 90 ("Comparar jugadores", dentro de Goleadores), porque en goles totales el modelo no supera a las bases. La especificación y la regla para aceptar cada parte quedaron escritas en el archivo antes de medir (commit `7bf1228`).

La tasa es `(goles + 27 × promedio de su puesto) / (partidos de 90 minutos + 27)`: con pocos minutos queda cerca de su puesto. El 27 se elige cada año con las temporadas anteriores (40 en 2020 y 27 desde 2021).

Goles de cada jugador en la temporada, dados sus minutos. Validación móvil 2020–2025: 1.859 casos, sin arqueros. Menos es mejor:

| | Log loss (Poisson) | Binomial negativa | Error absoluto | Modelo − base, log loss (IC 95 %) |
|---|---|---|---|---|
| **Modelo** | **1.3386** | **1.3206** | **1.019** | |
| Promedio del puesto | 1.4593 | 1.3830 | 1.163 | −0.121 [−0.169, −0.078] |
| Promedio histórico del jugador | 1.4286 | 1.3793 | 1.134 | −0.090 [−0.129, −0.057] |
| Su última temporada | 1.6380 | 1.4595 | 1.375 | −0.299 [−0.402, −0.221] |
| Modelo de goleadores actual, llevado a 90 minutos | 1.4226 | 1.3669 | 1.098 | −0.084 [−0.116, −0.054] |

Los intervalos salen de sortear jugadores completos. En defensas y en quienes tenían menos de 900 minutos, el modelo no le gana con claridad al promedio del puesto.

Ninguna variable pasó la regla (intervalo completo bajo 0 y mejora en 4 de 6 temporadas):

| Se agrega | Diferencia (IC 95 %) | Mejora en |
|---|---|---|
| Forma reciente | +0.0016 [−0.0010, +0.0042] | 1 de 6 |
| Tiros al arco, corregidos por año | −0.0138 [−0.0300, +0.0031] | 5 de 6 |
| … con 2021–2024 como "sin dato" de tiros | −0.0047 [−0.0195, +0.0105] | 4 de 6 |
| … sin las temporadas 2021–2024 | −0.0128 [−0.0479, +0.0219] | 3 de 3 |
| Edad | +0.0016 [−0.0031, +0.0062] | 4 de 6 |
| Fuerza del equipo | 0 (nunca se eligió usarla) | 0 de 6 |
| Época del año, toda la liga | +0.0003 [−0.0002, +0.0007] | 4 de 6 |
| Época del año por jugador | entre +0.0001 y +0.0059, según cuánto se acerca a cero | 0 a 2 de 6 |

2026 se midió una vez, al final, y es una prueba ya mirada: modelo 1.3555, promedio del puesto 1.4460, histórico 1.4357, última temporada 1.5422, goleadores actual 1.3819. A este último no le gana con claridad: −0.026 [−0.085, +0.031].

**Goles totales.** Se evalúa a todos los que jugaron el año anterior, también a los que no volvieron a Primera, que cuentan con 0 (985 de 2.620). Con los mismos minutos proyectados, el modelo no le gana con claridad al promedio histórico en 2020–2025 (−0.006 [−0.018, +0.006]) y en 2026 no le gana al puesto, al histórico ni al modelo actual. Los minutos se proyectan aparte: error de 565 contra 635 al repetir los del año anterior.

**Rango del 80 %.** En los que siguieron, el de los goles totales acertó 86,1 % en 2020–2025 y 83,9 % en 2026. Acierta más de 80 % porque los goles son números enteros; repartiendo los bordes, 78,8 % y 76,4 %. El de los minutos acertó 80,0 % y 77,7 %. Con menos de 900 minutos en las últimas tres temporadas, o sin jugar en la última, se muestra "pocos datos".

**Rango de los goles por 90.** Al principio usaba la misma dispersión para todos. Ahora junta lo que falta saber por el historial, `1 / (goles + 27 × promedio del puesto)`, con la variación de un año a otro. La regla quedó escrita antes de medir (commit `236098a`). Jugadores de campo con 900 minutos previos o más, 2020–2025; acierto del 80 % repartiendo los bordes:

| | Casos | Log loss, nuevo − anterior (IC 95 %) | Acierto anterior | Acierto nuevo |
|---|---|---|---|---|
| **Todos** | 1.437 | **−0.0108 [−0.0168, −0.0049]** | 80,4 % | 79,4 % |
| 900–2.000 minutos | 312 | −0.0079 [−0.0177, +0.0020] | 79,7 % | 79,5 % |
| 2.000–5.000 minutos | 587 | −0.0143 [−0.0245, −0.0043] | 81,1 % | 80,1 % |
| Más de 5.000 minutos | 538 | −0.0086 [−0.0185, +0.0005] | 79,9 % | 78,6 % |
| Defensas | 568 | −0.0034 [−0.0128, +0.0046] | 76,9 % | 77,4 % |
| Medios | 606 | −0.0000 [−0.0056, +0.0055] | 79,3 % | 78,4 % |
| Delanteros | 263 | −0.0514 [−0.0720, −0.0313] | 90,3 % | 86,2 % |

Mejora en 6 de 6 temporadas, casi todo por los delanteros. En 2026, prueba ya mirada, el log loss queda igual: +0.0002 [−0.0158, +0.0172].

La probabilidad de que un jugador tenga mejor tasa que otro sale de comparar sus dos distribuciones (`prob_mejor`), suponiéndolas independientes. La página hace la misma cuenta: en los 23.220 pares coincide con Python, y contra una simulación de 200.000 sorteos la mayor diferencia es de 0,4 puntos.

**Qué mide ese 79,4 %.** La barra de la página es el rango del 80 % del nivel de un jugador: la tasa que tendría si jugara muchísimos partidos. El nivel no se observa, así que la barra no se puede comprobar directamente. Lo que se midió son los goles de cada temporada: dados los minutos, el 79,4 % cayó en un rango del 80 % que suma al del nivel el azar de un año (binomial negativa). Los goles por 90 de un solo año quedan fuera de la barra mucho más seguido, y eso no es un error.

**Aviso de goles poco comunes.** La página avisa si los goles de 2026 fueron raros para los minutos que jugó: con media `tasa × minutos / 90` y la forma de cada jugador, la probabilidad de esos goles o más, o de esos o menos, es menor que 10 % (`goles_raros`). Les pasa a 10 de los 216 con proyección: 8 hicieron más de lo esperable y 2, menos. La tasa ya incluye los goles de 2026, así que el aviso es prudente. Antes se comparaban los goles por 90 con la barra y salía en 135, porque la barra no cuenta el azar de un año.

Reproduce con `python src/proyeccion.py validar`, `final`, `rango` y `proyectar`.
