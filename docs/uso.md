# Instalación, uso y mantenimiento

[Volver al README](../README.md).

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
./actualizar.sh --push   # además, si cambiaron los datos (página, predicciones, fichajes, rumores o planteles), commit de esos archivos y git push
```

Cada push a `main` corre todas las pruebas en GitHub Actions, también si solo cambia código. Si pasan, publica la carpeta `web/`, y nada más del repo, en https://trizkix10.github.io/liga-chilena/ (`.github/workflows/pagina.yml`). Si una falla, la página queda como estaba. `./actualizar.sh --push` la actualiza así con los datos nuevos.

Se puede correr desde cualquier carpeta. Solo corre una actualización a la vez: si hay otra, espera a que termine. El script:

1. Activa `venv/`.
2. Abre Docker Desktop si está cerrado y espera hasta 90 segundos a que responda.
3. Corre `docker compose up -d` y espera a que `liga-db` esté *healthy*.
4. Descarga los partidos y los goles del torneo en curso. Si ESPN trae menos del 90 % de los partidos guardados de un torneo, o un equipo que no está en `src/nombres.py`, no guarda nada y se detiene. Usa el año del torneo, no el de hoy: es el más antiguo con partidos por jugar y, si ya no le queda ninguno, pide también el siguiente. Los goles se piden para los partidos que todavía no están en la base y, durante 14 días, para los que no suman el marcador; pasados dos días, avisa: a ESPN le faltan goles o el resultado lo fijó el Tribunal y falta anotarlo en `SECRETARIA`, en `src/espn.py`. También avisa, en cada corrida, si ESPN cambia el marcador de un partido cuyos goles ya cuadraban o lo trae otra vez por jugar: publica lo que dice ESPN, conserva los goles que había y espera a que lo revises.
5. Guarda las predicciones nuevas y actualiza `data/predicciones.csv`.
6. Descarga de ESPN las estadísticas de los partidos que falten y, si tienen más de un día, los planteles. Si algo de esto falla, avisa y sigue: lo que falte se pide la próxima vez. Entre medio guarda las predicciones de córners y amarillas en `data/predicciones_conteos.csv`; si falla, también avisa y sigue.
7. Corre `src/exportar.py`, `src/fichajes.py exportar` y `src/rumores.py exportar`. Si `data/fichajes.csv` o los archivos de rumores tienen un error, lo muestra y sigue: la página conserva los anteriores.
8. Corre `src/estadisticas.py exportar`, `src/planteles.py exportar` y `src/proyeccion.py exportar`. Si uno falla, avisa y sigue con lo que ya estaba en la página.
9. Muestra el último partido guardado, cuántos partidos nuevos hay y si cambió `web/datos.js` (sin contar la fecha de generación).

Con `--push` solo se hace commit de `web/datos.js`, `data/predicciones.csv`, `data/predicciones_conteos.csv` y, si pasan la revisión, `data/fichajes.csv`, `data/tecnicos.csv`, `data/avisos.csv`, `data/descartados.csv` y `web/fichajes.js`, y `data/rumores.csv`, `data/rumores_historial.csv` y `web/rumores.js`; también de `web/estadisticas.js`, `web/planteles.js`, `web/jugadores.js` y `data/planteles.csv` si cambió algo más que la fecha. El mensaje es `Actualiza datos de la liga (AAAA-MM-DD)`. Si ninguno cambió respecto del último commit, lo dice y termina sin error. Si Docker, ESPN o la base fallan, el script se detiene con un mensaje que dice qué revisar.

### Respaldar y restaurar la base

Lo que no se puede volver a descargar igual, el registro de predicciones, también está en git (`data/predicciones.csv` y `data/predicciones_conteos.csv`). Un respaldo de la base ahorra horas de descargas. Antes de un cambio grande:

```bash
mkdir -p respaldos   # git ignora esta carpeta
docker exec liga-db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > "respaldos/liga_$(date +%Y-%m-%d_%H%M).dump"
```

Para restaurar uno, en orden. La base actual no se toca hasta el paso 4, y queda guardada con otro nombre hasta el 6:

1. **Detén la actualización automática:** `./automatico.sh pausar`. Cierra también la API y Streamlit, si están abiertas.
2. **Restaura en una base aparte.** Si algo falla, borra `liga_nueva` y empieza de nuevo: la tuya sigue igual.

   ```bash
   RESPALDO=respaldos/liga_2026-12-27_1200.dump   # el que quieras restaurar
   docker exec liga-db sh -c 'createdb -U "$POSTGRES_USER" liga_nueva'
   docker exec -i liga-db sh -c 'pg_restore -U "$POSTGRES_USER" -d liga_nueva --exit-on-error' < "$RESPALDO"
   ```

3. **Mira que esté completa.** Cada torneo debe tener sus partidos (240 desde 2022).

   ```bash
   docker exec liga-db sh -c 'psql -U "$POSTGRES_USER" -d liga_nueva -c "SELECT temporada, COUNT(*) FROM partidos GROUP BY temporada ORDER BY temporada"'
   ```

4. **Cambia una por otra.** La actual queda como `liga_antes`.

   ```bash
   docker exec liga-db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "ALTER DATABASE \"$POSTGRES_DB\" RENAME TO liga_antes" -c "ALTER DATABASE liga_nueva RENAME TO \"$POSTGRES_DB\""'
   ```

5. **Ponla al día y revisa la página:** `./actualizar.sh`. Las predicciones que estén en git y no en el respaldo se recuperan solas. Después, `./automatico.sh instalar`.
6. **Cuando todo esté bien,** borra la anterior: `docker exec liga-db sh -c 'dropdb -U "$POSTGRES_USER" liga_antes'`.

### Actualización automática

`automatico.sh` corre `./actualizar.sh --push` con launchd, todos los días a las 10:00 y 23:30. Se instala una vez, desde `main`:

```bash
./automatico.sh instalar   # lo programa; también lo reanuda después de pausar o de un rechazo de ESPN
./automatico.sh estado     # la última corrida, la última buena, la última falla con su causa y si hay un reintento pendiente
./automatico.sh probar     # una corrida completa con launchd, sin publicar
./automatico.sh pausar     # deja de correr; conserva los registros
./automatico.sh quitar     # lo saca y borra los registros
```

**Cuándo corre.** Si el Mac estaba dormido a esa hora, corre cuando alguien lo abre, una sola vez aunque se haya saltado varias. Al iniciar sesión corre solo si la última actualización buena tiene más de 8 horas; para eso instala un segundo agente, `cl.lacabapio.actualizar.inicio`. La hora es la del Mac: `instalar` avisa si no es la de Chile.

**Reintentos.** Un tercer agente, `cl.lacabapio.actualizar.reintento`, mira cada 5 minutos si quedó algo pendiente y, si no, sale al instante. Una corrida queda pendiente si el Mac dormía a la hora programada, si se durmió a la mitad y algo falló, o si no hubo conexión con ESPN o GitHub.

- **Espera a que el Mac esté despierto de verdad.** Con la tapa cerrada, macOS despierta por unos segundos cada cierto rato y ahí también dispara lo programado. El 28 de diciembre de 2026 las dos corridas partieron así y se cortaron: `caffeinate` no evita ese reposo. Con la tapa cerrada y otra pantalla conectada, el Mac cuenta como despierto.
- **Tiene tope.** Hasta 3 reintentos por cada corrida programada, a los 10, 30 y 60 minutos. Sin internet no gasta ninguno: solo mira si GitHub responde, y a ESPN no le pide nada.
- **El límite de 30 minutos no cuenta el tiempo dormido.**
- **Si ESPN rechaza la conexión, no se reintenta:** queda detenida, como dice abajo.

**Si ESPN rechaza la conexión (401, 403 o 429), la automática queda detenida hasta que tú decidas.** Se detiene en esa petición, no publica nada, deja una marca en `registros/estado/bloqueo` y avisa una sola vez. Con la marca, nada automático le pide algo a ESPN: ni a la hora programada, ni al iniciar sesión, ni en un reintento, ni con `probar`. También la deja un rechazo en `./actualizar.sh` a mano.

- `./automatico.sh estado` dice que está detenida, desde cuándo y cómo reanudar.
- **Solo se reanuda con `./automatico.sh instalar`.** Una actualización a mano que salga bien no la reanuda. `quitar` borra la marca con todo lo demás, pero no deja nada programado.
- `./actualizar.sh` a mano sí le pide datos a ESPN aunque haya marca: ahí lo decides tú.
- No se prueba otra dirección, otra identificación ni otra forma de pedir para esquivar el rechazo.

**Lo que NO hace:**

- **No busca fichajes, rumores ni avisos, ni los publica.** Esos los revisas tú. Tampoco toca `web/fichajes.js` ni `web/rumores.js`.
- **No corre con el Mac apagado** ni con la sesión cerrada.
- **No guarda la predicción de un partido si no corrió antes de que empezara.** Esa predicción se pierde: no se puede agregar después.
- **No reintenta las demás fallas** (una prueba, cambios sin guardar, datos raros de ESPN): avisa y espera a la hora siguiente.

**Se detiene sin tocar nada** si la carpeta no está en `main`, si hay cambios sin guardar en `data/`, `web/`, `src/`, `tests/` o los scripts (que solo haya cambiado la fecha no cuenta), si `main` no es igual a `origin/main` o si hay otra actualización corriendo. El candado es del sistema: se suelta solo aunque el Mac se apague a la mitad.

**No publica** si ESPN falla en los partidos o los goles, responde vacío, trae muchos menos partidos o un equipo desconocido, si falla el registro de predicciones o `web/datos.js`, si una prueba falla o si alguien editó los fichajes mientras corría. En todos esos casos los archivos vuelven a como estaban. Si se corta de golpe, la corrida siguiente los ordena.

**Una falla menor no frena lo importante.** Si falla algo de estadísticas, córners, planteles o jugadores, esa parte queda como estaba, los resultados y las predicciones se publican igual y un solo aviso al final dice qué falló. Si una parte falla 3 corridas seguidas, lo dicen el aviso y `estado`.

**Con `fichajes`.** Pueden correr a la vez. Si la automática está corriendo, `fichajes` espera su turno. Mientras tengas fichajes sin publicar, la automática no corre y lo avisa: publícalos o descártalos.

**Avisos.** Si falla algo que no se arregla solo, con el motivo. Las fallas por reposo o conexión no avisan en cada intento: hay un solo aviso si pasa más de un día sin una actualización buena. Una corrida que encuentra otra en curso no avisa. macOS los muestra a nombre de Editor de Scripts: si no aparecen, actívalos en Ajustes › Notificaciones.

**Si el Mac está apagado,** avisa GitHub. Una vez al día, `.github/workflows/vigilar.yml` mira la página publicada; si hubo partidos y los datos no se actualizaron, falla y GitHub manda un correo. Sin partidos por jugar no avisa. Se puede correr a mano en la pestaña Actions, y GitHub lo apaga si el repositorio pasa 60 días sin actividad.

**Registros.** Cada corrida deja el suyo en `registros/`, que git ignora. Se borran a los 30 días. No llevan claves.

**Docker y memoria.** Si Docker ya estaba abierto, no lo toca. Si estaba cerrado, lo abre sin ventanas, anota qué contenedores partieron solos (los de otros proyectos con reinicio automático) y lo cierra al terminar aunque estén ellos, también si algo falla. No lo cierra si:

- hay un contenedor que no partió solo;
- alguien está conectado a un puerto de alguno;
- se abrió la ventana de Docker Desktop, aunque esté minimizada;
- no puede comprobar algo de lo anterior.

En esos casos deja Docker abierto con su ventana. Mientras corre, un clic en Docker no muestra nada, porque se abrió sin interfaz: para verla, `open docker-desktop://dashboard/open`. No se da cuenta de un `docker build` en curso.

