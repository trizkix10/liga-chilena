# Plan para revisar el modelo v2

[Volver al README](../README.md). Más: [el modelo y sus pruebas](modelo.md).

Escrito el 28 de diciembre de 2026, antes de medir nada en esta revisión. Solo se evalúa: no se cambian fuerzas, parámetros ni reglas.

**Qué no puede demostrar.** Los torneos 2023 a 2026 ya se miraron al construir el modelo. Ningún resultado de esta revisión demuestra que el modelo sea mejor ni sirve para elegir valores nuevos. La primera prueba independiente es el registro del torneo 2027.

## Datos y protocolo común

- Copia de la base al 27 de diciembre de 2026: 2.332 partidos de Primera, 2017–2026.
- Modo móvil: antes de cada día de partidos se entrena solo con lo jugado antes de ese día. Los partidos por secretaría no cuentan.
- Torneos evaluados: 2023, 2024, 2025 y 2026 (958 partidos).
- Medida principal: log loss de local, empate y visita. Secundarias: RPS y Brier.
- Intervalos del 95 % con bootstrap pareado de 10.000 sorteos y semilla 0. Se sortean días de partidos completos. Se repite sorteando temporadas completas, pero con cuatro temporadas ese intervalo es solo orientativo.

## Pruebas principales

Son cinco y se corrigen juntas con el método de Holm, al 5 %. El valor p sale del mismo bootstrap por días, a dos lados.

| | Pregunta | Pasa si |
|---|---|---|
| P1 | ¿Le gana a las frecuencias históricas en log loss, 2023–2026? | Diferencia bajo 0 después de Holm |
| P2 | ¿Le gana a Elo con sus valores por defecto? | Ídem |
| P3 | ¿Le gana a un Poisson simple, sin ridge ni Dixon-Coles? | Ídem |
| P4 | ¿Le gana a sí mismo sin el ajuste de Dixon-Coles? | Ídem |
| P5 | ¿Las probabilidades están bien calibradas? | La recalibración (pendiente e intercepto) no se distingue de 1 y 0 |

Que una prueba no pase significa "no demostrado", no "es peor". Se informa siempre la diferencia con su intervalo.

## Comprobaciones con respuesta conocida

Aquí hay una respuesta correcta, así que se aprueba o se falla.

- **a) Reproducir.** Las cifras publicadas de `docs/modelo.md` tienen que salir iguales a los decimales publicados. Un Dixon-Coles programado aparte, sin usar `src/modelo.py`, tiene que dar las mismas fuerzas y probabilidades con los mismos parámetros: diferencia máxima de 0,001 en probabilidad.
- **b) Recuperar fuerzas conocidas.** 200 torneos de 16 equipos y 240 partidos, más tres torneos previos, con fuerzas, localía y ρ parecidas a las reales. Se informa el error y el sesgo de ataque, defensa, localía y ρ. Para los rangos: las probabilidades de campeón y descenso se comparan con lo que pasó en cada torneo simulado, y el rango del 80 % de los puntos tiene que contener entre 75 % y 85 %. Se hace con fuerzas que no cambian y con fuerzas que cambian entre torneos.
- **c) Fugas.** Se cambian por marcadores absurdos (15-0) todos los resultados desde una fecha: ninguna predicción anterior puede cambiar, ni en el último decimal. Se prueba con tres fechas de corte. Además, al mezclar los resultados al azar entre partidos la ventaja sobre la base tiene que desaparecer: 20 mezclas, y la diferencia media no puede quedar bajo 0.

## Descripción, sin aprobar ni fallar

- **d) Supuestos.** Goles observados y esperados de 0 a 6 o más; varianza contra media; empates, 0-0 y 1-1; localía por año; ascendidos. Se marca lo que se aleja más de lo que explica el azar, con la corrección de Holm dentro del grupo.
- **e) Calibración.** Por tramos fijos de 0,1 en partidos, con cantidad de casos e intervalo de Wilson. Campeón y descenso: solo hay cuatro torneos, así que se describe sin concluir. Goleadores (2026), córners y rangos de jugadores: con las mismas salidas de sus programas.
- **f) Comparación completa.** Frecuencias, Elo, Poisson simple y sin Dixon-Coles, en log loss, RPS y Brier, por temporada y en total. Todo lo que no es P1–P4 es exploratorio.
- **g) Sensibilidad.** De a un parámetro: vida media 180, 270, 365, 540 y 730 días; ridge 1, 2, 3, 5 y 10; `REGRESION` 0,5, 0,6, 0,7, 0,85 y 1; `RUEDA` 5, 10, 15, 20 y 30. Se mira si el resultado es estable cerca del valor usado. **No se elige ningún valor nuevo, aunque alguno salga mejor.**
- **h) Cuántos partidos faltan.** Con la ventaja y la variación por día observadas en P1–P4, cuántos partidos y torneos harían falta para detectarla con 80 % de potencia al 5 %.
- **i) Lo que dice la literatura.** Al menos cinco artículos abiertos y leídos, con link: en qué coincide el modelo y en qué no.

## Lo que se decide de antemano

- No se agregan pruebas principales después de ver los resultados. Lo que se agregue va marcado como exploratorio.
- Si una comprobación con respuesta conocida falla, se busca primero un error en esta revisión y después en el modelo. Un error real del modelo se informa: no se corrige aquí.
- Los resultados se publican todos, también los que no favorezcan al modelo, en `docs/revision.md`.
