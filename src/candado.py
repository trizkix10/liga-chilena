"""Candado para que haya una sola actualización a la vez. Lo usan actualizar.sh y automatico.sh.

El candado es del sistema (flock) y va sobre la carpeta del proyecto, que el script ya abrió como descriptor 9. No crea
ningún archivo y se suelta solo cuando el script termina, aunque lo maten o se corte la luz: no puede quedar pegado.

Uso, desde bash:
    exec 9<"$RAIZ"
    python src/candado.py 0      # lo toma o termina de inmediato
    python src/candado.py 2100   # espera hasta 35 minutos a que se libere

Termina con 0 si lo tomó y con 75 si lo tiene otra actualización.
"""
import fcntl
import sys
import time

DESCRIPTOR = 9
OCUPADO = 75


def tomar(espera: float) -> bool:
    limite, avisado = time.monotonic() + espera, False
    while True:
        try:
            fcntl.flock(DESCRIPTOR, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= limite:
                return False
        if not avisado:
            print("Hay otra actualización corriendo: espero a que termine...", flush=True)
            avisado = True
        time.sleep(0.5)


if __name__ == "__main__":
    sys.exit(0 if tomar(float(sys.argv[1])) else OCUPADO)