Corre con prioridad baja. Medido el 27 de diciembre de 2026 en un Mac de 16 GB: una corrida completa demora unos 5 minutos (casi 3 son las pruebas, que solo corren si hay algo que publicar), Python llega a 482 MB y Docker a 5,3 GB, con contenedores de otros proyectos abiertos. `liga-db` sola usa unos 80 MB; casi todo lo demás es la máquina virtual de Docker.

### Agregar un fichaje a mano

1. Agrega una línea al final de `data/fichajes.csv`, en este orden: `jugador,puesto,sale_de,llega_a,tipo,fecha,estado,anuncia,link,link_2,revisado,nota`. Lo que no sepas se deja vacío (sin dato). Por ejemplo:

   ```
   Juan Pérez,Delantero,Colo-Colo,Everton,libre,2027-01-05,oficial,club,https://sitio-del-club.cl/nota,,2027-01-05,
   ```

2. Corre `python src/fichajes.py validar`. Si hay un error, dice la línea y qué corregir.
3. Corre `python src/fichajes.py exportar` y abre `web/index.html`.

- `tipo`: compra, libre, préstamo, retorno (vuelve de un préstamo) o retiro (deja el fútbol).
- `estado`: es `oficial` solo si lo anunció un club (`anuncia` = club) o si lo confirman dos sitios distintos (`link` y `link_2`). Si no, `por confirmar`. Los rumores van aparte (abajo).
- `fecha`: si lo anunció un club, la del anuncio. Si no, la de la nota: la página la muestra como "Informado el…".
- Un traspaso entre dos equipos de Primera es una sola fila: la página lo muestra en los dos.
- Si se confirma algo que ya estaba, edita su fila en vez de agregar otra. Los técnicos van en `data/tecnicos.csv`.
- Los partidos, minutos y goles se unen solos, por nombre completo y club anterior. Si hay dudas no se unen y el comando lo avisa; los casos comprobados a mano van en `OTRO_NOMBRE` (`src/fichajes.py`). Si el jugador está en `DE_PRENSA` (`src/nombres.py`), va con ese nombre.
- En la página, el nombre de cada jugador abre su ficha, con un link propio (`?ficha=luis-pavez-u-catolica`). Su resumen sale de los datos de la fila y de la `nota`.

