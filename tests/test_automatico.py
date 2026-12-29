"""La actualización automática se detiene cuando debe, no publica nada sin aprobar y deja todo como estaba.

Corre actualizar.sh y automatico.sh de verdad, en un clon temporal cuyo GitHub es otra carpeta. Docker, los avisos de macOS y los
programas de src/ son de mentira: no toca la base, la red, launchd ni este repositorio.

Uso:
    python tests/test_automatico.py
"""
import os
import re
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
  "src/espn.py goles"*) if caso goles_a_medias; then exit 5; fi; if caso goles_error; then exit 1; fi ;;
  "src/exportar.py avisos") if caso equipos_distintos; then exit 1; fi ;;
  "src/estadisticas.py actualizar"*) if caso estadisticas_error; then exit 1; fi ;;
  "src/registro_conteos.py registrar") if caso corners_error; then echo roto >> data/predicciones_conteos.csv; exit 1; fi ;;
  "src/proyeccion.py exportar") if caso jugadores_error; then echo roto > web/jugadores.js; exit 1; fi
    printf '{{\\n "actualizado": "2026-02-02",\\n "x": 1\\n}}\\n' > web/jugadores.js ;;
  "src/estadisticas.py exportar") if caso estadisticas_nuevas; then n=2; else n=1; fi
    printf '{{\\n "actualizado": "2026-02-02",\\n "x": %s\\n}}\\n' $n > web/estadisticas.js ;;
  "src/planteles.py descargar") if caso planteles_error; then exit 1; fi ;;
  "src/predicciones.py registrar") if caso predicciones_error; then exit 1; fi; if caso novedades; then echo 2 >> data/predicciones.csv; fi ;;
  "src/exportar.py") if caso datos_error; then echo roto > web/datos.js; exit 1; fi; if caso novedades; then n=2; else n=1; fi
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
  "ps "*) if [ -e "$JUEGO/ps_error" ] && [ "$2" = --no-trunc ]; then exit 1; fi   # falla solo al terminar
    for c in liga-db propio $(cat "$JUEGO/contenedores" 2>/dev/null); do if [ "$2" = --quiet ]; then echo "id-$c"; else echo "id-$c $c"; fi; done ;;
  "inspect -f") case "$3" in
      *Health*) echo healthy ;;
      *RestartPolicy*) for c in "${@:4}"; do case $c in *manual) echo "$c no" ;; *) echo "$c unless-stopped" ;; esac; done ;;
      *Ports*) echo "5433/5432/tcp 8025/8025/tcp "; if [ -e "$JUEGO/udp" ]; then echo "53/53/udp "; fi ;;
    esac ;;
  "desktop stop") touch "$JUEGO/docker_cerrado" "$JUEGO/cerro_docker" ;;
esac
"""
ABRIR = """#!/bin/bash
echo "$*" >> "$JUEGO/abrio"; rm -f "$JUEGO/docker_cerrado"
"""
PROCESOS = f"""#!/bin/bash
case "$*" in
  *"Docker Desktop"*) if [ -e "$JUEGO/pgrep_error" ]; then exit 3; fi; [ -e "$JUEGO/ventana" ] ;;
  *docker*) cat "$JUEGO/pid_docker" 2>/dev/null || echo 4321 ;;
  *) exec "{shutil.which('pgrep')}" "$@" ;;
