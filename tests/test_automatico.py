"""La actualización automática se detiene cuando debe, no publica nada sin aprobar y deja todo como estaba.

Corre actualizar.sh y automatico.sh de verdad, en un clon temporal cuyo GitHub es otra carpeta. Docker, los avisos de macOS y los
programas de src/ son de mentira: no toca la base, la red, launchd ni este repositorio.

Uso:
    python tests/test_automatico.py
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
GENERADOS = {"web/datos.js": '{\n "generado": "2026-01-01",\n "datos": 1\n}\n', "web/estadisticas.js": '{\n "actualizado": "2026-01-01",\n "x": 1\n}\n',
             "web/planteles.js": '{\n "actualizado": "2026-01-01",\n "x": 1\n}\n', "web/jugadores.js": '{\n "actualizado": "2026-01-01",\n "x": 1\n}\n',
             "data/predicciones.csv": "id\n1\n", "data/predicciones_conteos.csv": "id\n1\n"}
A_MANO = ["data/fichajes.csv", "data/tecnicos.csv", "data/avisos.csv", "data/rumores.csv", "data/rumores_historial.csv", "data/planteles.csv",
          "data/correcciones.csv", "web/fichajes.js", "web/rumores.js"]

PYTHON = f"""#!/bin/bash
caso() {{ [ -e "$JUEGO/$1" ]; }}
case "$*" in
  *candado.py*) exec "{sys.executable}" "$@" ;;
  "src/espn.py torneos") echo 2026 ;;
  "src/espn.py descargar"*) if caso espn_vacio; then echo "ESPN trajo 0 partidos" >&2; exit 3; fi; if caso espn_error; then exit 1; fi ;;
  "src/estadisticas.py actualizar"*) if caso estadisticas_error; then exit 1; fi ;;
  "src/planteles.py descargar") if caso planteles_error; then exit 1; fi; if caso sin_wikipedia; then exit 4; fi ;;
  "src/predicciones.py registrar") if caso novedades; then echo 2 >> data/predicciones.csv; fi ;;
  "src/exportar.py") if caso novedades; then n=2; else n=1; fi
    printf '{{\\n "generado": "2026-02-02",\\n "datos": %s\\n}}\\n' $n > web/datos.js
    if caso edita_fichajes; then echo "Alguien,Defensa" >> data/fichajes.csv; fi
    if caso lento; then touch "$JUEGO/a_la_mitad"; for i in $(seq 100); do [ -e "$JUEGO/seguir" ] && break; sleep 0.1; done; fi ;;
  "src/planteles.py exportar") printf '{{\\n "actualizado": "2026-02-02",\\n "x": 1\\n}}\\n' > web/planteles.js ;;
  "src/fichajes.py exportar") echo tocado >> web/fichajes.js ;;
  "src/rumores.py exportar") echo tocado >> web/rumores.js ;;
  "-m unittest discover tests") touch "$JUEGO/corrio_pruebas"; if caso prueba_mala; then exit 1; fi ;;
  "- "*) cat > /dev/null; echo 5 ;;
esac
"""
DOCKER = """#!/bin/bash
case "$1 $2" in
  "info ") [ ! -e "$JUEGO/docker_cerrado" ] ;;
  "ps --format") echo liga-db; if [ -e "$JUEGO/otro_contenedor" ]; then echo otro-db; fi ;;
  "inspect -f") echo healthy ;;
  "desktop stop") touch "$JUEGO/docker_cerrado" "$JUEGO/cerro_docker" ;;
  "exec liga-db") if [ -e "$JUEGO/base_en_uso" ]; then echo 1; else echo 0; fi ;;