- En el celular la tarjeta muestra quién, de dónde a dónde, el tipo, la fecha y el estado. Las fuentes, la nota y los números están en la ficha.

- **Ante noticias contradictorias manda la más reciente**, y lo que confirma el club pesa más que una posibilidad de la prensa.

### Si un movimiento es falso o no tiene respaldo suficiente

Saca su fila de `data/fichajes.csv` y anótalo en `data/descartados.csv`, para que la misma nota u otra anterior no lo traiga de vuelta: `jugador,club,descartado,fecha,link,motivo`. Ese archivo guarda dos cosas: lo que resultó falso y lo que todavía no tiene respaldo suficiente, como "podría irse". Estar ahí no quiere decir que el jugador siga en el club: eso lo dice el `motivo`.

- `descartado`: `sale` (su salida de `club`) o `llega` (su llegada a `club`).
- `fecha` y `link`: los de la noticia que lo desmintió. Si solo era una posibilidad, los de la nota que la daba.
- `motivo`: si es falso, quién lo desmintió; si solo era una posibilidad, dilo así.
- **Solo vuelve con una noticia posterior a esa fecha.** `fichajes.py validar` y `exportar` fallan si la fila tiene esa fecha, una anterior o ninguna, si la dirección de su `link` lleva una fecha que no es posterior o si es el mismo `link` descartado.
- La fila de `data/descartados.csv` no se borra aunque el movimiento vuelva después.

