# Fuentes, licencias y limitaciones

[Volver al README](../README.md).

## Fuentes y licencia

Qué se puede reutilizar y qué no, archivo por archivo: [licencia de los datos](../LICENCIA-DATOS.md).

### Condiciones de ESPN

**Las condiciones de ESPN prohíben extraer datos con programas, y este proyecto lo hace.** ESPN se rige por los [términos de uso de Disney](https://disneytermsofuse.com/english/) (última actualización: 24 de mayo de 2024; leídos el 28 de diciembre de 2026):

- Prohíben «access, monitor, copy or extract the Disney Products using a robot, spider, script, or other automated means», y nombran también «data mining or web scraping» (sección 2.B, x).
- Dan permiso solo «for your personal, noncommercial use» (sección 2.A).
- No dan derecho a «reproduce, distribute, communicate to the public, make available to the public» lo que ofrecen (sección 2.A).

`src/espn.py`, `src/estadisticas.py`, `src/jugadores.py` y `src/planteles.py` piden esos datos con un programa, dos veces al día, y la página los muestra al público. ESPN no ha dado permiso. Que la página sea gratis, sin publicidad y sin fines de lucro no cambia lo que dicen las condiciones.

Seguir así es una decisión tomada conociendo el riesgo: pueden bloquear el acceso o pedir que se retiren los datos. **Si ESPN bloquea o pide parar, se para.** No se busca otra dirección, ni otra identidad del programa, ni un intermediario para saltarlo.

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

`web/planteles.js` trae el plantel 2026 de cada equipo con los fichajes de 2027 aplicados. Sale de ESPN (tabla `planteles`, no incluida aquí), de `data/fichajes.csv` y de `data/planteles.csv`. En el mercado de pases puede estar desactualizado: ESPN todavía muestra a algunos que se fueron durante 2026.

- El que se fue, según un anuncio oficial, no aparece. Lo que falta confirmar lleva esa etiqueta. Primero van los que jugaron en Primera en 2026 y los refuerzos; los que vuelven de un préstamo van aparte y se cuentan aparte. Los movimientos de un jugador se aplican por fecha: quien vuelve de un préstamo y después se va queda solo en su equipo nuevo.
- Lo que ESPN no trae (nacimiento, estatura, nacionalidad o puesto) se completa a mano en `data/planteles.csv`, un dato por fila, con su link y la fecha en que se revisó. Sale del sitio del club y de Wikipedia; no de Transfermarkt, AiScore ni redes sociales. Solo completa lo que falta: no cambia lo que trae ESPN. Se anota si coinciden el club y el puesto. Si dos fuentes no coinciden manda el club, y una estatura con más de 3 cm de diferencia queda sin dato.
- Los números de camiseta de un equipo son todos del mismo año, y el título de la columna lo dice. Mientras el club no confirme ninguno de 2027 se muestran los de 2026, de ESPN, y solo de los que siguen: los refuerzos, los que vuelven de préstamo y los números sin confirmar van vacíos. Con el primero de 2027 confirmado (`camiseta` en `data/planteles.csv`), la columna pasa a 2027 y muestra solo los confirmados. Desde el 1 de enero no se guardan los números nuevos que ponga ESPN, porque no dice de qué año son. Los de Wikipedia no se usan, por lo mismo.
- San Luis y Cobreloa no están en la Primera 2026 de ESPN: los suyos vienen de la Copa Chile y se completan con su plantilla en Wikipedia en español (autoría: contribuyentes de Wikipedia, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es)). La página enlaza la revisión usada. Si las dos fuentes dan fechas de nacimiento distintas, queda sin dato.
- De los menores de 18 años se publica solo la edad. De quien no se sabe la edad, tampoco nacimiento, estatura ni nacionalidad. La fecha de nacimiento de un menor no se anota en `data/planteles.csv`: la revisión la rechaza.
- Si en 2026 dos jugadores figuran con el mismo número, queda solo en el que confirma la planilla de su último partido (`data/planteles.csv`). Si no se pudo confirmar, en ninguno.
- La estatura llega en pulgadas enteras, por lo que en metros puede variar en 1 o 2 cm. No se muestra en un equipo si le falta a más de la mitad.
- ESPN junta en un solo registro a dos Mario Sandoval, el de Limache y Deportes Concepción y el de Audax Italiano. Aquí van separados (`DOS_PERSONAS` en `src/nombres.py`), también en los goleadores. Desde 2017 hay otros nueve casos; dos están por confirmar (Matias Fredes en Cobresal 2022 y Diego Plaza en Coquimbo Unido 2024). El de Matías Sepúlveda en Cobresal todavía no se separa en el modelo de goleadores, porque mueve en 1 punto 11 cruces de la página (`SIN_SEPARAR` en `src/goleadores.py`).
- A otros jugadores ESPN les pone los datos de alguien del mismo nombre, como a Diego Bermúdez, de U. Católica, que ahí nació en 1982. Van como `homonimo` en `data/planteles.csv`: sus datos de ESPN no se usan, y se ponen los que confirma otra fuente.
- Cuatro jugadores que ESPN trae con el nombre a medias se completaron con otras fuentes (`COMPLETOS` en `src/nombres.py`).
- A los que ESPN escribe sin tilde se les agrega si la confirma Wikipedia (`CON_TILDE`). Otros se muestran con el nombre que usan el club, la prensa, la ANFP o Wikipedia y no con el de ESPN, como Javier Correa, que ahí figura como Marcelo (`DE_PRENSA`, con la fuente de cada uno). Su número de ESPN es el mismo y el buscador los encuentra por los dos nombres (`OTROS_NOMBRES`).

### Fichajes

