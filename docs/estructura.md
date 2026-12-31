# Estructura del repositorio

[Volver al README](../README.md).

```
liga-chilena/
├── data/
│   ├── liga.db               # base SQLite (no se sube a git)
│   ├── partidos.csv          # datos de ejemplo (solo lo usa tabla.py)
│   ├── fichajes.csv          # mercado de pases, se llena a mano
│   ├── tecnicos.csv          # cambios de técnico, se llena a mano
│   ├── avisos.csv            # avisos sobre un equipo en Fichajes; se ocultan solos a los 7 días sin revisar
│   ├── descartados.csv       # salidas y llegadas falsas o todavía sin respaldo suficiente; solo vuelven con una noticia posterior
│   ├── rumores.csv           # rumores del mercado, se llena a mano
│   ├── rumores_historial.csv # cada cambio de nivel de un rumor; solo se agregan filas al final
│   ├── fuentes.csv           # sitios y cuentas de clubes, periodistas y medios, con su permiso de lectura; a mano
│   ├── noticias.csv          # lo que encuentra src/noticias.py: links, sin textos (no se sube a git)
│   ├── planteles.csv         # lo que ESPN no trae o trae mal en los planteles, a mano y con su fuente
│   ├── correcciones.csv      # fechas de partidos corregidas, con sus fuentes
│   ├── predicciones_conteos.csv # registro de córners y amarillas (ídem)
│   ├── prueba.json           # prueba hacia atrás contra la base (la crea src/prueba.py)
│   └── predicciones.csv      # registro de predicciones (lo crea actualizar.sh; no editar a mano)
├── docs/                     # esta documentación y sus gráficos (resultado.svg, de src/prueba.py; calibracion.svg, de src/revision.py)
├── src/
│   ├── db.py                 # conexión a PostgreSQL o SQLite
│   ├── datos.py              # descarga desde API-Football
│   ├── correcciones.py       # aplica data/correcciones.csv al guardar partidos
│   ├── espn.py               # descarga desde ESPN (partidos, goles y planillas)
│   ├── historica.py          # importa Primera 2017–2021
│   ├── primera_b.py          # importa Primera B y Copa Chile (tabla otros_partidos)
│   ├── copas.py              # genera web/copas.js: copas 2026 y camino a Primera (solo informativo)
│   ├── fichajes.py           # revisa los fichajes y genera web/fichajes.js
│   ├── rumores.py            # revisa los rumores y genera web/rumores.js; solo los lee noticias.py, para comparar
│   ├── fuentes.py            # cuentas comprobadas, qué sitios se pueden leer y nombre de cada link
│   ├── noticias.py           # recolector de noticias de fichajes: solo propone, no cambia nada
│   ├── conteos.py            # modelo de córners, amarillas y tapadas, con su validación
│   ├── registro_conteos.py   # córners y amarillas predichos antes de cada partido, y su evaluación
│   ├── estadisticas.py       # tarjetas, córners, tapadas, tiros, árbitro y público; genera web/estadisticas.js
│   ├── planteles.py          # planteles con los fichajes aplicados; genera web/planteles.js
│   ├── divisiones.py         # modelo con las dos divisiones juntas (no se usa en la página)
│   ├── goleadores.py         # tabla de goleadores, rachas y probabilidad de marcar
│   ├── jugadores.py          # minutos, goles y tiros por jugador y partido (ESPN)
│   ├── proyeccion.py         # proyección de cada jugador para la temporada siguiente
│   ├── candado.py            # una sola actualización a la vez
│   ├── migrar.py             # copia SQLite → PostgreSQL
│   ├── nombres.py            # unificación de nombres de equipos
│   ├── modelo.py             # modelo Dixon-Coles + ridge y evaluación
│   ├── comparar.py           # comparación de modelos (estática y móvil)
│   ├── prueba.py             # modelo contra base en los torneos terminados, para la página y el README
│   ├── arranque.py           # experimento: acercar las fuerzas al empezar un torneo
│   ├── revision.py           # revisión del modelo v2: solo mide, según docs/plan-revision-modelo.md
│   ├── modelos_nuevos.py     # Elo y pi-ratings (candidatos comparados)
│   ├── experimentos.py       # ascendidos, vida media × ridge, ratings y combinación
│   ├── predicciones.py       # registro de predicciones y su evaluación
│   ├── torneo.py             # qué torneo se muestra, quién bajó y quién subió (lo único que se edita)
│   ├── simulacion.py         # Monte Carlo del torneo en curso
│   ├── prediccion_2027.py    # proyección del torneo siguiente
│   ├── exportar.py           # genera web/datos.js
│   ├── politica.py           # política de seguridad de la página: córrelo si cambias un <script> de web/index.html
│   ├── porcentajes.py        # local, empate y visita en enteros que suman 100 (solo para mostrarlos)
│   ├── api.py                # API con FastAPI
│   ├── app.py                # página con Streamlit
│   └── tabla.py              # tabla de posiciones (ejercicio inicial)
├── tests/
│   ├── base_temporal.py      # una base temporal nueva para cada clase de pruebas
│   ├── test_calculos.py      # Dixon-Coles, peso temporal, tabla de puntos, desempates, secretaría y autogoles
│   ├── test_pagina.py        # las cuentas de la página en JavaScript dan lo mismo que las de Python
│   ├── test_correcciones.py  # fechas corregidas: volver a descargar no devuelve la mala
│   ├── test_divisiones.py    # pruebas de Primera B, Copa Chile y el modelo de dos divisiones
│   ├── test_arranque.py      # el experimento de las fuerzas al empezar hace lo que dice su regla
│   ├── test_fuerzas.py       # las mismas fuerzas en todas partes y sin saltos
│   ├── test_conteos.py       # modelo de córners, amarillas y tapadas, con datos inventados
│   ├── test_registro_conteos.py # registro de córners y amarillas, en una base temporal
│   ├── test_estadisticas.py  # enlace con ESPN, datos que faltan, descarga y planteles
│   ├── test_fichajes.py      # validador de fichajes, unión con los goles e historial entre equipos
│   ├── test_rumores.py       # niveles, historial de solo agregar y que los rumores no cambien nada más
│   ├── test_noticias.py      # recolector: homónimos, cuentas falsas, links repetidos, robots.txt y que no cambie nada; sin red
│   ├── test_webkit.py        # fichas, "Ver más", buscador y letra al doble, en WebKit; se salta si no está Playwright
│   ├── test_documentos.py    # los enlaces entre el README y docs/ llevan a algo que existe
│   ├── test_automatico.py    # cuándo se detiene la actualización automática, cortes, reposo, reintentos, candado, Docker y avisos; en clones temporales
│   ├── test_espn.py          # una respuesta vacía, a medias o cambiada de ESPN no reemplaza lo guardado o se avisa
│   ├── test_historica.py     # prueba del importador de 2017–2021
│   ├── test_nombres.py       # nombres de jugadores e identidad por número de ESPN
│   ├── test_jugadores.py     # minutos, goles y datos que faltan de cada jugador en un partido
│   ├── test_proyeccion.py    # la proyección de jugadores no usa datos futuros
│   ├── test_politica.py      # la política de seguridad calza con los scripts de la página
│   ├── test_porcentajes.py   # los tres porcentajes de los 240 cruces suman 100
│   ├── test_predicciones.py  # pruebas del registro en una base temporal
│   └── test_torneo.py        # sin fixture, sin jugar, primera fecha a medias y en curso
├── web/
│   ├── index.html            # página sin servidor
│   ├── icono.svg, icono.png  # ícono de la página y de Streamlit
│   ├── 404.html, robots.txt, sitemap.xml   # dirección que no existe y datos para los buscadores
│   ├── compartir.png         # imagen que se ve al compartir el link
│   ├── letras/               # las letras de la página, solo con los caracteres del español, y sus licencias (SIL OFL 1.1)
│   ├── fichajes.js           # generado por src/fichajes.py (no editar a mano)
│   ├── rumores.js            # generado por src/rumores.py (no editar a mano)
│   ├── estadisticas.js       # generado por src/estadisticas.py (no editar a mano)
│   ├── planteles.js          # generado por src/planteles.py (no editar a mano)
│   ├── jugadores.js          # generado por src/proyeccion.py (no editar a mano); se carga al llegar a Goleadores
│   └── datos.js              # generado por src/exportar.py (no editar a mano)
├── .streamlit/config.toml    # Streamlit solo en este computador y sin enviar estadísticas de uso
├── .github/workflows/        # pruebas y publicación en cada push a main, y un aviso diario si la página está atrasada
├── actualizar.sh             # actualiza base, datos de ESPN y los de la página
├── automatico.sh             # corre actualizar.sh --push dos veces al día con launchd, y la reintenta si el Mac dormía o no había conexión
├── registros/                # lo que dejó cada corrida automática (no se sube a git)
├── docker-compose.yml        # PostgreSQL en 127.0.0.1:5433
├── LICENSE                   # MIT, para el código
├── LICENCIA-DATOS.md         # qué datos se pueden reutilizar y cuáles no, columna por columna
├── .env.example              # plantilla de .env (sin valores reales)
└── requirements.txt
```