### Avisos sobre un equipo

`data/avisos.csv` lleva los avisos que van arriba en Fichajes, como que un club no puede inscribir jugadores: `equipo,titulo,detalle,link,link_2,revisado`. El título va sin punto final.

- **Vencen solos.** Si pasan más de 7 días desde `revisado`, la página deja de mostrarlo, aunque nadie la vuelva a publicar. `fichajes.py validar`, `fichajes.py exportar` (y con él `./actualizar.sh`) y `noticias.py` lo recuerdan.
- Para renovarlo, mira sus links, cambia `revisado` y corre `python src/fichajes.py exportar`. Si ya no corre, borra la fila.

### Agregar un rumor a mano

Los rumores van en `data/rumores.csv` y `data/rumores_historial.csv`, aparte de los fichajes. Solo se ven en Fichajes, en su propia lista: no cambian los planteles, Quién marca, Comparar jugadores ni el modelo.

1. Abre la noticia y mira quién dio la información: el medio que publica o alguien a quien cita.
2. Agrega el rumor a `data/rumores.csv`: `jugador,puesto,sale_de,llega_a,tipo,resumen,link_resumen,revisado`. Es una fila por jugador y club al que iría. `link_resumen` es opcional: la noticia de un dato del resumen que no está en el historial. No cuenta para el nivel.
3. Agrega su nivel **al final** de `data/rumores_historial.csv`: `jugador,llega_a,nivel,fecha,detalle,link,origen,link_2,origen_2`. El nivel que se muestra es el de la última fila.
4. Corre `python src/rumores.py validar` y después `python src/rumores.py exportar`.

