# Licencia de los datos

El código tiene licencia [MIT](LICENSE). Los datos van aparte, porque la mayoría no es de este proyecto y nadie puede dar permiso sobre lo que no es suyo. **Lo que no aparece en las dos primeras partes no tiene licencia de este proyecto.**

## Lo hecho para este proyecto

[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es). Cita: "LA CABAPIO, Diego Malebran", con el link al repositorio.

- La documentación y los textos de la página.
- Los cálculos: probabilidades, goles esperados, rangos, proyecciones, fuerzas de los equipos y resultados de las pruebas.
- Lo escrito a mano: resúmenes, notas, niveles de los rumores y qué se corrige y por qué.

## Lo que viene de Wikipedia

[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es), con la autoría de los contribuyentes de Wikipedia. Si lo usas, cítalos a ellos y no solo a este proyecto. Las páginas y los cambios hechos están en [docs/fuentes.md](docs/fuentes.md).

- `web/copas.js`.
- En `web/datos.js`, los partidos de 2017 a 2021 del historial entre equipos, y en `web/estadisticas.js`, los árbitros. Llegan por [chile-primera-historica](https://github.com/miguelcarcamov/chile-primera-historica): cítala también.
- En `data/fichajes.csv` y `web/fichajes.js`, los movimientos cuyo link es el anexo de transferencias.
- En `web/planteles.js`, lo que completa a San Luis y Cobreloa y los datos de `data/planteles.csv` que vienen de Wikipedia.
- En `data/planteles.csv`, las filas cuya `fuente` es Wikipedia. El link lleva a la revisión usada, y ahí están sus autores.

## Lo ajeno, sin licencia de este proyecto

Resultados, goles, estadísticas, planteles, números de camiseta, nombres e identificadores de **ESPN** y **API-Football**; puestos y clubes tomados de **campeonatochileno.cl**; y los hechos que informan los clubes y la prensa. Están aquí para que el proyecto funcione y se pueda comprobar. No puedo autorizarte a reutilizarlos: revisa las condiciones de cada servicio. Las de ESPN son restrictivas ([detalle](docs/fuentes.md#condiciones-de-espn)).

## Archivos que mezclan las dos cosas

| Archivo | De este proyecto (CC BY-SA 4.0) | Ajeno |
|---|---|---|
| `data/planteles.csv` | `campo`, `revisado` y `nota` | `jugador_id` y `jugador`, de ESPN. `valor`: el número sale de la planilla del partido en ESPN; el puesto, de campeonatochileno.cl, ESPN o Wikipedia; el nacimiento, la estatura y la nacionalidad, del sitio del club o de Wikipedia. Lo dice `fuente` en cada fila. `equipo`: el club según ESPN |
| `data/predicciones.csv` | `hecha_en`, `p_local`, `p_empate`, `p_visita`, `goles_local` y `goles_visita` (son los esperados) y `version_modelo` | `partido_id`, `temporada`, `fecha_partido`, `local` y `visita`: el calendario de ESPN |
| `data/predicciones_conteos.csv` | Las mismas columnas de cálculo: esperados, dispersión, rangos y bases | Las mismas del calendario |
| `data/correcciones.csv` | `revisado` y `nota` | `partido_id` y `fecha_mala`, de API-Football. `fecha`, de ESPN, comprobada en Wikipedia |
| `data/fichajes.csv` y `data/tecnicos.csv` | `estado`, `anuncia`, `revisado` y `nota` | Los hechos (quién, de dónde, a dónde, cuándo), de la fuente que dice `link` |
| `data/rumores.csv` y `data/rumores_historial.csv` | `resumen`, `nivel`, `detalle` y `revisado` | Los hechos y quién los informó, de la fuente que dice cada link |
| `data/descartados.csv` | `descartado` y `motivo` | Los hechos, de la fuente que dice `link` |
| `data/avisos.csv` y `data/fuentes.csv` | `titulo`, `detalle`, `permiso`, `lectura`, `nota` y las fechas de revisión | Los hechos y direcciones, de cada sitio |
| `web/datos.js`, `web/estadisticas.js`, `web/jugadores.js`, `web/planteles.js`, `web/fichajes.js` y `web/rumores.js` | Los cálculos y los textos propios | Todo lo demás: resultados, goles, tablas, promedios, planteles y datos de los jugadores |

`data/prueba.json`, `data/conteos_validacion.csv` y `data/conteos_2026.csv` son solo cálculos. `data/partidos.csv` son partidos de ejemplo.

## Letras y nombres

Las letras de `web/letras/` tienen licencia SIL OFL 1.1, incluida en esa carpeta. Los nombres de clubes, torneos y medios son de sus dueños. Este proyecto no es oficial ni está asociado a ellos.
