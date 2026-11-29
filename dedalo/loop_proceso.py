#!/usr/bin/env python3
"""Subprocess control of the native loop.

Port of `_timeout`/`_matar_hijo`/`limpiar_sesiones` of dedalo.sh:
execution with a time cap and killing the whole process GROUP (the direct
child is usually `timeout` and the agent hangs off it; it only works if the
group is killed). In Python there is no need for the intermediate PID file: the
Popen keeps the process and cleanup lives in the engine; the same sentinel
`124` from GNU timeout is kept so the loop recognizes the cutoff.
"""

import json
import os
import signal
import subprocess
import sys
import time

_POSIX = os.name == "posix"

RC_TIMEOUT = 124  # same sentinel as GNU timeout / the script's _timeout


def _golpe_grupo(proc, espera=5):
    """SIGTERM to the process group; if still alive after `espera`s, SIGKILL."""
    def _kill(sig):
        if _POSIX:
            try:
                os.killpg(proc.pid, sig)
                return
            except (ProcessLookupError, PermissionError):
                return
        try:
            proc.kill()
        except OSError:
            pass

    _kill(signal.SIGTERM)
    for _ in range(espera):
        if proc.poll() is not None:
            return
        time.sleep(1)
    if proc.poll() is None:
        _kill(signal.SIGKILL)


def matar_grupo(proc, espera=5):
    """Kills a process and its WHOLE group (children included), TERM→KILL.

    For the engine's signal path: the loop's SIGTERM/SIGINT handler
    needs to kill the agent even while `run_con_timeout` is still blocked. The
    same running proc is passed; `espera=0` cuts instantly (direct KILL).
    """
    return _golpe_grupo(proc, espera)


