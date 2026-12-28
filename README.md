# LA CABAPIO

**El fútbol chileno, partido a partido y con datos.** Página: https://trizkix10.github.io/liga-chilena/

**El problema.** ¿Qué tan probable es cada resultado de la Primera División de Chile, y quién puede salir campeón o bajar? Hay pocos partidos por equipo, los planteles cambian cada año y los que suben casi no tienen historia.

**La solución.** Un modelo de goles Dixon-Coles con regularización ridge, entrenado con los partidos desde 2017 y con más peso a los recientes. De ahí salen las probabilidades de cada cruce, 10.000 torneos simulados, quién puede marcar y los córners. Cada predicción se guarda antes del partido, para medirla después.

## Resultado

En cuatro torneos probados hacia atrás, entrenando solo con lo anterior a cada fecha, el modelo tuvo menos error que usar siempre las frecuencias históricas. La ventaja es chica y solo en 2024 y 2025 es clara: **en 2026, una prueba ya mirada, no es concluyente** (log loss 1,023 contra 1,052, pero acertó 46,6 % contra 47,9 %). La forma de empezar cada torneo se decidió [por coherencia, después de ver estos resultados](docs/modelo.md#decisión-las-mismas-fuerzas-en-todas-partes-diciembre-de-2026).

![Diferencia de log loss entre el modelo y la base en 2023, 2024, 2025 y 2026, con su intervalo del 95 %](docs/resultado.svg)

## Cómo correrlo

Con Python 3.15.2. La página se abre sin instalar nada: `web/index.html`.

```bash
git clone https://github.com/trizkix10/liga-chilena.git && cd liga-chilena
python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt
python -m unittest discover tests                                         # pruebas, sin base ni red
python src/historica.py importar && python src/espn.py descargar 2025 2026  # datos
python src/modelo.py predecir "coquimbo" "colo"
```

Faltan 2022–2024, que piden una clave gratis de API-Football: [cómo descargar todo](docs/uso.md#paso-a-paso).

## Aprendizajes

- **Fijar la regla antes de medir** evitó adoptar mejoras falsas: un candidato que ganaba en 2023–2025 empeoró en 2026.
- **Más datos no siempre ayudan:** sumar la Primera B y la Copa Chile no mejoró los partidos de los ascendidos.
- **El rango de un nivel no es el de un año:** confundirlos marcaba como raros a 135 de 216 jugadores; bien calculado, son 10.
- **Un dato que falta no es un cero**, y un mismo número de ESPN puede juntar a dos personas.

## Más

[Modelo y pruebas](docs/modelo.md) · [Revisión de diciembre de 2026](docs/revision.md) ([plan](docs/plan-revision-modelo.md)) · [Jugadores](docs/jugadores.md) · [Córners y registro](docs/registro.md) · [Instalación y uso](docs/uso.md) · [Estructura](docs/estructura.md) · [Fuentes, licencias y limitaciones](docs/fuentes.md)

Datos de ESPN, API-Football y Wikipedia ([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es)). Código con licencia [MIT](LICENSE); los datos, [según su origen](LICENCIA-DATOS.md). Proyecto de Diego Malebran — Ingeniería Civil en Computación e Informática, UCN Coquimbo.
