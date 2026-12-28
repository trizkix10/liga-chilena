# Revisión del modelo v2

[Volver al README](../README.md). Más: [el modelo y sus pruebas](modelo.md), [el plan de esta revisión](plan-revision-modelo.md).

Diciembre de 2026. El [plan](plan-revision-modelo.md) se escribió y guardó antes de medir. Aquí están todos los resultados, también los que no favorecen al modelo. **No se cambió ninguna fuerza, parámetro ni regla.**

**En una frase:** los cálculos son correctos y no usan el futuro; el modelo le gana a repetir siempre los mismos porcentajes, pero no hay pruebas de que le gane a un Elo, y antes de empezar un torneo se muestra demasiado seguro de quién será campeón o bajará.

**Lo que esto no demuestra.** Son 958 partidos de 2023 a 2026 que ya se habían mirado al construir el modelo. La primera prueba independiente es el registro del torneo 2027.

## Resultados

| Prueba | Resultado | ¿Pasó? | En palabras simples |
|---|---|---|---|
| a) Repetir lo publicado | Las tablas de [modelo.md](modelo.md), [registro.md](registro.md) y [jugadores.md](jugadores.md) salen iguales | Sí | Las cifras publicadas son las que da el código |
| a) El mismo modelo, programado aparte | 18.240 cruces en 76 días; diferencia máxima de 0,00007 en probabilidad (límite: 0,001) | Sí | Dos programas distintos llegan a lo mismo |
| b) 200 torneos simulados, fuerzas que no cambian | Rango del 80 % de los puntos: contiene el 78,6 % | Sí | Si los equipos no cambiaran entre un año y otro, la proyección diría la verdad |
| b) 200 torneos simulados, fuerzas que cambian entre torneos | El mismo rango contiene el 66,0 % (límite: 75 a 85 %) | **No** | Como los equipos sí cambian, la proyección es demasiado segura |
| c) Resultados futuros absurdos (15-0) | 113, 152 y 163 predicciones anteriores a tres fechas: idénticas | Sí | El modelo no mira el futuro |
| c) Resultados mezclados al azar, 20 veces | La ventaja desaparece: +0,0078 en promedio | Sí | La ventaja no es un error de la prueba |
| P1) Contra las frecuencias históricas | −0,0271 [−0,0432, −0,0113], p = 0,005 | Sí | Le gana a decir siempre lo mismo |
| P2) Contra Elo | −0,0049 [−0,0129, +0,0030], p = 0,67 | No demostrado | Puede que sean igual de buenos |
| P3) Contra un Poisson simple | −0,0088 [−0,0183, +0,0001], p = 0,21 | No demostrado | Parece mejor, falta para asegurarlo |
| P4) Contra sí mismo sin el ajuste Dixon-Coles | −0,0016 [−0,0052, +0,0020], p = 0,74 | No demostrado | El ajuste casi no cambia el error |
| P5) Calibración | Pendiente 0,91 [0,62, 1,22], p = 0,74 | Sí | Lo que dice se parece a lo que pasa |

P1 a P4 son diferencias de log loss (negativo: gana el modelo), con intervalo del 95 % por días completos. Los valores p están corregidos con Holm, porque son cinco pruebas. "No demostrado" no significa "peor".

## Calibración

![Lo que dijo el modelo contra lo que pasó, en seis tramos: dijo 18 y pasó 21 %; 25 y 23 %; 35 y 37 %; 45 y 42 %; 54 y 62 %; 64 y 61 %](calibracion.svg)

El único tramo fuera de su intervalo es el de 50 a 60 %: esos favoritos ganaron más de lo que decía. Entre seis tramos, que uno quede fuera puede ser azar. Faltan dos tramos con muy pocos casos: menos de 10 % (1) y 70 a 80 % (6).