| Nivel | Cuándo |
|---|---|
| `Suena` | Un medio conocido informa interés. También va aquí todo lo que informe una sola fuente, aunque diga que está cerrado. |
| `Negocian` | Dos medios distintos informan conversaciones o una oferta. |
| `Casi listo` | Dos medios distintos informan acuerdo o exámenes médicos, sin anuncio. |
| `Oficial` | Cumple las reglas de siempre y ya tiene su fila oficial en `data/fichajes.csv`. |
| `Se cayó` | Lo desmintieron, firmó en otro club o cerró el mercado sin que llegara. |

Cada nivel tiene su color en la página: amarillo, naranjo, azul, verde y gris, en el orden de la tabla. Se definen en un solo lugar, las clases `.n-…` de `web/index.html`, y el nombre del nivel siempre va escrito. `por confirmar` no es un nivel y no lleva color.

- **Dos medios que citan la misma fuente cuentan como uno.** `origen` es quien dio la información: si RedGol y La Tercera citan al mismo periodista, los dos llevan su nombre y no alcanzan para `Negocian`. Si el medio informa por su cuenta, va el nombre del medio.
- **Una fuente que no dice de dónde lo sabe y solo lo menciona al pasar no alcanza para subir de nivel.** El comando no puede detectarlo: hay que leer la noticia.
- Un medio conocido es uno de la lista `MEDIOS` (`src/fichajes.py`). Agrega ahí los que falten. También sirve la publicación de una cuenta comprobada de `data/fuentes.csv`, con su dueño en `origen`: la ficha la muestra como "X de César Luis Merlo" o "Instagram de Colo-Colo". `validar` no abre las redes sociales: avisa para que las abras tú.
- `resumen` y `detalle` van con palabras propias, sin copiar la noticia. El resumen lleva 1 o 2 frases. Solo temas deportivos: nada de vida privada, salud ni sueldos. Tampoco fotos ni escudos.
- `fecha` es la de la noticia que cambia el nivel. Se agrega una fila solo cuando el nivel cambia, para arriba o para abajo.
- **El historial no se reescribe.** Se compara con todas sus versiones guardadas en git: si una fila guardada cambia, se borra o se mueve, el comando y las pruebas fallan. Un error ya guardado se corrige con otra fila. Los que se cayeron no se borran.
- Un rumor se anota antes de saber cómo termina. Si ya es oficial, va directo a `data/fichajes.csv`: agregarlo después inflaría los que se cumplen.

**Cómo calzan con los "por confirmar" de `data/fichajes.csv`:**

- Una llegada nueva sin anuncio va solo en `data/rumores.csv`. `por confirmar` queda para lo que no es un rumor: salidas sin confirmar, vueltas de préstamo y opciones de compra.
- Si alguien está en los dos archivos con el mismo destino, la página lo muestra una sola vez, en Rumores. Su fila en `data/fichajes.csv` sigue marcándolo "por confirmar" en Planteles y Quién marca, igual que antes.
- Si un club anunció la salida y el destino es un rumor, la salida está en Fichajes y el destino en Rumores. Los dos abren la misma ficha.
- Cuando se hace oficial: edita su fila en `data/fichajes.csv` (o agrégala) y agrega `Oficial` al historial. Si se cae: agrega `Se cayó` y quita su fila `por confirmar`. El comando avisa si falta uno de los dos pasos.

**Cuántos se cumplen.** `python src/rumores.py validar` cuenta, para cada nivel, los rumores cerrados que pasaron por él y cuántos terminaron en oficial. La página muestra el porcentaje de un nivel desde 30 casos cerrados, con su intervalo del 95 % (Wilson) y la cantidad de casos. Un rumor que se cae y vuelve a sonar son dos casos.

