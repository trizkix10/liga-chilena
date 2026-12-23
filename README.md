# LA CABAPIO

**El fútbol chileno, partido a partido y con datos**

**Página:** https://trizkix10.github.io/liga-chilena/

Predice partidos de la Primera División de Chile, simula el campeonato en curso y proyecta el torneo siguiente.

- **Partidos:** probabilidad de victoria local / empate / visita, goles esperados y probabilidad de cada marcador.
- **Campeonato:** probabilidad de salir campeón, terminar top 3 o descender (Monte Carlo, 10.000 simulaciones).
- **Goleadores:** tabla de la temporada (goles, penales, partidos y rachas) y, en el Cruce, los 3 jugadores de cada equipo con más probabilidad de marcar.
- **Próximo torneo:** proyección completa del torneo 2027, hasta que se publique su fixture.
- **Registro:** cada predicción se guarda antes del partido y la página muestra cómo le ha ido al modelo.

## Cómo funciona

1. **Datos:** resultados 2017–2021 desde [chile-primera-historica](https://github.com/miguelcarcamov/chile-primera-historica), 2022–2024 desde [API-Football](https://www.api-football.com/) y 2025–2026 desde la API pública de ESPN. Se guardan en PostgreSQL (Docker) o, si no configuras `DATABASE_URL`, en SQLite (`data/liga.db`).
2. **Unificación de nombres:** cada fuente escribe distinto a los equipos (`Colo Colo` / `Colo-Colo`); `src/nombres.py` los normaliza y avisa cuando aparece un nombre que no conoce.
3. **Modelo Dixon-Coles con ridge** (`src/modelo.py`):
   - Goles esperados: `λ_local = exp(base + localía + ataque_local + defensa_visita)` y `λ_visita = exp(base + ataque_visita + defensa_local)`.
   - Los partidos recientes pesan más: peso `0.5^(días / 365)` (vida media de 1 año).
   - **Ridge:** se resta `3 · Σ(ataque² + defensa²)` a la verosimilitud. Así un equipo con pocos partidos no queda con una fuerza infinita (el modelo anterior llegó a dar 0 % de probabilidad a un resultado que ocurrió).
   - **Corrección de Dixon-Coles:** `P(x, y) = τ(x, y) · Poisson(x; λ_local) · Poisson(y; λ_visita)`, con `τ(0,0) = 1 − λ_local·λ_visita·ρ`, `τ(0,1) = 1 + λ_local·ρ`, `τ(1,0) = 1 + λ_visita·ρ`, `τ(1,1) = 1 − ρ` y `τ = 1` en el resto. En la liga chilena ρ ≈ +0.16: hay menos 0-0 y 1-1, y más 1-0 y 0-1, de lo que da un Poisson simple.
   - **Ascendidos:** a los equipos que juegan el torneo actual y no jugaron el anterior, el ridge los acerca al promedio de los 4 más débiles del torneo anterior, y no a 0, hayan debutado o no. Uno sin partidos en la base parte justo ahí; uno con historia parte de ahí y se aleja según cuánto pesen sus partidos.
4. **Simulación:** se sortea el marcador de cada partido pendiente desde la matriz de Dixon-Coles, miles de veces, y se cuentan las posiciones finales. Los partidos postergados (PST) o sin fecha (TBD) cuentan como pendientes; los ganados por secretaría (AWD, WO) cuentan en la tabla pero no entrenan el modelo.
5. **Página sin servidor** (`web/index.html`): repite el cálculo del modelo en JavaScript para que el Cruce funcione con cualquier par de equipos. `src/exportar.py` guarda en `web/datos.js` las probabilidades que calcula Python para los partidos pendientes; al cargar, la página compara las suyas y avisa en la consola si no coinciden. La página también marca lo que ya está decidido por puntos (por ejemplo, un campeón matemático) y avisa si hay partidos con fecha pasada sin resultado.
   - **Porcentajes:** local, empate y visita se muestran en enteros que siempre suman 100: se redondea hacia abajo y los puntos que faltan van a los que tienen el decimal más alto. Es solo lo que se lee: el modelo, la API, el registro y la comparación con Python usan los valores exactos.
   - **Compartir:** el botón del Cruce dibuja en el navegador una imagen del pronóstico que se ve, vertical (1080 x 1920) o cuadrada (1080 x 1080), con los mismos números de la página. En el celular abre el menú de compartir; si el navegador no lo permite, la descarga. "Copiar link" copia una dirección que abre ese cruce, por ejemplo `?local=colo-colo&visita=u-de-chile`; si un equipo no existe o no está en el torneo, se abre el cruce de siempre.

6. **Goleadores** (`src/goleadores.py`): ESPN entrega cada gol (jugador, equipo, minuto, penal, autogol) y la planilla de cada partido (titulares y cambios). Para cada jugador:
   - `goles esperados = λ del equipo (Dixon-Coles) × parte × p_juega` y `P(marcar) = 1 − exp(−goles esperados)`.
   - `parte = (G + α · prior) / (GT + α)`: G son sus goles para ese equipo y GT los goles del equipo en los partidos que jugó, ambos con el peso `0.5^(días / 365)` del modelo, contado desde el último partido jugado: sin partidos nuevos, la probabilidad no cambia. El prior es la parte típica de su puesto (arquero, defensa, medio, delantero o suplente) y α = 20, así que con 1 o 2 goles la parte queda cerca de la de su puesto.
   - `p_juega` depende de cuántos de los últimos 5 partidos de su equipo jugó (0,84 si jugó los 5; 0,08 si no jugó ninguno). Quien no jugó ninguno de los últimos 5 no aparece en las listas.
   - Sin autogoles. Los goles de penal cuentan y se muestran aparte. No considera alineaciones, lesiones ni suspensiones.

### Evaluación (entrenado 2017–2025, probado en los 238 partidos jugados de 2026)

**Estática** (entrena una vez y predice toda la temporada):

| Modelo | Log loss | Brier | RPS | Acierto | ECE |
|---|---|---|---|---|---|
| **Dixon-Coles + ridge** | **1.030** | **0.619** | **0.223** | **52.1%** | 0.026 |
| Poisson anterior (GLM) | 1.039 | 0.626 | 0.225 | 49.2% | 0.043 |
| Base (frecuencias históricas) | 1.052 | 0.634 | 0.231 | 47.9% | 0.029 |

**Móvil** (antes de cada día de partidos reentrena con todo lo jugado hasta ese día, como la página):

| Modelo | Log loss | Brier | RPS | Acierto | ECE |
|---|---|---|---|---|---|
| **Dixon-Coles + ridge** | **1.026** | **0.616** | **0.222** | 48.3% | 0.033 |
| Poisson anterior (GLM) | 1.035 | 0.621 | 0.224 | 48.7% | 0.054 |
| Base (frecuencias históricas) | 1.052 | 0.634 | 0.231 | 47.9% | 0.028 |

Más bajo es mejor, salvo en el acierto. El ridge (3) se eligió con las temporadas 2023–2025, sin mirar 2026. Ejecuta `python src/modelo.py evaluar` para reproducir las tablas, o `python src/comparar.py` para la comparación completa (también Elo y combinaciones).

### Evaluación de los goleadores (2026, sin datos del futuro)

Antes de cada partido de 2026 se recalcula todo con lo jugado hasta ese momento (también el λ de Dixon-Coles) y se predice si marca cada jugador del plantel (los que jugaron por el equipo en los 365 días previos), no solo los de la planilla de ese partido: la página no conoce las alineaciones. α y `p_juega` se midieron en la segunda mitad de 2025.

| Modelo | Log loss | Brier |
|---|---|---|
| **λ × parte suavizada × p_juega** | **0.116** | **0.029** |
| Igual, sin ajuste por los últimos 5 partidos | 0.147 | 0.034 |
| Base: parte de los goles de 2025 | 0.156 | 0.033 |
| Base: misma probabilidad para todos | 0.147 | 0.032 |

17.461 pares jugador-partido; 582 de las 594 veces que alguien marcó caen dentro del plantel previsto (las otras 12 son de jugadores sin partidos previos en ese equipo). Reproduce con `python src/goleadores.py evaluar`.

> **Nota sobre la vida media:** la vida media de 365 días no se eligió a ciegas respecto de 2026. Con 2023–2025 la mejor era 120 días, pero en 2026 rindió peor, y se mantuvo el valor que ya tenía el proyecto. Por eso las cifras de 2026 del modelo elegido pueden ser algo optimistas. Las mejoras sobre el modelo anterior son pequeñas en la evaluación estática; la ganancia clara es que el modelo ya no da probabilidades extremas a los equipos con pocos partidos.

### Corrección: hacia dónde acerca el ridge a los ascendidos

El ridge acercaba a todos los equipos a 0, que es la fuerza de un equipo promedio. Un ascendido con partidos muy antiguos quedaba ahí: los 45 de San Luis (2017 y 2018) pesan hoy lo mismo que 0,11 partidos recientes. En cambio, uno sin ningún partido partía como los 4 más débiles. Ahora los dos parten del mismo lugar.

Es una corrección de lógica, no una mejora: en 2023–2025 el error no cambia de forma medible. Δ es la diferencia de log loss contra acercarlos a 0 (negativo = mejor), con intervalo bootstrap del 95 % por fecha.

| 2023–2025 | Hacia 0 | Hacia los 4 más débiles | Δ [IC 95 %] |
|---|---|---|---|
| Móvil, total (720 partidos) | 1.0395 | 1.0393 | −0.0003 [−0.0017, +0.0012] |
| — solo con ascendidos (174) | 0.9923 | 0.9911 | −0.0011 [−0.0072, +0.0051] |
| Estática, total | 1.0614 | 1.0617 | +0.0003 [−0.0006, +0.0012] |
| — solo con ascendidos | 0.9926 | 0.9938 | +0.0012 [−0.0026, +0.0051] |

Reproduce con `python src/experimentos.py ascendidos`. Las secciones que siguen, salvo la de `REGRESION`, se midieron antes de esta corrección, y sus comandos siguen usando el modelo de entonces.

### Más historia: temporadas 2017–2021

Mismo modelo y mismos parámetros; solo se agregan 1.132 partidos de entrenamiento. Δ es la diferencia de log loss contra entrenar desde 2022 (negativo = mejor), con intervalo bootstrap del 95 % que remuestrea fechas completas.

| Prueba | Partidos | Desde 2022 | Desde 2017 | Δ [IC 95 %] |
|---|---|---|---|---|
| Validación 2023–2025, móvil | 720 | 1.0429 | 1.0395 | −0.0034 [−0.0082, +0.0014] |
| — solo con ascendidos | 174 | 0.9910 | 0.9923 | +0.0013 [−0.0078, +0.0103] |
| Validación 2023–2025, estática | 720 | 1.0725 | 1.0614 | −0.0111 [−0.0188, −0.0036] |
| — solo con ascendidos | 174 | 0.9905 | 0.9926 | +0.0021 [−0.0139, +0.0173] |
| 2026, móvil | 238 | 1.0275 | 1.0256 | −0.0019 [−0.0043, +0.0003] |
| — solo con ascendidos | 58 | 1.0140 | 1.0086 | −0.0055 [−0.0134, +0.0003] |
| 2026, estática | 238 | 1.0305 | 1.0338 | +0.0033 [−0.0040, +0.0107] |
| — solo con ascendidos | 58 | 1.0275 | 1.0456 | +0.0181 [−0.0105, +0.0457] |

La mejora es pequeña: solo en la validación estática el intervalo queda completo bajo cero. Casi toda viene de 2023 (1.0951 a 1.0868 en modo móvil), cuando había una sola temporada previa. En los partidos con ascendidos no hay mejora demostrada. 2026 es una prueba ya mirada en experimentos anteriores. Reproduce con `python src/experimentos.py historia` y `python src/experimentos.py historia-probar`.

### Primera B y Copa Chile: no mejoraron el modelo

`src/divisiones.py` entrena Primera, Primera B (2.251 partidos) y los cruces de Copa Chile entre ambas (355), de 2017 a 2026, con los mismos hiperparámetros y un parámetro extra: la diferencia de nivel. Un ascendido llega así con la fuerza que mostró en Primera B, en vez del promedio de los 4 más débiles.

El ridge acerca a cada equipo al centro de su división y no al de Primera: `3 · Σ[(ataque + nivel·s)² + (defensa − nivel·s)²]`, donde `s` es la parte (con peso temporal) de sus partidos que jugó estando en Primera B. El nivel no lleva penalización y sale de la Copa Chile y de los equipos que subieron o bajaron. Con todos los datos, el equipo medio de Primera le saca 0,66 goles al de Primera B en cancha neutral (IC 95 %: 0,50 a 0,82).

El criterio se fijó antes de medir: adoptarlo si en 2023–2025 bajaba el log loss de los partidos con ascendidos en modo móvil y en estático, sin empeorar el total. Δ es contra el modelo actual (negativo = mejor), con intervalo bootstrap del 95 % por fecha.

| 2023–2025 | Total (720), móvil | Con ascendidos (174), móvil | Total, estática | Con ascendidos, estática |
|---|---|---|---|---|
| Modelo actual (log loss) | 1.0395 | 0.9923 | 1.0614 | 0.9926 |
| **Dos divisiones (principal)** | +0.0011 [−0.0058, +0.0080] | +0.0039 [−0.0196, +0.0275] | +0.0003 [−0.0065, +0.0071] | +0.0221 [−0.0002, +0.0451] |
| Variante: ridge hacia un solo centro | +0.0027 [−0.0051, +0.0102] | +0.0075 [−0.0198, +0.0346] | +0.0026 [−0.0047, +0.0101] | +0.0278 [+0.0015, +0.0548] |
| Variante: sin Copa Chile | +0.0019 [−0.0044, +0.0081] | +0.0045 [−0.0180, +0.0268] | +0.0036 [−0.0029, +0.0102] | +0.0254 [+0.0025, +0.0489] |
| Variante: ρ solo con Primera | −0.0006 [−0.0071, +0.0059] | +0.0037 [−0.0196, +0.0268] | −0.0007 [−0.0074, +0.0060] | +0.0209 [−0.0014, +0.0438] |

| 2026 (prueba ya mirada) | Total (238), móvil | Con ascendidos (58), móvil | Total, estática | Con ascendidos, estática |
|---|---|---|---|---|
| Modelo actual (log loss) | 1.0256 | 1.0086 | 1.0338 | 1.0456 |
| **Dos divisiones (principal)** | −0.0017 [−0.0138, +0.0101] | +0.0037 [−0.0230, +0.0321] | −0.0057 [−0.0211, +0.0094] | −0.0130 [−0.0553, +0.0326] |
| Variante: ridge hacia un solo centro | −0.0026 [−0.0144, +0.0090] | +0.0037 [−0.0220, +0.0294] | −0.0073 [−0.0198, +0.0047] | −0.0148 [−0.0391, +0.0104] |
| Variante: sin Copa Chile | +0.0000 [−0.0127, +0.0124] | +0.0103 [−0.0194, +0.0413] | −0.0038 [−0.0189, +0.0113] | −0.0079 [−0.0517, +0.0399] |
| Variante: ρ solo con Primera | −0.0026 [−0.0109, +0.0054] | −0.0023 [−0.0257, +0.0217] | −0.0075 [−0.0193, +0.0038] | −0.0194 [−0.0599, +0.0223] |

No cumplió el criterio, así que el modelo, la página y la proyección 2027 siguen igual. Son solo 8 ascendidos en cuatro años y los intervalos son anchos: esto no demuestra que la Primera B no sirva, solo que aquí no se vio una mejora. Reproduce con `python src/experimentos.py divisiones`, `python src/experimentos.py divisiones-probar` y `python src/divisiones.py` (nivel, ascendidos uno por uno y proyección 2027 con ambos modelos).

### Acercar las fuerzas al promedio al proyectar un torneo

La proyección de un torneo completo multiplica las fuerzas por `REGRESION = 0.7` (`src/prediccion_2027.py`), porque entre temporadas cambian los planteles. Se comparó con no hacerlo (1.0), proyectando cada torneo con lo jugado antes de empezar. El criterio, fijado antes de medir: usar 1.0 solo si en 2023–2025 bajaban el log loss estático y el error en puntos de todos los equipos.

| | 0.7 | 1.0 | Diferencia [IC 95 %] |
|---|---|---|---|
| **2023–2025:** log loss estático (720 partidos) | 1.0581 | 1.0630 | +0.0049 [+0.0002, +0.0096] |
| Error medio en puntos, 48 equipos | 9.58 | 9.65 | +0.07 |
| Error medio en puntos, 6 ascendidos | 7.42 | 6.34 | −1.08 |
| **2026 (prueba ya mirada):** log loss estático (238 partidos) | 1.0291 | 1.0299 | +0.0009 [−0.0073, +0.0095] |
| Error medio en puntos, 16 equipos | 6.47 | 6.45 | −0.02 |

1.0 no cumplió ninguna de las dos condiciones, así que se mantiene 0.7. Reproduce con `python src/experimentos.py regresion` y `python src/experimentos.py regresion-probar`.

### Experimentos que no cambiaron el modelo (diciembre de 2026)

Estos experimentos entrenaron con datos desde 2022, antes de agregar 2017–2021. Se probaron alternativas eligiendo todo con 2023–2025 en modo móvil (720 partidos) y midiendo una sola vez en 2026 (238 partidos). Δ es la diferencia de log loss contra el modelo actual (negativo = mejor), con intervalo bootstrap del 95 % que remuestrea fechas completas.

| Validación 2023–2025, móvil | Log loss | RPS | Δ log loss [IC 95 %] |
|---|---|---|---|
| **Modelo actual** (vida media 365, ridge 3) | 1.0429 | 0.2268 | — |
| Parámetro `ascenso` | 1.0437 | 0.2270 | +0.0008 [−0.0030, +0.0047] |
| Ascendido hereda de un descendido (Smit et al., 2020) | 1.0402 | 0.2257 | −0.0026 [−0.0077, +0.0023] |
| Ridge de los ascendidos hacia δ = 0.15 | 1.0426 | 0.2266 | −0.0003 [−0.0027, +0.0022] |
| Vida media 120, ridge 5 | 1.0357 | 0.2243 | −0.0072 [−0.0152, +0.0007] |
| Vida media 90, ridge 8, δ = 0.15 (**candidato**) | 1.0325 | 0.2233 | −0.0104 [−0.0204, −0.0004] |
| Pi-ratings (Constantinou y Fenton, 2013) | 1.0370 | 0.2243 | −0.0059 [−0.0198, +0.0078] |
| Elo | 1.0355 | 0.2239 | −0.0074 [−0.0220, +0.0070] |

| Prueba 2026 | Log loss actual | Log loss candidato | Δ [IC 95 %] |
|---|---|---|---|
| Móvil | 1.0262 | 1.0355 | +0.0093 [−0.0033, +0.0217] |
| Estática | 1.0305 | 1.0443 | +0.0138 [+0.0018, +0.0257] |

El candidato ganó en la validación, pero en 2026 no lo confirmó y en modo estático (el que se parece a proyectar un torneo completo) empeoró con claridad, así que el modelo sigue igual. Combinar el candidato con Elo (60/40) bajó la validación a 1.0301, pero no da marcadores, que la simulación y los goleadores necesitan. Limitación: 2026 ya se había mirado al mantener la vida media de 365 días, lo que favorece al modelo actual en esa prueba. "Modelo actual" es el de antes de corregir la referencia de los 4 más débiles al inicio del torneo: con la corrección la validación queda igual (1.0429) y 2026 móvil pasa de 1.026 a 1.028. Reproduce con `python src/experimentos.py validar` y `python src/experimentos.py probar`.

### Córners, amarillas y tapadas: ¿se pueden predecir?

`src/conteos.py` estima cuántos córners, amarillas y tapadas tendrá cada equipo, con equipo, rival y localía, acercado al promedio de la liga y con más peso a lo reciente. Las tapadas salen de los tiros al arco del rival. La especificación principal y la regla para publicar quedaron escritas en ese archivo antes de medir: hay que ganarles en log loss al promedio de la liga y al del equipo en 2021–2025, con el intervalo ajustado por mirar tres estadísticas (98,33 %), y repetirlo en 2026, que se midió una sola vez. **En la página van solo los córners**, en Cruce; amarillas y tapadas quedan como estadística.

Diferencia de log loss contra cada base (negativo = mejor el modelo), con intervalo del 95 % por fechas completas:

| | 2021–2025, liga | 2021–2025, equipo | 2026, liga | 2026, equipo | ¿Cumple la regla? |
|---|---|---|---|---|---|
| Córners | −0,0188 [−0,0256, −0,0117] | −0,0149 [−0,0204, −0,0094] | −0,0162 [−0,0363, +0,0036] | −0,0133 [−0,0266, +0,0000] | sí |
| Amarillas (sin árbitro) | −0,0041 [−0,0070, −0,0012] | −0,0060 [−0,0101, −0,0020] | −0,0122 [−0,0188, −0,0052] | −0,0046 [−0,0150, +0,0059] | sí, por poco |
| Tapadas | −0,0049 [−0,0115, +0,0020] | −0,0056 [−0,0116, +0,0004] | −0,0035 [−0,0192, +0,0133] | −0,0101 [−0,0299, +0,0095] | no |

Error absoluto medio en 2026 (modelo / liga / equipo): córners 2,153 / 2,231 / 2,209; amarillas 1,064 / 1,086 / 1,065; tapadas 1,506 / 1,528 / 1,522. La ventaja es chica en las tres.

- **Amarillas**: ESPN no suma al equipo la amarilla que ya tenía un expulsado. Se agrega con la lista de jugadas (347 en 4.630 registros de equipo y partido, ninguno sin resolver). Conocer al árbitro mejora el log loss en 2021–2025 (−0,0061 [−0,0085, −0,0036]); en 2026 la mejora no es clara (−0,0023 [−0,0065, +0,0021]).
- **Tapadas**: quedan fuera 23 registros con más tapadas que tiros al arco del rival. Incluirlos no cambia el resultado.
- **Sin público (2020–2021)**: la ventaja del local en córners baja de 1,23 a 1,16, pero la diferencia no es clara, y darle a esos partidos una localía propia no mejora ninguna de las tres.

- **Rango probable de los córners**: va del 10 % al 90 % de la distribución. Como los córners son números enteros, cubre algo más de 8 de cada 10 casos: 86,9 % en 2021–2025 y 83,9 % en 2026.
- **Vida media y ridge de cada torneo**: la opción con menor log loss desde 2019 hasta el año anterior (`python src/conteos.py elegir 2027`), escrita en `ELEGIDO` de `src/conteos.py`. Para 2027: córners, 365 días y 100; amarillas, 180 días y 100. El peso se cuenta desde el último día con partidos y no desde el día del partido, para que una predicción cambie solo si hay datos nuevos; en 2021–2025 el log loss es el mismo hasta el cuarto decimal.

Todas las variantes están en `data/conteos_validacion.csv` y `data/conteos_2026.csv`.

### Proyección de jugadores para la temporada siguiente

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

Si los goles por 90 de 2026 quedan fuera del rango de un jugador, la página lo avisa: les pasa a 135 de los 216 con proyección (52 sobre el rango y 83 bajo él, 76 de ellos sin goles). El rango es de su nivel para 2027; los goles de un solo año varían más.

Reproduce con `python src/proyeccion.py validar`, `final`, `rango` y `proyectar`.

### Registro de predicciones

`src/predicciones.py` guarda en la tabla `predicciones` lo que dice el modelo antes de cada partido: 1X2, goles esperados, versión (hash del commit, con `+cambios` si `src/` tenía cambios sin commit) y fecha y hora en UTC.

- Solo se guardan partidos que no han empezado. Un postergado espera a tener fecha nueva; lo ya predicho sigue valiendo.
- Una predicción guardada no se modifica ni se borra: la base lo rechaza. Si cambia la predicción o la fecha del partido, se agrega otra fila. Que cambie solo la versión no agrega filas.
- Se evalúa la última predicción anterior al inicio de cada partido, contra las frecuencias históricas de local, empate y visita que se conocían en ese momento. Los partidos por secretaría no cuentan. El intervalo se muestra desde 30 partidos.
- `data/predicciones.csv` es la copia que va en git. Sirve como prueba de la fecha solo si se sube antes del partido (`./actualizar.sh --push`). Con una base nueva, las predicciones se recuperan desde ese archivo.

### Registro de córners y amarillas

`src/registro_conteos.py` hace lo mismo con los córners y las amarillas (especificación principal, sin árbitro), en la tabla `predicciones_conteos` y en `data/predicciones_conteos.csv`: solo partidos que no han empezado, filas que la base no deja modificar ni borrar, y evaluación con la última anterior al inicio. Cada fila guarda el número esperado, la dispersión, el rango probable y lo que decían las dos bases en ese momento. `./actualizar.sh` lo corre después de bajar las estadísticas.

La página muestra solo los córners, también en «Cómo le ha ido al modelo» cuando haya partidos evaluados. Las amarillas se registran sin mostrarlas.

**Regla para las amarillas, escrita en diciembre de 2026, antes de que empiece el torneo 2027.** Al terminar 2027 se publican solo si, en los partidos registrados de ese torneo, su log loss le gana al promedio de la liga **y** al promedio del equipo, con el intervalo del 95 % (bootstrap por fechas completas) bajo cero contra cada una. Si falla contra una de las dos, siguen solo como estadística. No se cambia la especificación ni se mira otra variante para decidir. `python src/registro_conteos.py evaluar` aplica la regla, y no decide mientras queden partidos por jugar.

## Instalación

Requiere **Python 3.15.2** (las versiones de `requirements.txt` están fijadas con esa versión). La página de Streamlit necesita Streamlit 1.49 o superior, porque usa `width="stretch"`.

```bash
git clone https://github.com/trizkix10/liga-chilena.git
cd liga-chilena
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Completa en `.env` tu key gratuita de API-Football (`API_FOOTBALL_KEY`).

### Base de datos: PostgreSQL con Docker (opcional)

Sin `DATABASE_URL` en `.env`, el proyecto usa SQLite (`data/liga.db`) y no necesitas nada más.

Para usar PostgreSQL:

1. Completa en `.env` `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` y `DATABASE_URL` (mira `.env.example`). El contenedor escucha en `127.0.0.1:5433`, para no chocar con un PostgreSQL instalado en tu equipo (que suele usar el 5432):

   ```
   DATABASE_URL=postgresql+psycopg://USUARIO:CLAVE@localhost:5433/BASE
   ```

2. Levanta la base y copia los datos que ya tengas en SQLite:

   ```bash
   docker compose up -d
   python src/migrar.py
   ```

Si la conexión falla, los scripts muestran un mensaje que explica qué revisar.

## Uso

### Actualizar todo con un comando

```bash
./actualizar.sh          # Docker + partidos y goles de ESPN del torneo en curso + predicciones + los datos de la página (web/)
./actualizar.sh --push   # además, si cambiaron los datos (página, predicciones, fichajes o planteles), commit de esos archivos y git push
```

Cada push a `main` que cambia `web/` publica esa carpeta, y nada más del repo, en https://trizkix10.github.io/liga-chilena/ (`.github/workflows/pagina.yml`). `./actualizar.sh --push` la actualiza así con los datos nuevos.

Se puede correr desde cualquier carpeta. El script:

1. Activa `venv/`.
2. Abre Docker Desktop si está cerrado y espera hasta 90 segundos a que responda.
3. Corre `docker compose up -d` y espera a que `liga-db` esté *healthy*.
4. Descarga los partidos y los goles del torneo en curso. Usa el año del torneo, no el de hoy: es el más antiguo con partidos por jugar y, si ya no le queda ninguno, pide también el siguiente. Los goles solo se piden para los partidos que todavía no están en la base.
5. Guarda las predicciones nuevas y actualiza `data/predicciones.csv`.
6. Descarga de ESPN las estadísticas de los partidos que falten y, si tienen más de un día, los planteles. Si algo de esto falla, avisa y sigue: lo que falte se pide la próxima vez. Entre medio guarda las predicciones de córners y amarillas en `data/predicciones_conteos.csv`; si falla, también avisa y sigue.
7. Corre `src/exportar.py` y `src/fichajes.py exportar`. Si `data/fichajes.csv` tiene un error, lo muestra y sigue: la página conserva los fichajes anteriores.
8. Corre `src/estadisticas.py exportar`, `src/planteles.py exportar` y `src/proyeccion.py exportar`. Si uno falla, avisa y sigue con lo que ya estaba en la página.
9. Muestra el último partido guardado, cuántos partidos nuevos hay y si cambió `web/datos.js` (sin contar la fecha de generación).

Con `--push` solo se hace commit de `web/datos.js`, `data/predicciones.csv`, `data/predicciones_conteos.csv` y, si pasan la revisión, `data/fichajes.csv`, `data/tecnicos.csv` y `web/fichajes.js`; también de `web/estadisticas.js`, `web/planteles.js`, `web/jugadores.js` y `data/planteles.csv` si cambió algo más que la fecha. El mensaje es `Actualiza datos de la liga (AAAA-MM-DD)`. Si ninguno cambió respecto del último commit, lo dice y termina sin error. Si Docker, ESPN o la base fallan, el script se detiene con un mensaje que dice qué revisar.

### Agregar un fichaje a mano

1. Agrega una línea al final de `data/fichajes.csv`, en este orden: `jugador,puesto,sale_de,llega_a,tipo,fecha,estado,anuncia,link,link_2,revisado,nota`. Lo que no sepas se deja vacío (sin dato). Por ejemplo:

   ```
   Juan Pérez,Delantero,Colo-Colo,Everton,libre,2027-01-05,oficial,club,https://sitio-del-club.cl/nota,,2027-01-05,
   ```

2. Corre `python src/fichajes.py validar`. Si hay un error, dice la línea y qué corregir.
3. Corre `python src/fichajes.py exportar` y abre `web/index.html`.

- `tipo`: compra, libre, préstamo, retorno (vuelve de un préstamo) o retiro (deja el fútbol).
- `estado`: es `oficial` solo si lo anunció un club (`anuncia` = club) o si lo confirman dos sitios distintos (`link` y `link_2`). Si no, `por confirmar`. No van rumores.
- `fecha`: si lo anunció un club, la del anuncio. Si no, la de la nota: la página la muestra como "Informado el…".
- Un traspaso entre dos equipos de Primera es una sola fila: la página lo muestra en los dos.
- Si se confirma algo que ya estaba, edita su fila en vez de agregar otra. Los técnicos van en `data/tecnicos.csv`.
- Los partidos y goles se unen solos, por nombre completo y club anterior. Si hay dudas no se unen y el comando lo avisa; los casos comprobados a mano van en `OTRO_NOMBRE` (`src/fichajes.py`).

### Paso a paso

```bash
# Descargar datos
python src/historica.py importar      # 2017–2021, una sola vez por base
python src/primera_b.py importar      # opcional: Primera B y Copa Chile, solo para los experimentos
python src/copas.py importar          # opcional: rehace web/copas.js (copas 2026 y camino a Primera)
python src/fichajes.py validar        # revisa data/fichajes.csv y data/tecnicos.csv, y abre sus links
python src/fichajes.py exportar       # genera web/fichajes.js
python src/datos.py descargar 265 2022 2023 2024
python src/espn.py descargar 2025 2026
python src/espn.py goles 2025 2026
python src/datos.py resumen
python src/correcciones.py aplicar    # solo si la base ya tenía partidos de antes de data/correcciones.csv
python src/estadisticas.py enlazar 2017 2018 2019 2020 2021 2022 2023 2024 2025 2026    # qué evento de ESPN es cada partido
python src/estadisticas.py descargar 2017 2018 2019 2020 2021 2022 2023 2024 2025 2026  # solo lo que falta
python src/estadisticas.py previas    # amarilla que ya tenía cada expulsado, si falta
python src/estadisticas.py arbitros   # árbitro y público
python src/estadisticas.py cobertura  # cuántos partidos tienen cada dato
python src/estadisticas.py raros      # valores que conviene mirar
python src/estadisticas.py validar 30 # muestra de 2022–2024 contra API-Football (gasta 31 de las 100 peticiones del día)
python src/estadisticas.py exportar   # genera web/estadisticas.js
python src/planteles.py descargar     # planteles de los equipos del torneo que viene
python src/planteles.py comparar      # diferencias con data/fichajes.csv
python src/planteles.py exportar      # genera web/planteles.js, con los fichajes aplicados

# Revisar nombres de equipos unificados
python src/nombres.py

# Modelo
python src/modelo.py evaluar
python src/modelo.py predecir "coquimbo" "colo"
python src/comparar.py
python src/experimentos.py ascendidos  # efecto de la corrección de los ascendidos, solo 2023–2025
python src/experimentos.py validar   # alternativas probadas, solo 2023–2025
python src/experimentos.py historia  # con y sin 2017–2021, solo 2023–2025
python src/experimentos.py divisiones  # con y sin Primera B y Copa Chile, solo 2023–2025

# Córners, amarillas y tapadas
python src/conteos.py validar   # 2021–2025, todas las variantes
python src/conteos.py localia   # localía con y sin público
python src/conteos.py elegir 2027   # vida media y ridge de ese torneo, para ELEGIDO
python src/registro_conteos.py registrar   # guarda córners y amarillas de los partidos que no han empezado
python src/registro_conteos.py evaluar     # cómo van contra las dos bases
python tests/test_registro_conteos.py
python src/conteos.py probar    # 2026: se mide una sola vez y no se repite
python tests/test_conteos.py

# Simulaciones
python src/simulacion.py 2026
python src/torneo.py                 # torneo que se muestra, sus equipos y si ya hay fixture
python src/prediccion_2027.py        # proyección, con los equipos de src/torneo.py

# Todas las pruebas juntas, cada clase en su propia base temporal (o python -m pytest tests, si instalas pytest)
python -m unittest discover tests

# Registro de predicciones
python src/predicciones.py registrar
python src/predicciones.py evaluar
python tests/test_predicciones.py    # pruebas con partidos ficticios, en una base temporal
python tests/test_historica.py       # prueba del importador de 2017–2021, sin red ni base
python tests/test_divisiones.py      # pruebas de Primera B y Copa Chile, en una base temporal
python tests/test_torneo.py          # paso de un torneo a otro, en una base temporal
python tests/test_correcciones.py    # fechas corregidas, en una base temporal
python tests/test_porcentajes.py     # los tres porcentajes de cada cruce suman 100, sin red ni base
python tests/test_copas.py           # copas 2026 y camino a Primera, sin red ni base
python tests/test_fichajes.py        # fichajes e historial entre equipos, sin red ni base
python tests/test_estadisticas.py    # estadísticas por partido y planteles, sin red y en una base temporal

# Goleadores
python src/goleadores.py tabla 2026
python src/goleadores.py probables "colo" "coquimbo"
python src/goleadores.py evaluar

# Jugadores: datos por partido desde 2017 y proyección de la temporada siguiente
python src/jugadores.py descargar 2017 2018 2019 2020 2021 2022 2023 2024 2025 2026
python src/jugadores.py fichas
python src/jugadores.py identidad      # filas y goles de los homónimos separados
python src/proyeccion.py validar
python src/proyeccion.py rango
python src/proyeccion.py proyectar 30
python src/proyeccion.py exportar      # genera web/jugadores.js

# Página HTML (sin servidor)
python src/exportar.py
open web/index.html

# Página con Streamlit
streamlit run src/app.py
```

### API (FastAPI)

```bash
uvicorn api:app --reload --app-dir src
open http://127.0.0.1:8000/docs
```

| Endpoint | Qué devuelve |
|---|---|
| `GET /equipos` | Equipos de la temporada |
| `GET /predecir?local=coquimbo&visita=colo` | 1X2, goles esperados y los 5 marcadores más probables |
| `GET /pendientes` | Partidos por jugar con su predicción |
| `GET /resultados?equipo=coquimbo&limite=5` | Últimos resultados |
| `GET /tabla` | Posiciones + probabilidad de campeón, top 3 y descenso |
| `GET /proyeccion-2027` | Torneo 2027 simulado, mientras no haya fixture |
| `GET /goleadores` | Tabla de goleadores |
| `GET /goleadores/probables?local=coquimbo&visita=colo` | Jugadores con más probabilidad de marcar |
| `POST /recargar` | Recalcula tras `./actualizar.sh` |

Los equipos se pueden escribir en parte (`colo`, `coquimbo`). Un nombre que no existe responde 404; uno ambiguo, 400. Sin `temporada`, `/tabla`, `/resultados` y `/goleadores` responden con el torneo en curso o, si aún no hay fixture, con el anterior.

### Qué hacer en cada torneo nuevo

En orden, cuando ya se jugó todo el torneo anterior. El ejemplo pasa de 2027 a 2028; los comandos van con `venv` activado.

1. **Cierra el torneo que terminó**, antes de tocar `src/torneo.py`. `evaluar` mira el torneo de `TEMPORADA`: dice cómo les fue a los córners y si las amarillas cumplen su regla.

   ```bash
   ./actualizar.sh --push
   python src/registro_conteos.py evaluar
   ```

2. **Edita `src/torneo.py`:** `TEMPORADA = 2028`, `DESCIENDEN`, `ASCIENDEN`, `DESCENSOS` si cambia cuántos bajan, y las cifras de `NOTA_ASCENDIDOS`. Un ascendido sin definir se deja fuera de la lista.

3. **Elige los parámetros de córners y amarillas**, y agrega lo que muestra a `ELEGIDO` en `src/conteos.py`, sin borrar los años anteriores.

   ```bash
   python src/conteos.py elegir 2028
   ```

4. **Revisa quién baja y quién sube.** Tienen que salir los equipos correctos. Agrega la página de Wikipedia de cada ascendido a `PAGINAS` en `src/planteles.py` y, si no tiene colores, ponlos en `CLUBES` de `web/index.html`.

   ```bash
   python src/torneo.py
   ```

5. **Empieza los fichajes de cero.** En `data/fichajes.csv` y `data/tecnicos.csv` deja solo la primera línea (los anteriores quedan en el historial de git) y anota los nuevos. Mientras estén vacíos, la página dice "Todavía no hay fichajes anotados".

   ```bash
   python src/fichajes.py validar
   ```

6. **Revisa los planteles.** Borra de `data/planteles.csv` los arreglos que ya no correspondan y mira si a algún equipo le faltan jugadores.

   ```bash
   python src/planteles.py descargar
   python src/planteles.py cobertura
   python src/planteles.py comparar
   ```

7. **Baja los partidos por jugador del torneo que terminó**, para "Comparar jugadores".

   ```bash
   python src/jugadores.py descargar 2027
   python src/jugadores.py fichas
   ```

8. **Prueba sin publicar.** Al terminar, abre `web/index.html` y revisa los avisos (⚠️) de la salida.

   ```bash
   ./actualizar.sh
   ```

9. **Guarda los cambios hechos a mano y publica.** `--push` no hace commit de `src/` ni de `web/index.html`, pero sí sube los commits pendientes.

   ```bash
   git add src data web && git commit -m "Pasa la página al torneo 2028"
   ./actualizar.sh --push
   ```

Desde ahí basta con `./actualizar.sh --push`. Córrelo antes de cada fecha: una predicción solo cuenta si se guardó antes del partido. Cuando ESPN publique el fixture, la página pasa sola de la proyección al torneo.

### Cuando empiece un torneo nuevo

Qué torneo se muestra, cuántos bajan, quién bajó y quién subió está solo en `src/torneo.py`. Lo usan `src/exportar.py` (y con él la página), `src/app.py`, `src/api.py`, la simulación y la proyección. `python src/torneo.py` muestra lo que quedó y si ya hay fixture.

La página cambia sola según lo que haya en la base:

| | Sin fixture | Con fixture, desde antes de la primera fecha |
|---|---|---|
| Proyección del torneo | Sí | No (`GET /proyeccion-2027` responde 404) |
| Tabla, resultados y goleadores | Los finales del torneo anterior | Los del torneo, con todos sus equipos aunque no hayan debutado |
| Equipos del Cruce | Los del torneo anterior, menos `DESCIENDEN`, más `ASCIENDEN` | Los del fixture |

Si ESPN publica el fixture por partes, los partidos que faltan se simulan igual y `src/exportar.py` lo avisa. También avisa si el fixture trae un equipo que no corresponde a `src/torneo.py`.

**Si un fallo cambia quién bajó en 2026,** edita solo `DESCIENDEN` en `src/torneo.py` y corre `./actualizar.sh`. Cambian la proyección, los equipos, la tabla final (marca a los que dice ese archivo, aunque no sean los dos últimos) y la API. Los puntos de la tabla no cambian: si el fallo también modifica un resultado, agrégalo en `SECRETARIA` de `src/espn.py`.

**Para pasar a 2028,** sigue «Qué hacer en cada torneo nuevo», más arriba. Un ascendido sin definir queda como "Ascendido 2".

`VALIDACION` y `PRUEBA` en `src/comparar.py` son de los experimentos y no se tocan.

#### Qué cambia al pasar de la proyección al torneo en curso

Las probabilidades de campeón y descenso saltan el día que aparece el fixture, aunque no se haya jugado nada, porque se calculan distinto:

| | Proyección (sin fixture) | Torneo en curso y predicciones de partidos |
|---|---|---|
| Fuerzas de los equipos | Acercadas al promedio: por `REGRESION = 0.7` | Las del modelo, sin `REGRESION` |
| Ascendidos | Todos la misma: el promedio de los 4 más débiles que siguen | Parten del promedio de los 4 más débiles del torneo anterior y se alejan según sus propios partidos en Primera |

Las predicciones de partidos (página, API y registro) nunca usan `REGRESION`, tampoco mientras se muestra la proyección.

Con los datos al 22 de diciembre de 2026 y ningún partido de 2027 jugado, U. de Chile pasa de 29,9 % a 39,2 % de ser campeón. La probabilidad de descender de Cobreloa sube de 19,7 % a 63,0 %, por su mala campaña de 2024, y la de San Luis, de 19,1 % a 32,0 %: sus últimos partidos en Primera son de 2018 y casi no pesan, así que parte como los 4 más débiles de 2026.

## Estructura

```
liga-chilena/
├── data/
│   ├── liga.db               # base SQLite (no se sube a git)
│   ├── partidos.csv          # datos de ejemplo (solo lo usa tabla.py)
│   ├── fichajes.csv          # mercado de pases, se llena a mano
│   ├── tecnicos.csv          # cambios de técnico, se llena a mano
│   ├── planteles.csv         # números confirmados y errores de ESPN en los planteles, a mano
│   ├── correcciones.csv      # fechas de partidos corregidas, con sus fuentes
│   ├── predicciones_conteos.csv # registro de córners y amarillas (ídem)
│   └── predicciones.csv      # registro de predicciones (lo crea actualizar.sh; no editar a mano)
├── src/
│   ├── db.py                 # conexión a PostgreSQL o SQLite
│   ├── datos.py              # descarga desde API-Football
│   ├── correcciones.py       # aplica data/correcciones.csv al guardar partidos
│   ├── espn.py               # descarga desde ESPN (partidos, goles y planillas)
│   ├── historica.py          # importa Primera 2017–2021
│   ├── primera_b.py          # importa Primera B y Copa Chile (tabla otros_partidos)
│   ├── copas.py              # genera web/copas.js: copas 2026 y camino a Primera (solo informativo)
│   ├── fichajes.py           # revisa los fichajes y genera web/fichajes.js
│   ├── conteos.py            # modelo de córners, amarillas y tapadas, con su validación
│   ├── registro_conteos.py   # córners y amarillas predichos antes de cada partido, y su evaluación
│   ├── estadisticas.py       # tarjetas, córners, tapadas, tiros, árbitro y público; genera web/estadisticas.js
│   ├── planteles.py          # planteles con los fichajes aplicados; genera web/planteles.js
│   ├── divisiones.py         # modelo con las dos divisiones juntas (no se usa en la página)
│   ├── goleadores.py         # tabla de goleadores, rachas y probabilidad de marcar
│   ├── jugadores.py          # minutos, goles y tiros por jugador y partido (ESPN)
│   ├── proyeccion.py         # proyección de cada jugador para la temporada siguiente
│   ├── migrar.py             # copia SQLite → PostgreSQL
│   ├── nombres.py            # unificación de nombres de equipos
│   ├── modelo.py             # modelo Dixon-Coles + ridge y evaluación
│   ├── comparar.py           # comparación de modelos (estática y móvil)
│   ├── modelos_nuevos.py     # Elo y pi-ratings (candidatos comparados)
│   ├── experimentos.py       # ascendidos, vida media × ridge, ratings y combinación
│   ├── predicciones.py       # registro de predicciones y su evaluación
│   ├── torneo.py             # qué torneo se muestra, quién bajó y quién subió (lo único que se edita)
│   ├── simulacion.py         # Monte Carlo del torneo en curso
│   ├── prediccion_2027.py    # proyección del torneo siguiente
│   ├── exportar.py           # genera web/datos.js
│   ├── porcentajes.py        # local, empate y visita en enteros que suman 100 (solo para mostrarlos)
│   ├── api.py                # API con FastAPI
│   ├── app.py                # página con Streamlit
│   └── tabla.py              # tabla de posiciones (ejercicio inicial)
├── tests/
│   ├── base_temporal.py      # una base temporal nueva para cada clase de pruebas
│   ├── test_correcciones.py  # fechas corregidas: volver a descargar no devuelve la mala
│   ├── test_divisiones.py    # pruebas de Primera B, Copa Chile y el modelo de dos divisiones
│   ├── test_conteos.py       # modelo de córners, amarillas y tapadas, con datos inventados
│   ├── test_registro_conteos.py # registro de córners y amarillas, en una base temporal
│   ├── test_estadisticas.py  # enlace con ESPN, datos que faltan, descarga y planteles
│   ├── test_fichajes.py      # validador de fichajes, unión con los goles e historial entre equipos
│   ├── test_historica.py     # prueba del importador de 2017–2021
│   ├── test_nombres.py       # nombres de jugadores e identidad por número de ESPN
│   ├── test_jugadores.py     # minutos, goles y datos que faltan de cada jugador en un partido
│   ├── test_proyeccion.py    # la proyección de jugadores no usa datos futuros
│   ├── test_porcentajes.py   # los tres porcentajes de los 240 cruces suman 100
│   ├── test_predicciones.py  # pruebas del registro en una base temporal
│   └── test_torneo.py        # sin fixture, sin jugar, primera fecha a medias y en curso
├── web/
│   ├── index.html            # página sin servidor
│   ├── icono.svg, icono.png  # ícono de la página y de Streamlit
│   ├── compartir.png         # imagen que se ve al compartir el link
│   ├── fichajes.js           # generado por src/fichajes.py (no editar a mano)
│   ├── estadisticas.js       # generado por src/estadisticas.py (no editar a mano)
│   ├── planteles.js          # generado por src/planteles.py (no editar a mano)
│   ├── jugadores.js          # generado por src/proyeccion.py (no editar a mano); se carga al llegar a Goleadores
│   └── datos.js              # generado por src/exportar.py (no editar a mano)
├── actualizar.sh             # actualiza base, datos de ESPN y los de la página
├── docker-compose.yml        # PostgreSQL en 127.0.0.1:5433
├── .env.example              # plantilla de .env (sin valores reales)
└── requirements.txt
```

## Fuentes y licencia

### Primera 2017–2021

Los partidos de 2017 a 2021 provienen de [chile-primera-historica](https://github.com/miguelcarcamov/chile-primera-historica), que los extrae de las páginas de temporada de la Primera División de Chile en Wikipedia en español y sus anexos (autoría: contribuyentes de Wikipedia). Licencia: [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es).

- Este repositorio no incluye esos partidos: `src/historica.py` los descarga de un commit fijo de la fuente. `web/datos.js` trae las fuerzas que calcula el modelo y, para el historial entre los equipos del torneo, cuántos ganó, empató y perdió cada uno y los últimos 5 partidos de cada par: los de 2017 a 2021 mantienen esa licencia.
- Cambios sobre los datos originales: solo la fase regular, nombres de equipos unificados y una fecha agregada desde ESPN (U. de Concepción 1-2 U. Católica, 14 de febrero de 2021).
- Si redistribuyes esos partidos o una versión modificada, tienes que mantener la atribución y la misma licencia.

### Primera B y Copa Chile 2017–2026

La Primera B sale de las páginas de cada temporada en Wikipedia en español (autoría: contribuyentes de Wikipedia), licencia [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es). Se descarga siempre la misma revisión: [2017](https://es.wikipedia.org/w/index.php?oldid=176104790), [2018](https://es.wikipedia.org/w/index.php?oldid=176582110), [2019](https://es.wikipedia.org/w/index.php?oldid=174797494), [2020](https://es.wikipedia.org/w/index.php?oldid=174797519), [2021](https://es.wikipedia.org/w/index.php?oldid=176582112), [2022](https://es.wikipedia.org/w/index.php?oldid=176060792), [2023](https://es.wikipedia.org/w/index.php?oldid=176425186), [2024](https://es.wikipedia.org/w/index.php?oldid=172616349), [2025](https://es.wikipedia.org/w/index.php?oldid=173802802) y [2026](https://es.wikipedia.org/w/index.php?oldid=176768105). La Copa Chile sale de la API pública de ESPN.

- Tampoco se incluyen aquí: `src/primera_b.py` los descarga y se detiene si no son los mismos con los que se midió el modelo.
- Van a la tabla `otros_partidos`, con la división de cada equipo. Nada de lo que muestra la página lee esa tabla.
- Cambios sobre los originales: solo la fase regular; resultado de cancha en vez del administrativo (`MARCADORES` en `src/primera_b.py`, con el motivo de cada uno); sin 4 partidos de 2024 que no se jugaron; y 3 partidos de 2020 sin día llevan la fecha de su jornada.
- De la Copa solo están los cruces entre Primera y Primera B, con el marcador de los 90 minutos. ESPN no dice si la cancha es neutral: hay 8 marcadas a mano (`NEUTRALES`) y 40 sin estadio que se tratan como local normal.

### Copas 2026 y camino a Primera

`web/copas.js` trae la Copa Chile 2026 desde octavos, la Supercopa, la definición a Copa Libertadores y los partidos de Cobreloa y San Luis en Primera B. Sale de Wikipedia en español (autoría: contribuyentes de Wikipedia), y ese archivo se distribuye con la misma licencia, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es). Las páginas y su revisión exacta están en `REVISIONES` (`src/copas.py`) y dentro del propio archivo.

- Son solo informativos: no entran en la base de datos, así que no cuentan para la tabla, la simulación, los goleadores ni el modelo.
- Ya terminaron, por eso `./actualizar.sh` no los descarga. Para regenerarlos: `python src/copas.py importar`.
- Los marcadores se comprobaron el 22 de diciembre de 2026. Copa Chile y Supercopa (32 partidos): iguales en ESPN y en campeonatochileno.cl; el comando los vuelve a comparar con ESPN. Definición a Libertadores y Primera B (64 partidos, que ESPN no publica): iguales en campeonatochileno.cl y en Wikipedia en inglés.
- Cambios sobre los originales: nombres de equipos unificados y dos fechas tomadas de campeonatochileno.cl (`FECHAS`): Everton 0-1 U. de Chile, sin fecha en la página porque se suspendió y se terminó tres días después, y Rangers 1-1 San Luis, que la página pone un día más tarde.

### Estadísticas por partido, árbitro y público

Tarjetas, córners, tapadas, tiros, faltas y posesión salen de la API pública de ESPN. El árbitro y el público, de [chile-primera-historica](https://github.com/miguelcarcamov/chile-primera-historica) (autoría: contribuyentes de Wikipedia, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es)), en el mismo commit fijo de arriba; si ahí faltan, de ESPN. Van en tablas aparte (`enlaces_espn`, `estadisticas_equipo`, `estadisticas_jugador` y `arbitro_publico`), no en este repositorio, y `partidos` no cambia. `web/estadisticas.js` trae solo promedios y totales; los de árbitros y público mantienen la licencia CC BY-SA 4.0.

- Los partidos de 2017–2024 se enlazan con ESPN por temporada, local y visita, y se comprueban la fecha y el marcador. Están los 2.332. En 2 la fecha difiere en un día (2017 y 2018): ahí la distinta es la de ESPN y no se usa. Coquimbo Unido 2-1 Cobresal (2023) aparece en ESPN con el 0-3 del tribunal (`EN_CANCHA` en `src/estadisticas.py`).
- Un dato que falta queda vacío, nunca en 0. ESPN no siguió 6 partidos (los muestra en 0 o vacíos). De Santiago Wanderers faltan las estadísticas en 22 partidos de 2020. Las tapadas faltan en otros 16 partidos, casi todos de febrero de 2021.
- Un expulsado cuenta solo como roja: ESPN no suma la amarilla que ya tenía.
- Comparación con API-Football en 30 partidos de 2022–2024 elegidos al azar (60 equipos): iguales las tapadas y los tiros al arco en 57, los córners en 56, las faltas en 54, las amarillas en 50 y los tiros en 48. Córners, tapadas y tiros al arco nunca difieren en más de 1. En las rojas, los 24 casos con dato coinciden. La posesión difiere en menos de 1 punto.
- En parte de los partidos ESPN da las tapadas del equipo, pero no las del arquero. Si atajó uno solo, son suyas y quedan marcadas (`deducida = 1`).
- En `publico`, un 0 significa que se jugó sin público, como lo indica la fuente. El 0 de ESPN no se usa, porque también lo pone cuando no sabe.
- En la página: promedios por equipo del torneo, a favor y en contra, de local y de visita, solo con los partidos en que están el dato propio y el del rival. No cuentan los resueltos por secretaría. El público promedio deja fuera los partidos sin hinchas.
- Arqueros: desde 10 partidos en el torneo, ordenados por la parte de los tiros al arco que atajaron: tapadas / (tapadas + goles recibidos sin autogoles). Las tapadas deducidas van marcadas.
- Árbitros: desde 15 partidos dirigidos desde 2017.
- Cambios sobre la fuente: nombres de árbitros unificados. Cristián Garay y Cristián Galaz, que ahí figuran como uno, son dos personas (`OTRO_ARBITRO`).

### Planteles

`web/planteles.js` trae el plantel 2026 de cada equipo con los fichajes de 2027 aplicados. Sale de ESPN (tabla `planteles`, no incluida aquí) y de `data/fichajes.csv`. En el mercado de pases puede estar desactualizado: ESPN todavía muestra a algunos que se fueron durante 2026.

- El que se fue, según un anuncio oficial, no aparece. Lo que falta confirmar lleva esa etiqueta. Primero van los que jugaron en Primera en 2026 y los refuerzos; los que vuelven de un préstamo van aparte y se cuentan aparte. De ninguno de los que llegan se muestra número: los de 2027 aún no se conocen.
- San Luis y Cobreloa no están en la Primera 2026 de ESPN: los suyos vienen de la Copa Chile y se completan con su plantilla en Wikipedia en español (autoría: contribuyentes de Wikipedia, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es)). La página enlaza la revisión usada. Si las dos fuentes dan fechas de nacimiento distintas, queda sin dato.
- De los menores de 18 años se publica solo la edad. De quien no se sabe la edad, tampoco nacimiento, estatura ni nacionalidad.
- Si dos jugadores figuran con el mismo número, queda solo en el que confirma la planilla de su último partido (`data/planteles.csv`). Si no se pudo confirmar, en ninguno.
- La estatura llega en pulgadas enteras, por lo que en metros puede variar en 1 o 2 cm. No se muestra en un equipo si le falta a más de la mitad.
- ESPN junta en un solo registro a dos Mario Sandoval, el de Limache y Deportes Concepción y el de Audax Italiano. Aquí van separados (`DOS_PERSONAS` en `src/nombres.py`), también en los goleadores. Desde 2017 hay otros nueve casos; dos están por confirmar (Matias Fredes en Cobresal 2022 y Diego Plaza en Coquimbo Unido 2024). El de Matías Sepúlveda en Cobresal todavía no se separa en el modelo de goleadores, porque mueve en 1 punto 11 cruces de la página (`SIN_SEPARAR` en `src/goleadores.py`).
- Cuatro jugadores que ESPN trae con el nombre a medias se completaron con otras fuentes (`COMPLETOS` en `src/nombres.py`).

### Fichajes

`data/fichajes.csv` y `data/tecnicos.csv` se llenan a mano con anuncios de los clubes, notas de prensa y el [anexo de transferencias 2027](https://es.wikipedia.org/wiki/Anexo:Transferencias_de_la_Liga_de_Primera_2027) de Wikipedia en español (autoría: contribuyentes de Wikipedia, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es)). Cada fila lleva el link de su fuente. De la prensa se toman solo los hechos: no se copian textos. Los partidos y goles de cada jugador son de ESPN.

### Fechas corregidas

API-Football traía mal la fecha de 7 partidos de 2022–2024: seis por un día y U. de Chile–U. Católica 2023 por casi dos meses (30 de abril en vez del 28 de junio). No era la zona horaria: comparadas en hora de Chile, ESPN y Wikipedia coinciden entre sí en día y hora, y la fecha de API-Football es la distinta. Las buenas están en `data/correcciones.csv`, con sus fuentes, y se aplican cada vez que se guarda un partido.

Con la fecha mala, el modelo conocía ese clásico (3-0) antes de que se jugara al predecir mayo y junio de 2023. Se volvió a medir todo sin cambiar hiperparámetros, y ninguna conclusión de este README cambió:

| Log loss, Dixon-Coles + ridge | Antes | Después |
|---|---|---|
| 2023–2025, móvil (720 partidos) | 1.0393 | 1.0393 |
| — solo 2023 | 1.0867 | 1.0867 |
| — solo 2024 | 1.0327 | 1.0326 |
| — solo con ascendidos (174) | 0.9914 | 0.9911 |
| 2023–2025, estática | 1.0617 | 1.0617 |
| — solo 2024 | 1.0456 | 1.0454 |

En 2026 (238 partidos) no cambia ningún valor a tres decimales, ni en modo móvil (1.026) ni en estático (1.030).

## Limitaciones

- De 2017 solo está el Torneo de Transición (120 partidos, julio a diciembre). La temporada 2019 tiene 194 partidos porque se suspendió. Los datos de 2017–2021 traen el día, pero no la hora.

- El plan gratis de API-Football solo da acceso a 2022–2024.
- La API de ESPN no es oficial y puede cambiar sin aviso.
- `src/espn.py` asigna la temporada según el año en que se juega el partido: un partido postergado que se juegue en enero del año siguiente quedaría en la temporada equivocada.
- Si descargas la misma temporada desde API-Football y desde ESPN, los partidos quedan duplicados (cada fuente usa ids distintos). Descarga cada temporada desde una sola fuente.
- El modelo no considera lesiones, fichajes ni cambios de DT.
- Los equipos recién ascendidos tienen pocos datos, así que sus predicciones son menos precisas.
- La tabla de goleadores y su modelo usan los goles por jugador desde 2025 (ESPN); la proyección de jugadores, desde 2017. En 1 de los 451 partidos jugados los goles de ESPN no suman el marcador (Unión Española 2-2 Limache, 2025: falta un gol de Limache); se guarda igual y queda marcado en `detalle_partidos.cuadra = 0`.
- Everton 3-0 U. La Calera y U. La Calera 0-3 Cobresal (2026) se resolvieron por secretaría: La Calera había ganado 1-0 y 3-1, pero alineó extranjeros de más. ESPN los muestra como terminados, así que `SECRETARIA` en `src/espn.py` los guarda como AWD: cuentan en la tabla de puntos, pero no en el modelo de partidos, ni en el de goleadores, ni en la tabla de goleadores. Si aparece otro caso, agrégalo ahí.
- `src/migrar.py` copia solo la tabla de partidos; los goles se descargan de nuevo con `python src/espn.py goles 2025 2026`, y las estadísticas y los planteles, con los comandos de `src/estadisticas.py` y `src/planteles.py`.

## Próximos pasos

- [x] API con FastAPI (`src/api.py`)
- [x] Página web (HTML en `web/` y Streamlit en `src/app.py`)
- [x] Historia de Primera 2017–2021 (`src/historica.py`)
- [x] Datos de Primera B y Copa Chile (`src/primera_b.py`; no mejoraron el modelo)
- [ ] Copa de la Liga

---
Proyecto de Diego Malebran — Ingeniería Civil en Computación e Informática, UCN Coquimbo.