def run_con_timeout(cmd, timeout, *, env=None, cwd=None,
                    stdout=None, stderr=None, vivo=None, entrada=None):
    """Runs `cmd` with a `timeout`-second cap.

    Returns `(returncode, salida, timed_out)`:
      · timed_out True if it exceeded the cap → returncode = RC_TIMEOUT (124) and
        the whole group was TERM→KILL'd, like the script's `_timeout` does.
      · `salida` = (stdout_bytes, stderr_bytes); if `stdout`/`stderr` are
        files or None, returns None in that position (like communicate).
      · Starts the child in its OWN session/group (start_new_session), so
        that `killpg(pid)` also takes down the agent hanging off it.
      · `vivo`: optional dictionary; filled with {"proc": Popen} BEFORE
        blocking so a signal handler can kill the group.
      · `entrada`: bytes for the child's stdin. Without it stdin is /dev/null,
        never the parent's: under the GUI that is an open pipe, and
        `claude -p` waits 3 s on it before every call.
    """
    kwargs = dict(env=env, cwd=cwd, stdout=stdout, stderr=stderr,
                  stdin=subprocess.PIPE if entrada is not None
                  else subprocess.DEVNULL)
    if _POSIX:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kwargs)
    if vivo is not None:
        vivo["proc"] = proc
    timed_out = False
    try:
        try:
            salida = proc.communicate(input=entrada, timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _golpe_grupo(proc)
            salida = proc.communicate()
    finally:
        if proc.poll() is None:
            _golpe_grupo(proc, espera=0)
    rc = RC_TIMEOUT if timed_out else proc.returncode
    return rc, salida, timed_out


def limpiar_sesiones(binario, proyecto, desde_ms, log, log_resultado=None):
    """Deletes the opencode sessions created by this run in `proyecto`.

    Port of the script's `limpiar_sesiones()` with the same criterion
    (directory == proyecto and created >= desde_ms), but WITHOUT dependency on
    `jq` (the JSON is parsed with the stdlib). Each CLI call goes with a
    20 s cap: this function is on the stop path and cannot
    hang. Returns the number of deleted sessions.
    """
    if not binario or not os.path.exists(binario):
        return 0
    if not proyecto or not os.path.isdir(str(proyecto)):
        return 0

    from .loop_agentes import flags_standalone
    extra = flags_standalone(binario, str(proyecto))

    def _session_list():
        rc, salida, _t = run_con_timeout(
            [binario, "session", "list", "--format", "json", *extra], 20,
            cwd=str(proyecto),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if rc != 0 and not salida[0]:
            return []
        try:
            datos = json.loads(salida[0].decode("utf-8", "replace") or "[]")
        except ValueError:
            return []
        if not isinstance(datos, list):
            return []
        return datos

    borradas = 0
    for sesion in _session_list():
        if not isinstance(sesion, dict):
            continue
        if (sesion.get("directory") == str(proyecto)
                and sesion.get("created", 0) >= desde_ms):
            sid = sesion.get("id")
            if not sid:
                continue
            run_con_timeout([binario, "session", "delete", str(sid), *extra],
                            20,
                            cwd=str(proyecto),
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
            borradas += 1
    if borradas and log:
        mensaje = (
            f"[dedalo] Sesiones opencode eliminadas: {borradas}"
        )
        if log_resultado is not None:
            log_resultado(mensaje)
        else:
            try:
                with open(log, "a", encoding="utf-8") as f:
                    f.write(mensaje + "\n")
            except OSError:
                pass
    return borradas


def _cgroup_propio(leer=None):
    """cgroup v2 path of this process, or ""."""
    try:
        texto = leer("/proc/self/cgroup") if leer else open("/proc/self/cgroup",
                                                             encoding="utf-8").read()
    except OSError:
        return ""
    for linea in texto.splitlines():
        if linea.startswith("0::"):
            return linea[3:].strip()
    return ""


def _descendientes(raiz, listar=None):
    """Pids below `raiz` by parent pid (Linux /proc)."""
    if listar is None:
        def listar():
            hijos = {}
            for nombre in os.listdir("/proc"):
                if not nombre.isdigit():
                    continue
                try:
                    with open(f"/proc/{nombre}/stat", encoding="utf-8") as f:
                        campos = f.read().rsplit(")", 1)[1].split()
                    hijos.setdefault(int(campos[1]), []).append(int(nombre))
                except (OSError, IndexError, ValueError):
                    continue
            return hijos
    hijos = listar()
    vistos, pila = [], [raiz]
    while pila:
        for h in hijos.get(pila.pop(), []):
            if h not in vistos:
                vistos.append(h)
                pila.append(h)
    return vistos


def procesos_sobrantes(propio=None, leer=None, listar=None):
    """Processes left behind by an iteration (never the engine itself).

    In the engine's own systemd scope (`dedalo-*.scope`) that is every other
    process of the scope, including those that opened their own session and
    were reparented. Outside such a scope only the engine's descendants count:
    the cgroup there is the user's terminal or session and must not be touched.
    """
    propio = os.getpid() if propio is None else propio
    grupo = _cgroup_propio(leer)
    nombre = grupo.rsplit("/", 1)[-1]
    if nombre.startswith("dedalo-") and nombre.endswith(".scope"):
        try:
            ruta = "/sys/fs/cgroup" + grupo + "/cgroup.procs"
            texto = leer(ruta) if leer else open(ruta, encoding="utf-8").read()
            return [int(p) for p in texto.split() if p.isdigit() and int(p) != propio]
        except OSError:
            pass
    if not sys.platform.startswith("linux"):
        return []
    return _descendientes(propio, listar)


def limpiar_procesos_sobrantes(log=None, espera=3, matar=os.kill, sobrantes=None):
    """TERM, then KILL, the processes an iteration left running. Returns them."""
    pids = procesos_sobrantes() if sobrantes is None else sobrantes
    if not pids:
        return []
    for pid in pids:
        try:
            matar(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    limite = time.time() + espera
    vivos = list(pids)
    while vivos and time.time() < limite:
        time.sleep(0.2)
        vivos = [p for p in vivos if _vive(p)]
    for pid in vivos:
        try:
            matar(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    return pids


def _vive(pid):
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True