### Buscar novedades de fichajes

`src/noticias.py` lee los RSS e índices permitidos y propone qué anotar. **Nunca publica ni cambia `data/fichajes.csv`, los rumores, su historial ni el modelo**: lo que sirva lo copias tú, después de leer la noticia, con los pasos de arriba. No está en `actualizar.sh` y no cuesta nada: usa solo sitios públicos, sin claves ni cuentas. Necesita la base, de donde saca los equipos del torneo; si no la encuentra, lo dice.

```bash
python src/noticias.py novedades            # lee lo de los últimos 3 días y propone
python src/noticias.py novedades --dias 7   # lo mismo, con más días
python src/noticias.py agregar LINK         # anota a mano una publicación de X, Instagram o YouTube, o una noticia
python src/noticias.py revisar              # abre en tu navegador las cuentas de los clubes sin novedades, de a 3
python src/noticias.py fuentes              # revisa data/fuentes.csv y muestra qué se lee y qué va a mano
```

**`novedades`** junta lo que habla del mismo jugador y destino, y lo ordena en posibles anuncios oficiales, rumores nuevos, cambios de lo ya anotado y contradicciones. De cada uno da el jugador, los clubes, la fecha, quién lo informa, los links y el nivel que tendría con la tabla de arriba. Al final dice qué clubes quedaron sin ninguna noticia. Conviene correrlo a diario: RedGol y PrensaFútbol solo publican los últimos dos días. No repite los links ya leídos.

**`agregar`** sirve para lo que viste en una red social. No abre el link: pregunta jugador, clubes, fecha y qué dice, y comprueba la cuenta en `data/fuentes.csv`. Rechaza una cuenta sin comprobar (y avisa si se parece a una comprobada), una publicación borrada, una captura y un link repetido.

**`revisar`** solo abre páginas en tu navegador; no lee nada de ellas. Termina con la lista de la FIFA de clubes que no pueden inscribir.

Cómo decide:

- Es oficial solo si lo anuncia la cuenta comprobada o el sitio de uno de los dos clubes. Si la prensa lo da por anunciado, lo pone entre los posibles anuncios y avisa que falta ver la publicación.
- El origen es el citado, no el medio. Un periodista es una sola fuente, aunque lo citen diez medios. Si no está en `data/fuentes.csv`, o es un medio de hinchas, aparece como "sin anotar" y no da nivel.
- Avisa si hay más de un jugador con ese nombre o si la noticia no nombra al club que se le conoce.
- No toma en cuenta noticias publicadas antes de que abriera el mercado, aunque el sitio las haya cambiado hace poco.
- Lo que dicen las noticias son datos: solo busca nombres, clubes y palabras de una lista (`SENALES`).

