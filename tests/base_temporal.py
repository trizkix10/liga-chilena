"""Una base temporal nueva para cada clase de pruebas, aunque corran todas en el mismo proceso.

Importar este módulo ya apunta DATABASE_URL a una carpeta temporal: ninguna prueba puede llegar a la base de .env.
"""
import atexit
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ / "src") not in sys.path:
    sys.path.insert(0, str(RAIZ / "src"))
_SIN_USAR = tempfile.mkdtemp(prefix="liga-")
atexit.register(shutil.rmtree, _SIN_USAR, ignore_errors=True)
os.environ["DATABASE_URL"] = f"sqlite:///{_SIN_USAR}/sin_usar.db"   # gana sobre .env

import db


def _cambiar(url: str) -> None:
    """Cierra la conexión actual y olvida la base, para que db abra `url` la próxima vez."""
    if db.motor.cache_info().currsize:
        db.motor().dispose()
    os.environ["DATABASE_URL"] = url
    db.motor.cache_clear()
    db.asegurar_tabla.cache_clear()


class BaseTemporal(unittest.TestCase):
    """Cada clase que hereda de esta empieza con una base vacía en `cls.carpeta` y la borra al terminar.
    `url`: otra base en vez de SQLite; tiene que estar vacía."""
    url: str | None = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.carpeta = Path(tempfile.mkdtemp(prefix="liga-"))
        cls.addClassCleanup(shutil.rmtree, cls.carpeta, ignore_errors=True)
        cls.addClassCleanup(_cambiar, os.environ["DATABASE_URL"])
        _cambiar(cls.url or f"sqlite:///{cls.carpeta / 'prueba.db'}")
        if len(db.leer("SELECT id FROM partidos")):
            raise RuntimeError("La base de prueba no está vacía: no la toco.")