- **Campeón y descenso:** antes de empezar, el modelo le daba al que fue campeón 1 % (Huachipato 2023), 32 % (Colo-Colo 2024), 2 % (Coquimbo Unido 2025) y 18 % (Colo-Colo 2026). Con cuatro torneos no se puede concluir.
- **Goleadores 2026:** log loss 0,116 contra 0,147 de dar a todos lo mismo.
- **Córners:** el rango probable acertó en el 83,9 % de los casos de 2026. **Goles de jugadores:** 79,8 % en 2026, con un rango que promete 80 %.

## Lo que falló: la proyección antes de empezar

La simulación usa las fuerzas calculadas como si fueran exactas y no cambiaran más. Al simular torneos en que cada equipo conserva el 70 % de su fuerza de un año a otro, los favoritos salen inflados:

| Antes de empezar, el modelo dijo | Campeón: pasó | Descenso: pasó |
|---|---|---|
| 20 a 40 % (27 % en promedio) | 16 % (203 casos) | 23 % (517 casos) |
| 40 a 60 % (46 a 48 % en promedio) | 28 % (40 casos) | 35 % (153 casos) |
| Menos de 2 % (0,7 a 0,8 % en promedio) | 1,3 % (1.418 casos) | 2,3 % (691 casos) |

El 70 % es un supuesto de esta revisión: es el mismo valor que usa el modelo al empezar un torneo. Los torneos reales apuntan a lo mismo: en 2023–2026, 43 de 64 equipos (67 % [55 %, 77 %]) terminaron dentro de su rango del 80 %. Esa cuenta se agregó después del plan, así que es exploratoria, y los equipos de un torneo no son independientes.

**Qué hacer.** Con el modelo congelado, nada en el cálculo. Los porcentajes de campeón y descenso antes de la primera fecha se leen como un orden, no como una probabilidad exacta. Para una versión siguiente, lo razonable es que cada torneo simulado parta de fuerzas algo distintas.

## Contra otros modelos

| 2023–2026, 958 partidos | Log loss | RPS | Brier | Acierto |
|---|---|---|---|---|
| **v2** | **1,0339** | **0,2240** | **0,6212** | 47,0 % |
| v2 sin Dixon-Coles | 1,0355 | 0,2242 | 0,6223 | 47,0 % |
| Elo | 1,0388 | 0,2247 | 0,6241 | 46,9 % |
| Poisson simple | 1,0427 | 0,2261 | 0,6259 | 47,5 % |
| Frecuencias históricas | 1,0610 | 0,2328 | 0,6407 | 46,3 % |

Sorteando temporadas completas, la ventaja sobre las frecuencias va de −0,0382 a −0,0115 y sobre Elo, de −0,0111 a +0,0012. Son solo cuatro temporadas: es orientativo.

**Cuánto falta para demostrar una ventaja como la observada** (80 % de potencia, al 5 %): contra las frecuencias, 675 partidos (2,8 torneos); contra el Poisson simple, 2.105 (8,8); contra Elo, 5.209 (21,7); por el ajuste Dixon-Coles, 9.694 (40,4). **Un torneo no alcanza para ninguna:** si en 2027 le va mal o bien, por sí solo no dirá mucho.

## Supuestos

Con los goles esperados antes de cada partido, ninguno se aleja más de lo que explica el azar, después de corregir por doce comparaciones.

- **Goles:** la varianza es 1,000 ± 0,074 veces la media, como en una distribución de Poisson.
- **Empates:** hubo 213 y se esperaban 227. **0-0:** 48 contra 62. **1-1:** 95 contra 106. Los tres por debajo; conviene volver a mirarlos en 2027.
- **Localía:** cambia bastante por año. Por cada gol de la visita, el local hizo 1,11 en 2023 y 1,41 en 2025. El modelo usa una sola, que se mueve de a poco.
- **Ascendidos:** entre los ocho de 2023–2026 sumaron 1,7 puntos menos de lo esperado. No hay un sesgo visible.