esac
"""
ABRIR = """#!/bin/bash
echo "$*" >> "$JUEGO/abrio"; rm -f "$JUEGO/docker_cerrado"
"""
AVISO = """#!/bin/bash
echo "${@: -1}" >> "$JUEGO/avisos"
"""


class Automatica(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix="liga-"))
        cls.addClassCleanup(shutil.rmtree, cls.base, ignore_errors=True)
        modelo = cls.base / "modelo"
        for nombre in ("actualizar.sh", "automatico.sh", "src/candado.py", ".gitignore"):
            (modelo / nombre).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(RAIZ / nombre, modelo / nombre)
        for nombre, texto in {**GENERADOS, **{a: "original\n" for a in A_MANO}, "docs.md": "hola\n"}.items():
            (modelo / nombre).parent.mkdir(exist_ok=True)
            (modelo / nombre).write_text(texto, encoding="utf-8")
        cls.programas = cls.base / "bin"   # una sola vez: macOS revisa cada programa nuevo la primera vez que corre
        cls.programas.mkdir()
        for nombre, texto in {"python": PYTHON, "docker": DOCKER, "open": ABRIR, "osascript": AVISO}.items():
            (cls.programas / nombre).write_text(texto, encoding="utf-8")
            (cls.programas / nombre).chmod(0o755)
        cls.env = {"HOME": str(cls.base), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "LIGA_PAUSA_RED": "0"}
        for orden in (["init", "-q", "-b", "main"], ["config", "user.name", "Prueba"], ["config", "user.email", "prueba@example.com"], ["add", "."],
                      ["commit", "-q", "-m", "inicio"]):
            subprocess.run(["git", *orden], cwd=modelo, env=cls.env, check=True)

    def setUp(self):
        self.caso_ = Path(tempfile.mkdtemp(dir=self.base))
        self.juego, self.liga, self.remoto = self.caso_ / "juego", self.caso_ / "liga", self.caso_ / "remoto.git"
        self.juego.mkdir()
        shutil.copytree(self.base / "modelo", self.liga)
        self.git("clone", "-q", "--bare", ".", str(self.remoto))
        self.git("remote", "add", "origin", str(self.remoto))
        self.git("fetch", "-q", "origin")
        self.git("branch", "-q", "-u", "origin/main")
        (self.liga / "venv/bin").mkdir(parents=True)
        (self.liga / "venv/bin/python").symlink_to(self.programas / "python")
        (self.liga / "venv/bin/activate").write_text(f'PATH="{self.liga}/venv/bin:$PATH"\n', encoding="utf-8")
        self.estado("x").parent.mkdir(parents=True)
        self.estado("instalado").write_text(str(int(time.time())), encoding="utf-8")
        ruta = f"{self.programas}:{os.environ['PATH']}"
        self.env = type(self).env | {"LIGA_PATH": ruta, "PATH": ruta, "JUEGO": str(self.juego)}
        self.inicio = self.git("rev-parse", "HEAD")

    # ---- ayudas
    def git(self, *orden, en=None):
        return subprocess.run(["git", *orden], cwd=en or self.liga, env=type(self).env, check=True, capture_output=True, text=True).stdout.strip()

    def con(self, *casos):
        for c in casos:
            (self.juego / c).touch()

    def lanzar(self, *orden, **env):
        return subprocess.Popen(["/bin/bash", *orden], cwd=self.liga, env=self.env | env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                start_new_session=True)

    def correr(self, *orden, **env):
        p = self.lanzar("automatico.sh", "correr", *orden, **env)
        p.communicate(timeout=60)
        return p.returncode

    def esperar(self, archivo):
        for _ in range(300):
            if (self.juego / archivo).exists():
                return
            time.sleep(0.05)
        self.fail(f"nunca llegó a {archivo}")

    def avisos(self):
        ruta = self.juego / "avisos"
        return ruta.read_text(encoding="utf-8").splitlines() if ruta.exists() else []

    def registro(self):
        return "".join(p.read_text(encoding="utf-8") for p in sorted((self.liga / "registros").glob("*.log")))

    def estado(self, nombre):
        return (self.liga / "registros" / "estado" / nombre)

    def publicado(self):
        return self.git("rev-parse", "main", en=self.remoto)

    def nada_cambio(self, limpio=True):
        """Ni GitHub, ni main, ni los archivos."""
        self.assertEqual((self.publicado(), self.git("rev-parse", "main")), (self.inicio, self.inicio))
        if limpio:
            self.assertEqual(self.git("status", "--porcelain"), "")

    def se_detiene(self, motivo, *orden, limpio=True, **env):
        self.assertNotEqual(self.correr(*orden, **env), 0)
        self.nada_cambio(limpio)
        self.assertEqual(len(self.avisos()), 1)
        self.assertIn(motivo, self.avisos()[0])
        self.assertFalse(self.estado("ultima_buena").exists())

    # ---- cuando todo está bien
    def test_publica_solo_lo_generado_y_no_avisa(self):
        self.con("novedades")
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertEqual(self.publicado(), self.git("rev-parse", "HEAD"))
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.inicio)
        self.assertEqual(self.git("show", "--name-only", "--format=%an|%s", "HEAD").split("\n")[0].split(" (")[0], "Prueba|Actualiza datos de la liga")
        self.assertEqual(self.git("diff", "--name-only", self.inicio, "HEAD").split(), ["data/predicciones.csv", "web/datos.js"])
        self.assertEqual((self.git("status", "--porcelain"), self.avisos()), ("", []))
        self.assertTrue(self.estado("ultima_buena").exists() and (self.juego / "corrio_pruebas").exists())
        self.assertFalse(self.estado("en_curso").exists())

    def test_sin_novedades_no_hay_commit_y_queda_limpio(self):
        self.assertEqual(self.correr(), 0, self.registro())
        self.nada_cambio()
        self.assertTrue(self.estado("ultima_buena").exists())

    def test_lo_preparado_con_git_add_no_se_publica(self):
        self.con("novedades")
        (self.liga / "docs.md").write_text("a medias\n", encoding="utf-8")
        self.git("add", "docs.md")
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertNotIn("docs.md", self.git("diff", "--name-only", self.inicio, "HEAD"))
        self.assertEqual(self.git("status", "--porcelain"), "M  docs.md")

    def test_probar_no_publica(self):
        self.con("novedades")
        self.assertEqual(self.correr("--probar"), 0, self.registro())
        self.nada_cambio()
        self.assertTrue((self.juego / "corrio_pruebas").exists())
        self.assertFalse(self.estado("ultima_buena").exists())

    # ---- punto 2: se detiene sin tocar nada
    def test_otra_rama(self):
        self.git("switch", "-q", "-c", "otra")
        self.se_detiene("no está en la rama main")

    def test_cambios_sin_guardar(self):
        for archivo in ("data/fichajes.csv", "data/predicciones.csv", "web/datos.js"):
            with self.subTest(archivo=archivo):
                (self.juego / "avisos").unlink(missing_ok=True)
                (self.liga / archivo).write_text("editado\n", encoding="utf-8")
                self.se_detiene(f"Hay cambios sin guardar: {archivo}", limpio=False)
                self.assertEqual((self.liga / archivo).read_text(encoding="utf-8"), "editado\n")
                self.git("checkout", "--", archivo)

    def test_si_solo_cambio_la_fecha_no_es_un_cambio(self):
        (self.liga / "web/datos.js").write_text(GENERADOS["web/datos.js"].replace("2026-01-01", "2026-01-05"), encoding="utf-8")
        self.assertEqual(self.correr(), 0, self.registro())

    def test_commits_sin_publicar(self):
        self.git("commit", "-q", "--allow-empty", "-m", "mío, sin aprobar")
        self.assertNotEqual(self.correr(), 0)
        self.assertEqual(self.publicado(), self.inicio)
        self.assertIn("main tiene 1 commit(s) sin publicar", self.avisos()[0])

    def test_main_atrasada(self):
        otro = self.caso_ / "otro"
        self.git("clone", "-q", str(self.remoto), str(otro))
        self.git("-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-q", "--allow-empty", "-m", "nuevo", en=otro)
        self.git("push", "-q", en=otro)
        self.assertNotEqual(self.correr(), 0)
        self.assertEqual(self.git("rev-parse", "main"), self.inicio)
        self.assertIn("main está atrasada en 1 commit(s)", self.avisos()[0])

    # ---- candado
    def test_dos_automaticas_a_la_vez(self):
        self.con("novedades", "lento")
        una = self.lanzar("automatico.sh", "correr")
        self.esperar("a_la_mitad")
        self.assertEqual(self.correr(), 0)
        self.assertIn("Ya hay otra actualización corriendo", self.registro())
        self.con("seguir")
        una.communicate(timeout=60)
        self.assertEqual((una.returncode, self.avisos()), (0, []), self.registro())
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.inicio)   # un solo commit

    def test_la_automatica_respeta_a_la_manual(self):
        self.con("lento")
        manual = self.lanzar("actualizar.sh")
        self.esperar("a_la_mitad")
        self.assertEqual(self.correr(), 0)
        self.assertIn("Ya hay otra actualización corriendo", self.registro())
        self.con("seguir")
        self.assertIn("Resumen", manual.communicate(timeout=60)[0])

    def test_la_manual_espera_a_la_automatica(self):
        self.con("lento")
        automatica = self.lanzar("automatico.sh", "correr")
        self.esperar("a_la_mitad")
        manual = self.lanzar("actualizar.sh")
        time.sleep(1)
        self.assertIsNone(manual.poll())
        self.con("seguir")
        automatica.communicate(timeout=60)
        salida = manual.communicate(timeout=60)[0]
        self.assertEqual((automatica.returncode, manual.returncode), (0, 0), salida)
        self.assertIn("espero a que termine", salida)

    # ---- cortes
    def test_un_corte_a_la_mitad_se_ordena_en_la_siguiente(self):
        self.con("novedades", "lento")
        p = self.lanzar("automatico.sh", "correr")
        self.esperar("a_la_mitad")
        os.killpg(p.pid, signal.SIGKILL)   # como un corte de luz: nadie alcanza a ordenar nada
        p.communicate(timeout=60)
        self.assertNotEqual(self.git("status", "--porcelain"), "")
        (self.juego / "lento").unlink()
        self.assertEqual(self.correr(), 0, self.registro())   # el candado no quedó pegado
        self.assertIn("La corrida anterior se cortó", self.registro())
        self.assertEqual((self.publicado(), self.git("status", "--porcelain")), (self.git("rev-parse", "HEAD"), ""))

    def test_al_cerrar_la_sesion_deja_todo_como_estaba(self):
        self.con("novedades", "lento", "docker_cerrado")
        p = self.lanzar("automatico.sh", "correr")
        self.esperar("a_la_mitad")
        p.terminate()
        p.communicate(timeout=60)
        self.nada_cambio()
        self.assertTrue((self.juego / "cerro_docker").exists())
        self.assertEqual(self.avisos(), ["Se cortó antes de terminar."])

    def test_si_demora_demasiado_la_corta(self):
        self.con("novedades", "lento")
        self.se_detiene("la corté", LIGA_LIMITE="2")

    def test_un_corte_justo_despues_de_publicar(self):
        """GitHub ya tiene el commit, pero este Mac no alcanzó a anotarlo."""
        self.con("novedades")
        self.assertEqual(self.correr(), 0, self.registro())
        nuevo = self.git("rev-parse", "HEAD")
        self.git("reset", "-q", "--hard", self.inicio)
        self.estado("publicando").write_text(nuevo + "\n", encoding="utf-8")
        self.estado("en_curso").touch()
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertEqual((self.git("merge-base", "HEAD", nuevo), self.git("status", "--porcelain"), self.avisos()), (nuevo, "", []))

    # ---- red, ESPN, pruebas y publicación
    def test_sin_internet(self):
        shutil.move(self.remoto, self.caso_ / "lejos")
        self.assertNotEqual(self.correr(), 0)
        shutil.move(self.caso_ / "lejos", self.remoto)
        self.nada_cambio()
        self.assertEqual(self.avisos(), ["No pude conectarme a GitHub. ¿Hay internet?"])

    def test_espn(self):
        for caso, motivo in (("espn_vacio", "vacío o con muchos menos partidos"), ("espn_error", "partidos desde ESPN"),
                             ("estadisticas_error", "estadísticas desde ESPN"), ("planteles_error", "planteles desde ESPN")):
            with self.subTest(caso=caso):
                (self.juego / "avisos").unlink(missing_ok=True)
                self.con("novedades", caso)
                self.se_detiene(motivo)
                (self.juego / caso).unlink()

    def test_sin_wikipedia_publica_igual(self):
        self.con("novedades", "sin_wikipedia")
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertNotEqual(self.publicado(), self.inicio)

    def test_si_una_prueba_falla_no_publica(self):
        self.con("novedades", "prueba_mala")
        self.se_detiene("Una prueba falló")

    def test_si_editas_fichajes_mientras_corre_no_publica(self):
        self.con("novedades", "edita_fichajes")
        self.se_detiene("archivos que revisas a mano", limpio=False)
        self.assertEqual(self.git("status", "--porcelain"), "M data/fichajes.csv")   # tu edición sigue ahí; lo generado, como estaba

    def test_si_github_rechaza_el_push_no_queda_un_commit_sin_publicar(self):
        self.con("novedades")
        rechazo = self.remoto / "hooks" / "pre-receive"
        rechazo.parent.mkdir(exist_ok=True)
        rechazo.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        rechazo.chmod(0o755)
        self.se_detiene("No pude subir los datos")

    # ---- Docker
    def test_abre_docker_sin_ventanas_y_lo_cierra(self):
        for casos, codigo in (((), 0), (("espn_error",), 1)):   # también si algo falla
            with self.subTest(casos=casos):
                self.con("docker_cerrado", *casos)
                self.assertEqual(self.correr(), codigo, self.registro())
                self.assertEqual((self.juego / "abrio").read_text(encoding="utf-8"), "-g -j -a Docker\n")
                self.assertTrue((self.juego / "cerro_docker").exists())
                for f in ("abrio", "cerro_docker"):
                    (self.juego / f).unlink()

    def test_no_cierra_docker_si_ya_estaba_abierto_o_alguien_lo_usa(self):
        for casos in ((), ("docker_cerrado", "otro_contenedor"), ("docker_cerrado", "base_en_uso")):
            with self.subTest(casos=casos):
                self.con(*casos)
                self.assertEqual(self.correr(), 0, self.registro())
                self.assertFalse((self.juego / "cerro_docker").exists())
                (self.juego / "otro_contenedor").unlink(missing_ok=True)

    # ---- cuándo corre y cuándo avisa
    def test_al_iniciar_sesion_solo_si_pasaron_12_horas(self):
        self.estado("instalado").unlink()
        for horas, corre in ((11, False), (13, True)):
            self.estado("ultima_buena").write_text(str(int(time.time()) - horas * 3600), encoding="utf-8")
            self.assertEqual(self.correr("--inicio"), 0)
            self.assertEqual(bool(self.registro()), corre)

    def test_avisa_una_vez_al_dia_si_lleva_48_horas(self):
        self.con("espn_error")
        self.estado("instalado").unlink()
        self.estado("ultima_buena").write_text(str(int(time.time()) - 49 * 3600), encoding="utf-8")
        self.correr()
        self.correr()
        self.assertEqual([a.startswith("Más de 48 horas sin datos nuevos.") for a in self.avisos()], [True, False])

    def test_borra_los_registros_de_mas_de_30_dias(self):
        carpeta = self.liga / "registros"
        for dias in (29, 32):
            (carpeta / f"{dias}.log").touch()
            os.utime(carpeta / f"{dias}.log", (time.time() - dias * 86400,) * 2)
        self.correr()
        self.assertEqual([(carpeta / f"{d}.log").exists() for d in (29, 32)], [True, False])

    # ---- a mano sigue igual que antes
    def test_a_mano_publica_tambien_los_fichajes(self):
        self.con("novedades")
        shutil.rmtree(self.liga / "registros")   # sin instalar la automática
        (self.liga / "data/fichajes.csv").write_text("revisado a mano\n", encoding="utf-8")
        p = self.lanzar("actualizar.sh", "--push")
        salida = p.communicate(timeout=60)[0]
        self.assertEqual(p.returncode, 0, salida)
        self.assertEqual(self.publicado(), self.git("rev-parse", "HEAD"))
        self.assertIn("data/fichajes.csv", self.git("diff", "--name-only", self.inicio, "HEAD").split())
        self.assertFalse((self.liga / "registros").exists())


if __name__ == "__main__":
    unittest.main()
