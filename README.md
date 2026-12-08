# ⚽ Predictor Liga Chilena

Predice partidos de la Primera División de Chile, simula el campeonato en curso y proyecta el torneo siguiente.

- **Partidos:** probabilidad de victoria local / empate / visita, goles esperados y probabilidad de cada marcador.
- **Campeonato:** probabilidad de salir campeón, terminar top 3 o descender (Monte Carlo, 10.000 simulaciones).
- **Próximo torneo:** proyección completa del torneo 2027.

## Cómo funciona

1. **Datos:** resultados 2022–2024 desde [API-Football](https://www.api-football.com/) y 2025–2026 desde la API pública de ESPN. Se guardan en PostgreSQL (Docker) o, si no configuras `DATABASE_URL`, en SQLite (`data/liga.db`).
2. **Unificación de nombres:** cada fuente escribe distinto a los equipos (`Colo Colo` / `Colo-Colo`); `src/nombres.py` los normaliza y avisa cuando aparece un nombre que no conoce.
3. **Modelo Dixon-Coles con ridge** (`src/modelo.py`):
   - Goles esperados: `λ_local = exp(base + localía + ataque_local + defensa_visita)` y `λ_visita = exp(base + ataque_visita + defensa_local)`.
   - Los partidos recientes pesan más: peso `0.5^(días / 365)` (vida media de 1 año).
   - **Ridge:** se resta `3 · Σ(ataque² + defensa²)` a la verosimilitud. Así un equipo con pocos partidos no queda con una fuerza infinita (el modelo anterior llegó a dar 0 % de probabilidad a un resultado que ocurrió).
   - **Corrección de Dixon-Coles:** `P(x, y) = τ(x, y) · Poisson(x; λ_local) · Poisson(y; λ_visita)`, con `τ(0,0) = 1 − λ_local·λ_visita·ρ`, `τ(0,1) = 1 + λ_local·ρ`, `τ(1,0) = 1 + λ_visita·ρ`, `τ(1,1) = 1 − ρ` y `τ = 1` en el resto. En la liga chilena ρ ≈ +0.16: hay menos 0-0 y 1-1, y más 1-0 y 0-1, de lo que da un Poisson simple.
   - Un equipo sin historia (recién ascendido) recibe la fuerza promedio de los 4 equipos más débiles.
4. **Simulación:** se sortea el marcador de cada partido pendiente desde la matriz de Dixon-Coles, miles de veces, y se cuentan las posiciones finales. Los partidos postergados (PST) o sin fecha (TBD) cuentan como pendientes; los ganados por secretaría (AWD, WO) cuentan en la tabla pero no entrenan el modelo.
5. **Página sin servidor** (`web/index.html`): repite el cálculo del modelo en JavaScript para que el Predictor funcione con cualquier par de equipos. `src/exportar.py` guarda en `web/datos.js` las probabilidades que calcula Python para los partidos pendientes; al cargar, la página compara las suyas y avisa en la consola si no coinciden. La página también marca lo que ya está decidido por puntos (por ejemplo, un campeón matemático) y avisa si hay partidos con fecha pasada sin resultado.

### Evaluación (entrenado 2022–2025, probado en los 216 partidos de 2026)

**Estática** (entrena una vez y predice toda la temporada):

| Modelo | Log loss | Brier | RPS | Acierto | ECE |
|---|---|---|---|---|---|
| **Dixon-Coles + ridge** | **1.024** | **0.616** | **0.222** | **50.0%** | 0.033 |
| Poisson anterior (GLM) | 1.030 | 0.620 | 0.223 | 48.6% | 0.041 |
| Base (frecuencias históricas) | 1.047 | 0.631 | 0.230 | 48.1% | 0.015 |

**Móvil** (antes de cada día de partidos reentrena con todo lo jugado hasta ese día, como la página):

| Modelo | Log loss | Brier | RPS | Acierto | ECE |
|---|---|---|---|---|---|
| **Dixon-Coles + ridge** | **1.021** | **0.613** | **0.220** | 47.7% | 0.040 |
| Poisson anterior (GLM) | 1.124 | 0.623 | 0.224 | 49.1% | 0.061 |
| Base (frecuencias históricas) | 1.047 | 0.632 | 0.230 | 48.1% | 0.013 |

Más bajo es mejor, salvo en el acierto. El ridge (3) se eligió con las temporadas 2023–2025, sin mirar 2026. Ejecuta `python src/modelo.py evaluar` para reproducir las tablas, o `python src/comparar.py` para la comparación completa (también Elo y combinaciones).

> **Nota sobre la vida media:** la vida media de 365 días no se eligió a ciegas respecto de 2026. Con 2023–2025 la mejor era 120 días, pero en 2026 rindió peor, y se mantuvo el valor que ya tenía el proyecto. Por eso las cifras de 2026 del modelo elegido pueden ser algo optimistas. Las mejoras sobre el modelo anterior son pequeñas en la evaluación estática; la ganancia clara es que el modelo ya no da probabilidades extremas a los equipos con pocos partidos.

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

```bash
# Descargar datos
python src/datos.py descargar 265 2022 2023 2024
python src/espn.py descargar 2025 2026
python src/datos.py resumen

# Revisar nombres de equipos unificados
python src/nombres.py

# Modelo
python src/modelo.py evaluar
python src/modelo.py predecir "coquimbo" "colo"
python src/comparar.py

# Simulaciones
python src/simulacion.py 2026
python src/prediccion_2027.py --ascienden "Equipo 1" "Equipo 2"

# Página HTML (sin servidor)
python src/exportar.py
open web/index.html

# Página con Streamlit
streamlit run src/app.py
```

## Estructura

```
liga-chilena/
├── data/
│   ├── liga.db               # base SQLite (no se sube a git)
│   └── partidos.csv          # datos de ejemplo (solo lo usa tabla.py)
├── src/
│   ├── db.py                 # conexión a PostgreSQL o SQLite
│   ├── datos.py              # descarga desde API-Football
│   ├── espn.py               # descarga desde ESPN
│   ├── migrar.py             # copia SQLite → PostgreSQL
│   ├── nombres.py            # unificación de nombres de equipos
│   ├── modelo.py             # modelo Dixon-Coles + ridge y evaluación
│   ├── comparar.py           # comparación de modelos (estática y móvil)
│   ├── modelos_nuevos.py     # modelo Elo (candidato comparado)
│   ├── simulacion.py         # Monte Carlo del torneo en curso
│   ├── prediccion_2027.py    # proyección del torneo siguiente
│   ├── exportar.py           # genera web/datos.js
│   ├── app.py                # página con Streamlit
│   └── tabla.py              # tabla de posiciones (ejercicio inicial)
├── web/
│   ├── index.html            # página sin servidor
│   └── datos.js              # generado por src/exportar.py (no editar a mano)
├── docker-compose.yml        # PostgreSQL en 127.0.0.1:5433
├── .env.example              # plantilla de .env (sin valores reales)
└── requirements.txt
```

## Limitaciones

- El plan gratis de API-Football solo da acceso a 2022–2024.
- La API de ESPN no es oficial y puede cambiar sin aviso.
- `src/espn.py` asigna la temporada según el año en que se juega el partido: un partido postergado que se juegue en enero del año siguiente quedaría en la temporada equivocada.
- Si descargas la misma temporada desde API-Football y desde ESPN, los partidos quedan duplicados (cada fuente usa ids distintos). Descarga cada temporada desde una sola fuente.
- El modelo no considera lesiones, fichajes ni cambios de DT.
- Los equipos recién ascendidos tienen pocos datos, así que sus predicciones son menos precisas.

## Próximos pasos

- [ ] API con FastAPI
- [x] Página web (HTML en `web/` y Streamlit en `src/app.py`)
- [ ] Datos de Primera B
- [ ] Copa Chile y Copa de la Liga

---
Proyecto de Diego Malebran — Ingeniería Civil en Computación e Informática, UCN Coquimbo.