`data/fichajes.csv` y `data/tecnicos.csv` se llenan a mano con anuncios de los clubes, notas de prensa y el [anexo de transferencias 2027](https://es.wikipedia.org/wiki/Anexo:Transferencias_de_la_Liga_de_Primera_2027) de Wikipedia en español (autoría: contribuyentes de Wikipedia, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es)). Cada fila lleva el link de su fuente. De la prensa se toman solo los hechos: no se copian textos. Los partidos, minutos y goles de cada jugador son de ESPN.

Los rumores van aparte, en `data/rumores.csv` y `data/rumores_historial.csv`. Cada cambio de nivel lleva los links de las notas y quién dio la información. Las reglas están en [uso.md](uso.md#agregar-un-rumor-a-mano).

### Noticias de fichajes

`src/noticias.py` busca novedades para anotar a mano ([cómo se usa](uso.md#buscar-novedades-de-fichajes)). `data/fuentes.csv` tiene cada sitio y cuenta, si se permite leerlo con un programa, el link a sus condiciones y la fecha en que se revisó (27 de diciembre de 2026).

- **Se leen 24 sitios**, por su RSS o su índice de noticias: 7 clubes (Cobreloa, Cobresal, Deportes Concepción, Huachipato, La Serena, O'Higgins y Palestino), ANFP, Campeonato Chileno, Sifup, La Tercera, Al Aire Libre, RedGol, Cooperativa, PrensaFútbol, Primera B Chile, Punto Seguido y 7 medios regionales. Todos lo permiten en su `robots.txt` o anuncian su RSS, y sus condiciones no lo prohíben. Varios no publican condiciones: ahí vale su `robots.txt`. La Tercera, Al Aire Libre y RedGol lo permiten para uso personal o no comercial.
- **Van a mano**: los otros 9 clubes (no publican un RSS al día, o su sitio no responde), FIFA, BioBioChile (su RSS se detuvo en noviembre), Emol, TNT Sports, En Cancha, El Día y El Observador (no lo permiten o no está claro).
- **Las redes sociales no se leen nunca con un programa.** Tampoco los RSS de YouTube: su `robots.txt` prohíbe `/feeds/videos.xml`. Lo mismo vale para Transfermarkt, AiScore y Google News.
- Antes de leer un sitio mira su `robots.txt` del momento. Se presenta con su nombre (`cabapio-lector`), espera 1,5 segundos entre dos peticiones al mismo sitio, no sale de su dominio y no repite lo ya leído.
- Lo encontrado queda en `data/noticias.csv`, que no se sube a git: link, quién lo informa, fecha, jugador, clubes y una palabra sobre qué dice (interés, negocian, acuerdo, anuncia, se cae, se va), que hace falta para calcular el nivel. No guarda títulos, textos, fotos, comentarios ni datos de seguidores.
- **Cuentas:** 37 comprobadas. Las de los clubes, porque las enlaza su sitio oficial; las de los 4 periodistas, porque una noticia muestra su publicación. Hay 22 cuentas y 2 sitios de clubes (Everton y San Luis, que no responden) sin comprobar: no se usan.

**Prueba del 20 al 27 de diciembre de 2026.** Leyó 1.565 links con 174 peticiones en 66 segundos; la segunda vez, 52 peticiones y 8 segundos. Entendió 73 noticias como fichajes y dejó 19 propuestas.

| Ya anotado a mano | Encontró |
|---|---|
| Movimientos de esos días, sin vueltas de préstamo | 8 de 21 |
| Vueltas de préstamo | 2 de 21 |
| Rumores abiertos | 8 de 12 |

- **Lo que se le escapa** son sobre todo salidas y vueltas de préstamo que solo aparecen en listas y resúmenes, o en medios que no se leen (TVN, El Día, El Economista). A Darío Melo lo nombraban dos títulos y no los entendió como una salida.
- **De los 8 rumores que encontró**, en 3 llegó al nivel anotado a mano (Cuevas, Reyes y Ruiz), en 4 a uno más bajo y en 1 a ninguno, porque quien lo informa no está en la lista.
- **Falsas, 3 de las 19 propuestas:** Darío Osorio a U. de Chile (la noticia trata de juveniles que irían a su club), Francisco Rossel a U. Católica (ya juega ahí) y Nicolás Diez a U. Católica (es técnico).
- **Sin fuente que valga, 3 más:** Alexis Sánchez a Colo-Colo, Jeisson Vargas a U. Católica y Nicolás Guerra a O'Higgins salen de medios de hinchas que cita la prensa. Las muestra "sin nivel".
- **El nivel suele quedar corto**, porque manda el título: de Diego Valdés a Colo-Colo dice `Suena`, aunque los textos hablan de negociación.

### Fechas corregidas

API-Football traía mal la fecha de 7 partidos de 2022–2024: seis por un día y U. de Chile–U. Católica 2023 por casi dos meses (30 de abril en vez del 28 de junio). No era la zona horaria: comparadas en hora de Chile, ESPN y Wikipedia coinciden entre sí en día y hora, y la fecha de API-Football es la distinta. Las buenas están en `data/correcciones.csv`, con sus fuentes, y se aplican cada vez que se guarda un partido.

Con la fecha mala, el modelo conocía ese clásico (3-0) antes de que se jugara al predecir mayo y junio de 2023. Se volvió a medir todo sin cambiar hiperparámetros, y ninguna conclusión de [las pruebas](modelo.md) cambió:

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
- Si ESPN cancela un partido y lo publica con otro número, los dos quedan en la base, pero cuenta uno solo: el que se jugó o, si no, el último publicado (`cargar_pendientes` en `src/modelo.py`).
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
