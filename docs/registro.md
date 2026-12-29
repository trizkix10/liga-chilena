# Córners, amarillas y registro de predicciones

[Volver al README](../README.md).

## Córners, amarillas y tapadas: ¿se pueden predecir?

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

## Registro de predicciones

`src/predicciones.py` guarda en la tabla `predicciones` lo que dice el modelo antes de cada partido: 1X2, goles esperados, versión y fecha y hora en UTC.

- La versión junta la del modelo de partidos y el commit, por ejemplo `v2 1a2b3c4d5e6f`, con `+cambios` si `src/` tenía cambios sin commit. `VERSION` está en `src/modelo.py` y sube cuando cambia la forma de calcular: la 1 usaba las fuerzas tal cual y la 2 las acerca al empezar el torneo. No hay predicciones guardadas con la 1.
- Solo se guardan partidos que no han empezado. El reloj se mira al calcular y otra vez justo antes de confirmar: si el Mac se durmió entremedio, no se guarda ninguna y se calculan de nuevo sin los partidos que ya empezaron. Un postergado espera a tener fecha nueva; lo ya predicho sigue valiendo.
- Una predicción guardada no se modifica ni se borra: la base lo rechaza. Si cambia la predicción o la fecha del partido, se agrega otra fila. Que cambie solo la versión no agrega filas.
- Se evalúa la última predicción anterior al inicio de cada partido, contra las frecuencias históricas de local, empate y visita que se conocían en ese momento. Los partidos por secretaría no cuentan. El intervalo se muestra desde 30 partidos.
- `data/predicciones.csv` es la copia que va en git. Sirve como prueba de la fecha solo si se sube antes del partido (`./actualizar.sh --push`). Con una base nueva, las predicciones se recuperan desde ese archivo.

## Registro de córners y amarillas

`src/registro_conteos.py` hace lo mismo con los córners y las amarillas (especificación principal, sin árbitro), en la tabla `predicciones_conteos` y en `data/predicciones_conteos.csv`: solo partidos que no han empezado, filas que la base no deja modificar ni borrar, y evaluación con la última anterior al inicio. Cada fila guarda el número esperado, la dispersión, el rango probable y lo que decían las dos bases en ese momento. `./actualizar.sh` lo corre después de bajar las estadísticas.

La página muestra solo los córners, también en «Cómo le ha ido al modelo» cuando haya partidos evaluados. Las amarillas se registran sin mostrarlas.

**Regla para las amarillas, escrita en diciembre de 2026, antes de que empiece el torneo 2027.** Al terminar 2027 se publican solo si, en los partidos registrados de ese torneo, su log loss le gana al promedio de la liga **y** al promedio del equipo, con el intervalo del 95 % (bootstrap por fechas completas) bajo cero contra cada una. Si falla contra una de las dos, siguen solo como estadística. No se cambia la especificación ni se mira otra variante para decidir. `python src/registro_conteos.py evaluar` aplica la regla, y no decide mientras queden partidos por jugar.