**Sensibilidad.** Cambiar de a uno la vida media (180 a 730 días), el ridge (1 a 10), el 0.7 (0.5 a 1) o los 15 partidos (5 a 30) mueve el log loss entre −0,0014 y +0,0028, y los 16 intervalos incluyen el 0. El resultado no depende de haber elegido un valor exacto. No se eligió ninguno nuevo.

## Qué dicen los artículos

Se leyó el texto completo de los seis.

| Artículo | En qué coincidimos | En qué no |
|---|---|---|
| [Ley, Van de Wiele y Van Eetvelde (2019)](https://arxiv.org/abs/1705.09575). 10 modelos en 3.300 partidos de la Premier League | Mejor los que usan los goles que los que usan solo el resultado. Su mejor vida media es de 360 a 390 días; aquí es de 365 | Les va mejor con una sola fuerza por equipo (RPS 0,1953) que con ataque y defensa (0,1961). Aquí van las dos |
| [Wheatcroft (2019)](https://arxiv.org/abs/1908.08980). Qué medida distingue mejor un buen pronóstico | Recomienda el log loss sobre el RPS y el Brier. Aquí es la medida principal | — |
| [Heuer y Rubner (2009)](https://arxiv.org/abs/0803.0614). Bundesliga | Las fuerzas cambian sobre todo entre temporadas y no durante el torneo. Tras 34 fechas acercan la diferencia de gol al promedio por 0,71; aquí, 0.7. Hacia la fecha 14 pesan lo mismo la fuerza y el azar; aquí la rueda es de 15 | Ese cambio entre temporadas es justo lo que nuestra simulación no incluye |
| [Van Eetvelde, Hvattum y Ley (2021)](https://arxiv.org/abs/2101.10597). Tabla final de ligas interrumpidas | Simulan los partidos que faltan con las fuerzas ya calculadas (100.000 veces) | Reconocen que funciona peor si el torneo recién empieza. La página proyecta incluso antes |
| [Michels, Ötting y Karlis (2023)](https://arxiv.org/abs/2307.02139). Dixon-Coles en ligas femeninas | Mismo ajuste de 0-0, 1-0, 0-1 y 1-1. Encuentran menos 0-0 que lo esperado, como en Chile (ρ = +0,16) | Dicen que en el fútbol masculino lo habitual es lo contrario: más 0-0. Chile sería una excepción, y aquí no está demostrada (P4) |
| [Benz y Lopez (2021)](https://arxiv.org/abs/2012.14949). Localía en 17 ligas europeas | Los goles del local y de la visita casi no se relacionan entre sí (−0,16 a 0,07; aquí +0,01). La localía varía según la liga | No hay ligas sudamericanas: su tamaño no se puede trasladar a Chile |

No se pudo leer el artículo original de Dixon y Coles (1997): no está abierto. Lo que se dice de él sale de los que lo citan.

## Lo que no se puede saber todavía

- Si el modelo será mejor que las frecuencias en 2027: estos datos ya estaban mirados.
- Si es mejor o peor que Elo: harían falta unos 22 torneos.
- Si acierta los porcentajes de campeón y descenso en torneos reales: hay cuatro.
- Cuánto cambian de verdad las fuerzas entre torneos en Chile: el 70 % es un supuesto.
- Si las amarillas sirven: se decide al terminar 2027, con la [regla ya escrita](registro.md#registro-de-córners-y-amarillas).

## Cómo repetirla

Con la base cargada y el entorno activado. No escribe en la base; `medir` rehace el gráfico.

```bash
python src/revision.py independiente
python src/revision.py simular
python src/revision.py fugas
python src/revision.py medir
python src/revision.py sensibilidad
```

Detalles que conviene saber: las fuerzas simuladas tienen la dispersión de las de 2026 aumentada en 25 %, porque el ridge las achica; la calibración (P5) usa 1.000 sorteos por días; y la localía, las fuerzas y ρ simuladas se recuperan sin sesgo (error típico de 0,09 en ataque y defensa).