Lee títulos con reglas simples y **se equivoca**: puede entender mal el destino, tomar por fichaje a alguien nombrado al pasar o no ver una salida que solo aparece en un resumen. Los resúmenes del mercado, con muchos jugadores, los deja como links para leer a mano. En la prueba del 20 al 27 de diciembre de 2026 encontró 8 de los 21 movimientos anotados esos días, sin contar vueltas de préstamo; el detalle está en [fuentes.md](fuentes.md#noticias-de-fichajes).

Para agregar una fuente, súmala a `data/fuentes.csv` y corre `python src/noticias.py fuentes`. Una cuenta es `sí` en `comprobada` solo si la enlaza el sitio del club o la muestra una noticia que cita a esa persona, y `comprobada_en` lleva ese link. Un sitio se lee con el programa solo si su `robots.txt` y sus condiciones lo permiten; si no está claro, va `a mano`. Las redes sociales, siempre a mano.

### Antes de publicar un cambio

Si cambiaste un `<script>` de `web/index.html`, corre `python src/politica.py`: actualiza la política de seguridad (CSP) de la página. Sin eso el navegador no ejecuta el script. Si se te olvida, `tests/test_politica.py` falla y no se publica.

Las pruebas tienen que pasar en tu Mac **y en un clon limpio** (los dos comandos están en [Paso a paso](#paso-a-paso)). GitHub Actions corre sin `.env`, sin `data/liga.db` y sin PostgreSQL: una prueba que lee tu base pasa aquí y falla allá, y la página no se publica. Una prueba nueva importa `base_temporal` antes que nada de `src/` y usa equipos de ejemplo.

### Paso a paso

```bash
# Descargar datos
python src/historica.py importar      # 2017–2021, una sola vez por base
python src/primera_b.py importar      # opcional: Primera B y Copa Chile, solo para los experimentos
python src/copas.py importar          # opcional: rehace web/copas.js (copas 2026 y camino a Primera)
python src/fichajes.py validar        # revisa data/fichajes.csv, data/tecnicos.csv y data/descartados.csv, y abre sus links
python src/fichajes.py exportar       # genera web/fichajes.js
python src/rumores.py validar         # revisa los rumores y su historial, y abre sus links
python src/rumores.py exportar        # genera web/rumores.js
python src/noticias.py novedades      # propone fichajes y rumores para anotar; no cambia nada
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
python src/planteles.py revisar       # revisa data/planteles.csv, sin red ni base
python src/planteles.py exportar      # genera web/planteles.js, con los fichajes aplicados

# Revisar nombres de equipos unificados
python src/nombres.py

# Modelo
python src/modelo.py evaluar
python src/modelo.py predecir "coquimbo" "colo"
python src/comparar.py
python src/prueba.py                  # modelo contra base desde 2023; rehace data/prueba.json y docs/resultado.svg
python src/experimentos.py ascendidos  # efecto de la corrección de los ascendidos, solo 2023–2025
python src/experimentos.py validar   # alternativas probadas, solo 2023–2025
python src/experimentos.py historia  # con y sin 2017–2021, solo 2023–2025
python src/experimentos.py divisiones  # con y sin Primera B y Copa Chile, solo 2023–2025
python src/arranque.py validar       # fuerzas acercadas al empezar un torneo; también probar (2026) y salto
python src/revision.py medir         # revisión de diciembre de 2026 (docs/revision.md); también independiente, simular, fugas y sensibilidad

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

# Lo mismo en un clon limpio, como en GitHub Actions: sin .env ni base. Haz commit antes: el clon solo trae lo guardado.
# Queda en la carpeta temporal del sistema, que se limpia sola
carpeta=$(mktemp -d) && git clone -q . "$carpeta/liga" && (cd "$carpeta/liga" && env -u DATABASE_URL "$OLDPWD/venv/bin/python" -m unittest discover tests)

# Registro de predicciones
python src/predicciones.py registrar
python src/predicciones.py evaluar
python tests/test_predicciones.py    # pruebas con partidos ficticios, en una base temporal
python tests/test_historica.py       # prueba del importador de 2017–2021, sin red ni base
python tests/test_divisiones.py      # pruebas de Primera B y Copa Chile, en una base temporal
python tests/test_torneo.py          # paso de un torneo a otro, en una base temporal
python tests/test_correcciones.py    # fechas corregidas, en una base temporal
python tests/test_porcentajes.py     # los tres porcentajes de cada cruce suman 100, sin red ni base
python tests/test_calculos.py        # las cuentas de base, con partidos ficticios
python tests/test_pagina.py          # la página calcula lo mismo que Python, sin red ni base
python tests/test_documentos.py      # los enlaces entre el README y docs/
python tests/test_copas.py           # copas 2026 y camino a Primera, sin red ni base
python tests/test_fichajes.py        # fichajes e historial entre equipos, sin red ni base
python tests/test_webkit.py          # copiar el link de una ficha en WebKit; se salta sin Playwright (ver el archivo)
python tests/test_rumores.py         # niveles, historial de solo agregar y que los rumores no cambien nada más
python tests/test_noticias.py        # recolector de noticias, sin red ni base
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

# Página HTML (sin servidor). Safari muestra otras letras al abrir el archivo directo;
# para verla igual que publicada: python -m http.server -d web 8080 --bind 127.0.0.1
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

5. **Empieza los fichajes de cero.** En `data/fichajes.csv`, `data/tecnicos.csv` y `data/descartados.csv` deja solo la primera línea (los anteriores quedan en el historial de git) y anota los nuevos. Mientras estén vacíos, la página dice "Todavía no hay fichajes anotados". Los rumores no se borran: a los que sigan abiertos agrégales `Se cayó` en `data/rumores_historial.csv`. La página muestra solo los del mercado nuevo y la cuenta de cumplidos los usa todos.

   ```bash
   python src/fichajes.py validar
   ```

6. **Revisa los planteles.** Borra de `data/planteles.csv` los arreglos que ya no correspondan, entre ellos todos los `numero` y `camiseta` del torneo anterior, y mira si a algún equipo le faltan jugadores.

   ```bash
   python src/planteles.py descargar todo   # con "todo" también trae los números del torneo que terminó
   python src/planteles.py cobertura
   python src/planteles.py comparar
   ```

7. **Baja los partidos por jugador del torneo que terminó**, para "Comparar jugadores".

   ```bash
   python src/jugadores.py descargar 2027
   python src/jugadores.py fichas
   ```

8. **Rehaz la prueba hacia atrás**, que la página muestra hasta que haya partidos evaluados, y actualiza sus números en el README y en `docs/modelo.md`.

   ```bash
   python src/prueba.py
   ```

9. **Prueba sin publicar.** Al terminar, abre `web/index.html` y revisa los avisos (⚠️) de la salida.

   ```bash
   ./actualizar.sh
   ```

10. **Guarda los cambios hechos a mano y publica.** `--push` no hace commit de `src/` ni de `web/index.html`, pero sí sube los commits pendientes.

   ```bash
   git add src data web docs README.md && git commit -m "Pasa la página al torneo 2028"
   ./actualizar.sh --push
   ```

Desde ahí basta con `./actualizar.sh --push`. Córrelo antes de cada fecha: una predicción solo cuenta si se guardó antes del partido. Cuando ESPN publique el fixture, la página pasa sola de la proyección al torneo.

### El día del fixture y antes de cada fecha

**El día que salga el fixture:**

1. `./automatico.sh estado`: la última corrida tiene que ser buena y de ese día. Si no, `./actualizar.sh --push`.
2. Si avisa "equipos", el fixture no calza con `src/torneo.py`: corrige ahí quién sube o baja.
3. Mira en la página que Partidos traiga las primeras fechas, y compara algunas con las que publicó la ANFP. Si no avisó que faltan partidos, están los 240.
4. Comprueba que `data/predicciones.csv` haya cambiado en GitHub: es lo que prueba que se predijo antes.

**Antes de cada fecha:**

1. `./automatico.sh estado`, el mismo día y antes del primer partido. Con el Mac apagado no se guarda nada, y esa predicción se pierde.
2. Anota los fichajes oficiales, con su fecha: quien se va deja de aparecer en Quién marca desde ese día.

**Después de cada fecha,** si avisa "goles", el registro dice qué partido es:

- a ESPN le faltan goles: espera, los vuelve a pedir por 14 días;
- lo resolvió el Tribunal: agrégalo en `SECRETARIA` de `src/espn.py` (el número es el del partido en ESPN), haz commit y corre `./actualizar.sh --push`. Sigue en la tabla y deja de contar para el modelo;
- ESPN cambió un resultado que ya estaba: búscalo en otra fuente antes de creerle.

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

**Para pasar a 2028,** sigue «[Qué hacer en cada torneo nuevo](#qué-hacer-en-cada-torneo-nuevo)», más arriba. Un ascendido sin definir queda como "Ascendido 2".

`VALIDACION` y `PRUEBA` en `src/comparar.py` son de los experimentos y no se tocan.

#### Qué cambia al pasar de la proyección al torneo en curso

Las fuerzas, no: la proyección, la simulación y las predicciones de partidos usan las mismas, y el día que aparece el fixture campeón y descenso solo se mueven por el azar de las simulaciones. Desde ahí cada equipo se suelta con sus propios partidos: parte con sus fuerzas × 0.7 y llega a la suya completa en el partido 15. Un ascendido parte con el promedio de los 4 más débiles que siguen y pasa de a poco a la suya. El detalle está en [cómo funciona](modelo.md#cómo-funciona).