esac
"""
CONEXIONES = """#!/bin/bash
if [ -e "$JUEGO/netstat_error" ]; then exit 1; fi
echo "Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)"
echo "tcp4       0      0  127.0.0.1.8025         *.*                    LISTEN"
echo "tcp4       0      0  192.168.1.5.50123      1.2.3.4.8025           ESTABLISHED"
if [ -e "$JUEGO/conectado" ]; then echo "tcp4       0      0  127.0.0.1.8025         127.0.0.1.50200        ESTABLISHED"; fi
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
        for nombre, texto in {"python": PYTHON, "docker": DOCKER, "open": ABRIR, "osascript": AVISO, "pgrep": PROCESOS, "netstat": CONEXIONES}.items():
            (cls.programas / nombre).write_text(texto, encoding="utf-8")
            (cls.programas / nombre).chmod(0o755)
        cls.env = {"HOME": str(cls.base), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "LIGA_PAUSA_RED": "0", "LIGA_PAUSA_DOCKER": "0"}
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

    def test_ningun_archivo_que_solo_cambio_de_fecha_detiene_la_automatica(self):
        for archivo in ("web/datos.js", "web/estadisticas.js", "web/planteles.js", "web/jugadores.js"):
            (self.liga / archivo).write_text(GENERADOS[archivo].replace("2026-01-01", "2026-01-05"), encoding="utf-8")
        self.con("novedades")
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertEqual((self.publicado(), self.git("status", "--porcelain"), self.avisos()), (self.git("rev-parse", "HEAD"), "", []))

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

    def test_lo_importante_frena_todo(self):
        for caso, motivo in (("espn_vacio", "vacío o con muchos menos partidos"), ("espn_error", "partidos desde ESPN"),
                             ("predicciones_error", "predicciones.py falló"), ("datos_error", "exportar.py falló")):
            with self.subTest(caso=caso):
                (self.juego / "avisos").unlink(missing_ok=True)
                self.con("novedades", caso)
                self.se_detiene(motivo)
                (self.juego / caso).unlink()

    def test_una_falla_menor_no_frena_lo_importante(self):
        self.con("novedades", "estadisticas_error", "corners_error", "planteles_error", "jugadores_error")
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertEqual(self.git("diff", "--name-only", self.inicio, "main", en=self.remoto).split(), ["data/predicciones.csv", "web/datos.js"])
        self.assertEqual((self.git("status", "--porcelain"), self.avisos()),
                         ("", ["Resultados y predicciones al día, pero falló: estadísticas, córners, planteles, jugadores."]))
        self.assertTrue(self.estado("ultima_buena").exists())

    def test_avisa_lo_que_publica_a_medias(self):
        """Goles que no suman el marcador, o un fixture con otros equipos: la página sale igual, pero hay que mirarlo."""
        self.con("novedades", "goles_error")
        self.se_detiene("goles desde ESPN")
        (self.juego / "goles_error").unlink()
        self.con("goles_a_medias", "equipos_distintos")
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertEqual(self.avisos()[1:], ["Resultados y predicciones al día, pero falló: goles, equipos."])

    def test_dice_cuando_una_parte_falla_tres_corridas_seguidas(self):
        aviso = "Resultados y predicciones al día, pero falló: planteles"
        self.con("planteles_error")
        self.correr()
        self.correr()
        self.assertNotIn("seguidas", self.lanzar("automatico.sh", "estado").communicate(timeout=60)[0])
        self.con("espn_error")   # se detiene antes de llegar a los planteles: no suma ni reinicia la cuenta
        self.correr()
        (self.juego / "espn_error").unlink()
        self.correr()
        self.assertEqual([self.avisos()[i] for i in (0, 1, 3)], [f"{aviso}.", f"{aviso}.", f"{aviso} (3 corridas seguidas)."])
        self.assertIn("planteles falla hace 3 corridas seguidas", self.lanzar("automatico.sh", "estado").communicate(timeout=60)[0])
        (self.juego / "planteles_error").unlink()
        self.correr()
        self.assertEqual(len(self.avisos()), 4)
        self.assertNotIn("planteles", self.lanzar("automatico.sh", "estado").communicate(timeout=60)[0])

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
                self.assertEqual((self.juego / "abrio").read_text(encoding="utf-8"), "-g -j -a Docker --args --with-frontend=false\n")
                self.assertTrue((self.juego / "cerro_docker").exists())
                for f in ("abrio", "cerro_docker"):
                    (self.juego / f).unlink()

    def test_no_cierra_docker_si_ya_estaba_abierto(self):
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertFalse((self.juego / "cerro_docker").exists() or (self.juego / "abrio").exists())

    def test_cierra_docker_aunque_otros_hayan_partido_solos(self):
        self.con("docker_cerrado")
        (self.juego / "contenedores").write_text("otro-db otra-cola", encoding="utf-8")
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertIn("Contenedores que partieron solos: 4.", self.registro())
        self.assertTrue((self.juego / "cerro_docker").exists())

    def test_no_cierra_docker_si_alguien_lo_usa_o_no_puede_comprobarlo(self):
        for caso, motivo in (("conectado", "conectado al puerto 8025"), ("ventana", "ventana de Docker Desktop está abierta"),
                             ("udp", "puerto UDP"), ("netstat_error", "no pude revisar las conexiones"), ("pgrep_error", "no pude revisar si su ventana"),
                             ("ps_error", "no sé qué contenedores hay")):
            with self.subTest(caso=caso):
                self.con("docker_cerrado", caso)
                self.assertEqual(self.correr(), 0, self.registro())
                self.assertFalse((self.juego / "cerro_docker").exists())
                self.assertIn(motivo, self.registro())
                self.assertIn("docker-desktop://dashboard/open", (self.juego / "abrio").read_text(encoding="utf-8"))   # y queda con su interfaz
                (self.juego / caso).unlink()

    def test_despues_de_un_corte_cierra_solo_el_docker_que_abrio(self):
        for pid, cierra in (("4321", True), ("999", False)):   # 999: después del corte alguien lo cerró y abrió otro
            with self.subTest(pid=pid):
                (self.juego / "cerro_docker").unlink(missing_ok=True)
                (self.juego / "pid_docker").write_text(pid, encoding="utf-8")
                self.estado("docker_abierto").write_text("4321\n", encoding="utf-8")
                self.estado("docker_solos").write_text("id-propio\n", encoding="utf-8")
                self.assertEqual(self.correr(), 0, self.registro())
                self.assertEqual((self.juego / "cerro_docker").exists(), cierra)
                (self.juego / "docker_cerrado").unlink(missing_ok=True)

    def test_reconoce_el_proceso_de_docker(self):
        patron = re.search(r"pid_docker\(\) \{ pgrep -f '([^']+)'", (RAIZ / "automatico.sh").read_text(encoding="utf-8"))[1]
        programa = "/Applications/Docker.app/Contents/MacOS/com.docker.backend"
        self.assertEqual([bool(re.search(patron, programa + resto)) for resto in ("", " --with-frontend=false", " services", " services --with-frontend=false", " fork")],
                         [True, True, False, False, False])

    def test_no_cierra_docker_si_hay_un_contenedor_nuevo(self):
        self.con("docker_cerrado")   # uno que no parte solo ya estaba al anotar: lo abrió alguien
        (self.juego / "contenedores").write_text("web-manual", encoding="utf-8")
        self.assertEqual(self.correr(), 0, self.registro())
        self.assertIn("hay contenedores nuevos: web-manual.", self.registro())
        self.con("docker_cerrado", "lento")   # y uno que apareció mientras corría
        (self.juego / "contenedores").unlink()
        (self.juego / "a_la_mitad").unlink(missing_ok=True)
        p = self.lanzar("automatico.sh", "correr")
        self.esperar("a_la_mitad")
        (self.juego / "contenedores").write_text("recien-llegado", encoding="utf-8")
        self.con("seguir")
        p.communicate(timeout=60)
        self.assertIn("hay contenedores nuevos: recien-llegado.", self.registro())
        self.assertFalse((self.juego / "cerro_docker").exists())

    # ---- cuándo corre y cuándo avisa
    def test_al_iniciar_sesion_solo_si_pasaron_8_horas(self):
        self.estado("instalado").unlink()
        for horas, corre in ((7, False), (9, True)):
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
        self.assertEqual(self.git("status", "--porcelain"), "")   # lo que solo cambió de fecha no queda dando vueltas

    def a_mano(self):
        p = self.lanzar("actualizar.sh", "--push")
        salida = p.communicate(timeout=60)[0]
        self.assertEqual(p.returncode, 0, salida)

    def test_a_mano_restaura_lo_que_solo_cambio_de_fecha(self):
        publicados = lambda: self.git("show", "--name-only", "--format=", "main", en=self.remoto).split()
        self.a_mano()   # la página se generó entera de nuevo y, salvo los fichajes y rumores de mentira, solo cambiaron las fechas
        self.assertEqual((publicados(), self.git("status", "--porcelain")), (["web/fichajes.js", "web/rumores.js"], ""))
        self.con("estadisticas_nuevas")   # una cambió de verdad: se publica, y las otras tres vuelven a como estaban
        self.a_mano()
        self.assertEqual((publicados(), self.git("status", "--porcelain")), (["web/estadisticas.js", "web/fichajes.js", "web/rumores.js"], ""))

    def test_a_mano_nunca_restaura_un_archivo_con_otros_cambios(self):
        self.con("jugadores_error")   # queda fuera del commit, pero no es solo la fecha
        (self.liga / "web/planteles.js").write_text(GENERADOS["web/planteles.js"].replace('"x": 1', '"x": 9'), encoding="utf-8")
        self.git("add", "web/planteles.js")   # tiene algo preparado con git add, aunque el archivo se genere de nuevo encima
        self.a_mano()
        self.assertEqual((self.liga / "web/jugadores.js").read_text(encoding="utf-8"), "roto\n")
        self.assertIn('"x": 9', self.git("show", ":web/planteles.js"))
        self.assertEqual(self.git("status", "--porcelain").split("\n"), ["M web/jugadores.js", "MM web/planteles.js"])

    def test_una_linea_con_la_fecha_y_algo_mas_no_es_solo_la_fecha(self):
        for nombre in ("actualizar.sh", "automatico.sh"):
            fecha = re.search(r"^FECHA_SOLA='(.+)'", (self.liga / nombre).read_text(encoding="utf-8"), re.M)[1]
            for linea, sola in ((' "actualizado": "2026-12-29",', True), ('  "generado": "2026-12-29"', True),
                                (' "actualizado": "2026-12-29", "goles": 3,', False), (' "actualizado": null,', False)):
                self.assertEqual(bool(re.search(fecha, linea)), sola, (nombre, linea))


if __name__ == "__main__":
    unittest.main()
