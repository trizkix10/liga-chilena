# El modelo y sus pruebas

[Volver al README](../README.md). Más: [jugadores](jugadores.md), [córners y registro](registro.md), [uso](uso.md), [fuentes](fuentes.md).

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
   - **Al empezar un torneo** las fuerzas parten acercadas al promedio y se sueltan con los partidos de cada equipo. Con `s = min(partidos jugados en el torneo / 15, 1)`:
     - los que siguen: `(0.7 + 0.3 · s) ·` su fuerza;
     - los ascendidos: `(1 − s) ·` el promedio de los 4 más débiles que siguen `+ s · (0.7 + 0.3 · s) ·` su fuerza. Antes de debutar todos valen lo mismo; en cada partido pesa un quinceavo más lo suyo, sin saltos, y desde el 15 es solo su fuerza.

     La cuenta está en una sola función, `fuerzas_torneo`, y la usan el Cruce, los Partidos, la Cartelera, Quién marca, la API, Streamlit, la consola, la simulación y el registro. Base, localía y ρ no cambian, y los córners tienen su propio modelo. [Por qué se adoptó](#decisión-las-mismas-fuerzas-en-todas-partes-diciembre-de-2026).
4. **Simulación:** se sortea el marcador de cada partido pendiente desde la matriz de Dixon-Coles, miles de veces, y se cuentan las posiciones finales. Usa las fuerzas del día para todos los partidos que faltan: dentro de una simulación no suben con los partidos sorteados ni cambian con sus resultados. Los partidos postergados (PST) o sin fecha (TBD) cuentan como pendientes; los ganados por secretaría (AWD, WO) cuentan en la tabla pero no entrenan el modelo.
5. **Página sin servidor** (`web/index.html`): repite el cálculo del modelo en JavaScript para que el Cruce funcione con cualquier par de equipos. `src/exportar.py` guarda en `web/datos.js` las probabilidades que calcula Python para los partidos pendientes; al cargar, la página compara las suyas y avisa en la consola si no coinciden. La página también marca lo que ya está decidido por puntos (por ejemplo, un campeón matemático) y avisa si hay partidos con fecha pasada sin resultado.
   - **Porcentajes:** local, empate y visita se muestran en enteros que siempre suman 100: se redondea hacia abajo y los puntos que faltan van a los que tienen el decimal más alto. Es solo lo que se lee: el modelo, la API, el registro y la comparación con Python usan los valores exactos.
   - **Compartir:** el botón del Cruce dibuja en el navegador una imagen del pronóstico que se ve, vertical (1080 x 1920) o cuadrada (1080 x 1080), con los mismos números de la página. En el celular abre el menú de compartir; si el navegador no lo permite, la descarga. "Copiar link" copia una dirección que abre ese cruce, por ejemplo `?local=colo-colo&visita=u-de-chile`; si un equipo no existe o no está en el torneo, se abre el cruce de siempre.

6. **Goleadores** (`src/goleadores.py`): ESPN entrega cada gol (jugador, equipo, minuto, penal, autogol) y la planilla de cada partido (titulares y cambios). Para cada jugador:
   - `goles esperados = λ del equipo (Dixon-Coles) × parte × p_juega` y `P(marcar) = 1 − exp(−goles esperados)`.
   - `parte = (G + α · prior) / (GT + α)`: G son sus goles para ese equipo y GT los goles del equipo en los partidos que jugó, ambos con el peso `0.5^(días / 365)` del modelo, contado desde el último partido jugado: sin partidos nuevos, la probabilidad no cambia. El prior es la parte típica de su puesto (arquero, defensa, medio, delantero o suplente) y α = 20, así que con 1 o 2 goles la parte queda cerca de la de su puesto.
   - `p_juega` depende de cuántos de los últimos 5 partidos de su equipo jugó (0,84 si jugó los 5; 0,08 si no jugó ninguno). Quien no jugó ninguno de los últimos 5 no aparece en las listas.
   - En la página, quien tiene su salida oficial en `data/fichajes.csv` deja la lista de ese equipo y entra el siguiente; si está por confirmar, se marca. Si jugó por ese equipo después de la fecha de salida, sigue. No se agregan refuerzos. Si un nombre no se puede unir con un solo jugador del equipo, no se descuenta a nadie y `src/exportar.py` lo avisa. La API y Streamlit no aplican este descuento.
   - Sin autogoles. Los goles de penal cuentan y se muestran aparte. No considera alineaciones, lesiones ni suspensiones.

## Evaluación (entrenado 2017–2025, probado en los 238 partidos jugados de 2026)

**Estática** (entrena una vez y predice toda la temporada):

| Modelo | Log loss | Brier | RPS | Acierto | ECE |
|---|---|---|---|---|---|
| **Dixon-Coles + ridge (el de la página)** | **1.029** | **0.619** | **0.223** | 50.0% | 0.029 |
| El mismo, con las fuerzas tal cual (el anterior) | 1.030 | 0.619 | 0.223 | 52.1% | 0.026 |
| Poisson anterior (GLM) | 1.039 | 0.626 | 0.225 | 49.2% | 0.043 |
| Base (frecuencias históricas) | 1.052 | 0.634 | 0.231 | 47.9% | 0.029 |

**Móvil** (antes de cada día de partidos reentrena con todo lo jugado hasta ese día, como la página):

| Modelo | Log loss | Brier | RPS | Acierto | ECE |
|---|---|---|---|---|---|
| **Dixon-Coles + ridge (el de la página)** | **1.023** | **0.614** | **0.221** | 46.6% | 0.030 |
| El mismo, con las fuerzas tal cual (el anterior) | 1.026 | 0.616 | 0.222 | 48.3% | 0.033 |
| Poisson anterior (GLM) | 1.035 | 0.621 | 0.224 | 48.7% | 0.054 |
| Base (frecuencias históricas) | 1.052 | 0.634 | 0.231 | 47.9% | 0.028 |

Más bajo es mejor, salvo en el acierto. **2026 es una prueba ya mirada:** la forma de empezar el torneo se decidió después de ver estos resultados. En modo móvil, contra el modelo anterior la diferencia de log loss es −0.0023 [−0.0086, +0.0034], que no es concluyente, y acierta menos: 46.6 % contra 48.3 %, también por debajo de la base. El ridge (3) se eligió con las temporadas 2023–2025, sin mirar 2026. Ejecuta `python src/modelo.py evaluar` para reproducir las tablas, o `python src/comparar.py` para la comparación completa (también Elo y combinaciones).

## Prueba hacia atrás contra la base

`python src/prueba.py` mide el modelo contra las frecuencias históricas en cada torneo desde 2023, en modo móvil, y rehace `data/prueba.json` (lo que muestra la página mientras no haya partidos evaluados) y el gráfico del README. No son predicciones publicadas antes de los partidos.

| Torneo | Partidos | Log loss, modelo | Log loss, base | Acierto, modelo | Acierto, base | Diferencia de log loss [IC 95 %] |
|---|---|---|---|---|---|---|
| 2023 | 240 | 1.0847 | 1.0883 | 41.7% | 40.8% | −0.0036 [−0.0314, +0.0251] |
| 2024 | 240 | 1.0285 | 1.0637 | 47.5% | 45.8% | −0.0352 [−0.0669, −0.0031] |
| 2025 | 240 | 0.9989 | 1.0402 | 52.1% | 50.8% | −0.0413 [−0.0744, −0.0086] |
| 2026 | 238 | 1.0233 | 1.0518 | 46.6% | 47.9% | −0.0285 [−0.0611, +0.0050] |

El modelo tiene menos log loss en los cuatro, pero solo en 2024 y 2025 el intervalo completo está bajo cero. En 2026, que es una prueba ya mirada, la ventaja no es concluyente y el modelo acierta menos que la base. La forma de empezar el torneo se eligió después de ver los cuatro, así que ninguno es una prueba independiente de ese cambio. Con el modelo anterior las diferencias eran −0.0017, −0.0311, −0.0417 y −0.0262.

## Evaluación de los goleadores (2026, sin datos del futuro)

Antes de cada partido de 2026 se recalcula todo con lo jugado hasta ese momento (también el λ de Dixon-Coles) y se predice si marca cada jugador del plantel (los que jugaron por el equipo en los 365 días previos), no solo los de la planilla de ese partido: la página no conoce las alineaciones. α y `p_juega` se midieron en la segunda mitad de 2025.

| Modelo | Log loss | Brier |
|---|---|---|
| **λ × parte suavizada × p_juega** | **0.116** | **0.029** |
| Igual, sin ajuste por los últimos 5 partidos | 0.147 | 0.034 |
| Base: parte de los goles de 2025 | 0.156 | 0.033 |
| Base: misma probabilidad para todos | 0.147 | 0.032 |

17.461 pares jugador-partido; 582 de las 594 veces que alguien marcó caen dentro del plantel previsto (las otras 12 son de jugadores sin partidos previos en ese equipo). Reproduce con `python src/goleadores.py evaluar`.

> **Nota sobre la vida media:** la vida media de 365 días no se eligió a ciegas respecto de 2026. Con 2023–2025 la mejor era 120 días, pero en 2026 rindió peor, y se mantuvo el valor que ya tenía el proyecto. Por eso las cifras de 2026 del modelo elegido pueden ser algo optimistas. Las mejoras sobre el modelo anterior son pequeñas en la evaluación estática; la ganancia clara es que el modelo ya no da probabilidades extremas a los equipos con pocos partidos.

## Corrección: hacia dónde acerca el ridge a los ascendidos

El ridge acercaba a todos los equipos a 0, que es la fuerza de un equipo promedio. Un ascendido con partidos muy antiguos quedaba ahí: los 45 de San Luis (2017 y 2018) pesan hoy lo mismo que 0,11 partidos recientes. En cambio, uno sin ningún partido partía como los 4 más débiles. Ahora los dos parten del mismo lugar.

Es una corrección de lógica, no una mejora: en 2023–2025 el error no cambia de forma medible. Δ es la diferencia de log loss contra acercarlos a 0 (negativo = mejor), con intervalo bootstrap del 95 % por fecha.

| 2023–2025 | Hacia 0 | Hacia los 4 más débiles | Δ [IC 95 %] |
|---|---|---|---|
| Móvil, total (720 partidos) | 1.0395 | 1.0393 | −0.0003 [−0.0017, +0.0012] |
| — solo con ascendidos (174) | 0.9923 | 0.9911 | −0.0011 [−0.0072, +0.0051] |
| Estática, total | 1.0614 | 1.0617 | +0.0003 [−0.0006, +0.0012] |
| — solo con ascendidos | 0.9926 | 0.9938 | +0.0012 [−0.0026, +0.0051] |

Reproduce con `python src/experimentos.py ascendidos`. Las secciones que siguen, salvo la de `REGRESION`, se midieron antes de esta corrección, y sus comandos siguen usando el modelo de entonces. Todas, también esta, usan las fuerzas tal cual en los partidos, sin acercarlas al empezar el torneo.

## Más historia: temporadas 2017–2021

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

## Primera B y Copa Chile: no mejoraron el modelo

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

## Acercar las fuerzas al promedio al proyectar un torneo

La proyección de un torneo completo multiplica las fuerzas por `REGRESION = 0.7` (`src/modelo.py`), porque entre temporadas cambian los planteles. Se comparó con no hacerlo (1.0), proyectando cada torneo con lo jugado antes de empezar. El criterio, fijado antes de medir: usar 1.0 solo si en 2023–2025 bajaban el log loss estático y el error en puntos de todos los equipos.

| | 0.7 | 1.0 | Diferencia [IC 95 %] |
|---|---|---|---|
| **2023–2025:** log loss estático (720 partidos) | 1.0581 | 1.0630 | +0.0049 [+0.0002, +0.0096] |
| Error medio en puntos, 48 equipos | 9.58 | 9.65 | +0.07 |
| Error medio en puntos, 6 ascendidos | 7.42 | 6.34 | −1.08 |
| **2026 (prueba ya mirada):** log loss estático (238 partidos) | 1.0291 | 1.0299 | +0.0009 [−0.0073, +0.0095] |
| Error medio en puntos, 16 equipos | 6.47 | 6.45 | −0.02 |

1.0 no cumplió ninguna de las dos condiciones, así que se mantiene 0.7. Reproduce con `python src/experimentos.py regresion` y `python src/experimentos.py regresion-probar`.

## Acercar las fuerzas solo al empezar el torneo: no pasó la regla

Cuando se hizo este experimento, la Cartelera sin fixture usaba las fuerzas × 0.7 y las predicciones de partidos, las del modelo tal cual. `src/arranque.py` prueba usar lo mismo en todas partes: 0.7 fijo, o un factor que sube de 0.7 a 1.0 mientras cada equipo juega sus primeros 15 partidos. La regla quedó escrita antes de medir (commit `8630e77`): intervalo al 97,5 % bajo 0 en 2023–2025, mejora en 2 de 3 temporadas y ningún tramo claramente peor. **No la cumple ninguna: no hay una mejora demostrada.** En esta sección, "modelo actual" y "como hoy" son lo que había entonces.

Diferencia de log loss contra el modelo actual (negativo = mejor), con intervalo del 95 % por fechas del calendario y los ascendidos como hoy:

| 2023–2025 | Partidos | 0.7 fijo | De 0.7 a 1.0 |
|---|---|---|---|
| **Todos** | 720 | +0.0005 [−0.0040, +0.0048] | −0.0016 [−0.0039, +0.0004] |
| Fechas 1–5 | 122 | −0.0078 [−0.0209, +0.0042] | −0.0062 [−0.0177, +0.0044] |
| Fechas 6–10 | 120 | −0.0059 [−0.0155, +0.0036] | −0.0035 [−0.0087, +0.0016] |
| Fechas 11–20 | 242 | +0.0009 [−0.0062, +0.0078] | +0.0000 [−0.0012, +0.0012] |
| Fechas 21–30 | 236 | +0.0075 [−0.0001, +0.0152] | 0 (ya es el modelo actual) |

| 2026 (prueba ya mirada) | Partidos | 0.7 fijo | De 0.7 a 1.0 |
|---|---|---|---|
| **Todos** | 238 | −0.0018 [−0.0109, +0.0066] | −0.0012 [−0.0046, +0.0018] |
| Fechas 1–5 | 38 | −0.0093 [−0.0306, +0.0084] | −0.0082 [−0.0269, +0.0076] |
| Fechas 6–10 | 41 | +0.0024 [−0.0160, +0.0200] | +0.0005 [−0.0083, +0.0093] |
| Fechas 11–20 | 81 | +0.0058 [−0.0072, +0.0181] | +0.0001 [−0.0016, +0.0018] |
| Fechas 21–30 | 78 | −0.0083 [−0.0283, +0.0091] | 0 (ya es el modelo actual) |

Los ascendidos se probaron aparte, en los 174 partidos de 2023–2025 en que juega alguno: partir como en la proyección, con el promedio de los 4 más débiles, y pasar a su propia fuerza en 15 partidos da −0.0026 [−0.0202, +0.0132] (97,5 %) sobre el modelo actual. Tampoco cumple.

**El salto al aparecer el fixture**, sin partidos jugados y con los datos al 22 de diciembre de 2026 (50.000 simulaciones, puntos porcentuales):

| | Campeón, salto mayor | Descenso, salto mayor | Descenso, salto medio |
|---|---|---|---|
| Como hoy | +8,7 (U. de Chile) | +43,9 (Cobreloa) | 7,2 |
| De 0.7 a 1.0, ascendidos como hoy | −1,2 (Cobreloa) | +44,1 (Cobreloa) | 7,2 |
| De 0.7 a 1.0, ascendidos con el mismo factor | −1,1 (Cobreloa) | +28,7 (Cobreloa) | 4,6 |
| De 0.7 a 1.0, ascendidos como en la proyección | +0,1 | −0,5 | 0,2 |

La última opción quita el salto. Contra el modelo actual da −0.0019 [−0.0069, +0.0027] en 2023–2025 y −0.0023 [−0.0086, +0.0034] en 2026: no muestra una mejora ni un daño claro. Reproduce con `python src/arranque.py validar`, `probar` y `salto`.

## Decisión: las mismas fuerzas en todas partes (diciembre de 2026)

Se adoptó la última opción de la tabla anterior: de 0.7 a 1.0 en 15 partidos, con los ascendidos como en la proyección. **Es una decisión por coherencia, no por precisión, y se tomó después de ver los resultados.** No cambia lo dicho arriba: la regla no se cumplió y no hay una mejora demostrada.

- **Qué se gana:** el Cruce y la Cartelera usan las mismas fuerzas, y campeón y descenso ya no saltan al aparecer el fixture.
- **Qué se arriesga:** en 2023–2025 no se ve un daño claro, −0.0019 [−0.0069, +0.0027] de log loss contra el modelo anterior. El intervalo tampoco descarta que sea algo peor.
- **Qué no prueba:** 2026 ya estaba mirado, así que el primer torneo que la pone a prueba es 2027, con el registro.

Con los datos al 22 de diciembre de 2026 y un fixture simulado de 2027, en 100.000 simulaciones ningún equipo se mueve más de 0,4 puntos porcentuales entre la proyección y el torneo recién publicado. Antes, Cobreloa pasaba de 19 % a 63 % de descender. La página hace 10.000 simulaciones: ahí el azar solo puede mover una cifra hasta unos 1,5 puntos.

Al jugar un partido, el cambio por la cuenta de partidos es de 1,1 puntos como máximo en la probabilidad de ganar cualquier cruce (Cobreloa). El resto depende del resultado: al repetir 2026 y dos torneos 2027 simulados, partido a partido, el mayor cambio fue de 6,7 puntos; con el modelo anterior, 18,6. `tests/test_fuerzas.py` lo comprueba con partidos ficticios.

## Modelo congelado desde el 23 de diciembre de 2026 (versión v2)

El modelo de partidos queda fijo en la versión `v2` hasta que termine la primera rueda del torneo 2027 (las primeras 15 fechas). Hasta entonces no cambian las fuerzas, los parámetros ni las reglas, salvo para corregir un error real; en ese caso se anota aquí qué se corrigió y cuándo, y sube `VERSION`. Así el registro de esas fechas mide siempre el mismo modelo.

Agregar partidos nuevos no es un cambio: las fuerzas se siguen recalculando con cada resultado, con las mismas reglas.

## Experimentos que no cambiaron el modelo (diciembre de 2026)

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
