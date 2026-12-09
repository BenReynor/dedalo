"""Keeps the computer awake while a loop runs, and checks free disk space.

A laptop that suspends overnight freezes the loop for hours (ARGUS, 2026-12-09:
suspended at 00:24, resumed at 08:20 with the baseline gate half done). While
the engine runs it holds a sleep inhibitor: `systemd-inhibit` on Linux,
`caffeinate` on macOS and `SetThreadExecutionState` on Windows. The screen can
still turn off; only system sleep is blocked. `DEDALO_DESPIERTO=0` disables it.

A full disk used to be noticed only by the gate, after an agent had already
worked on the task (that work was discarded). `espacio_insuficiente` checks
before the baseline and before each task, and `caches_grandes` names the
biggest build caches so the message says what to clean.
"""
import os
import shutil
import subprocess
import sys

MINIMO_GB_DEFECTO = 2.0
# Build caches that are safe to delete (they are rebuilt) and tend to grow.
CACHES = ("target/debug/incremental", "target/release/incremental", "target/debug/deps",
          "src-tauri/target/debug/incremental", "src-tauri/target/debug/deps",
          "src-tauri/target/release", "node_modules/.cache", ".next/cache", ".turbo")


class Inhibidor:
    """Context manager that blocks system sleep while it is open."""

    def __init__(self, motivo, environ=None, plataforma=None, popen=None, which=None):
        self.motivo = motivo
        self.environ = os.environ if environ is None else environ
        self.plataforma = plataforma or sys.platform
        self._popen = popen or subprocess.Popen
        self._which = which or shutil.which
        self.proc = None
        self.metodo = ""

    def __enter__(self):
        if self.environ.get("DEDALO_DESPIERTO", "1") == "0":
            return self
        try:
            if self.plataforma.startswith("linux") and self._which("systemd-inhibit"):
                self.proc = self._popen(
                    ["systemd-inhibit", "--what=sleep:idle", "--who=Dédalo",
                     f"--why={self.motivo}", "--mode=block", "sleep", "infinity"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL)
                self.metodo = "systemd-inhibit"
            elif self.plataforma == "darwin" and self._which("caffeinate"):
                self.proc = self._popen(["caffeinate", "-i", "-w", str(os.getpid())],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
                self.metodo = "caffeinate"
            elif self.plataforma == "win32":
                import ctypes
                # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
                self.metodo = "SetThreadExecutionState"
        except (OSError, AttributeError):
            self.proc, self.metodo = None, ""
        return self

    def __exit__(self, *exc):
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    self.proc.kill()
                except OSError:
                    pass
            self.proc = None
        elif self.metodo == "SetThreadExecutionState":
            try:
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            except (OSError, AttributeError):
                pass
        return False


def minimo_gb(environ=None):
    """Free space required to start a task: `DEDALO_MIN_DISCO_GB` or 2 GB."""
    valor = (environ if environ is not None else os.environ).get("DEDALO_MIN_DISCO_GB", "")
    try:
        return max(0.0, float(valor)) if valor.strip() else MINIMO_GB_DEFECTO
    except ValueError:
        return MINIMO_GB_DEFECTO


def espacio_insuficiente(ruta, environ=None, libre=None):
    """"" if `ruta` has enough free space, else a short reason with the numbers."""
    minimo = minimo_gb(environ)
    if minimo <= 0:
        return ""
    libre = libre or (lambda r: shutil.disk_usage(r).free)
    try:
        gb = libre(ruta) / 1024 ** 3
    except OSError:
        return ""
    if gb >= minimo:
        return ""
    return f"quedan {gb:.1f} GB libres en el disco del proyecto (mínimo {minimo:g} GB)"


def _tamano(ruta, limite_s=20.0):
    """Size in bytes of a folder (du when available, bounded in time)."""
    du = shutil.which("du")
    if du:
        try:
            out = subprocess.run([du, "-sk", ruta], capture_output=True, text=True,
                                 timeout=limite_s).stdout.split()
            return int(out[0]) * 1024 if out else 0
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return 0
    total = 0
    for base, _dirs, ficheros in os.walk(ruta):
        for f in ficheros:
            try:
                total += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return total


def caches_grandes(proyecto, tamano=None, minimo_gb=1.0):
    """[(relative path, GB)] of the known build caches over `minimo_gb`, biggest first."""
    tamano = tamano or _tamano
    out = []
    for rel in CACHES:
        ruta = os.path.join(proyecto, rel)
        if os.path.isdir(ruta):
            gb = tamano(ruta) / 1024 ** 3
            if gb >= minimo_gb:
                out.append((rel, gb))
    return sorted(out, key=lambda x: -x[1])


def consejo_espacio(proyecto, tamano=None):
    """Text naming the caches to delete, or a generic hint."""
    grandes = caches_grandes(proyecto, tamano)
    if not grandes:
        return "Libera espacio en el disco y relanza."
    lista = ", ".join(f"{rel} ({gb:.0f} GB)" for rel, gb in grandes[:4])
    return (f"Cachés de compilación que se pueden borrar (se regeneran): {lista}. "
            "Bórralas o libera espacio y relanza.")
