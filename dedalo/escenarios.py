"""Hidden test scenarios: acceptance checks the agents never see.

You write them (scripts `*.sh` or `*.py`, exit code 0 = passes) in
`.dedalo/escenarios/` of your folder. A scenario describes finished
behaviour, so it fails until its task is done; a comment in its first lines
says when it applies:

- `# tarea: login` — only for that task (its `id:` or words of its title);
- `# fase: FASE 2` — for every task of that phase;
- no tag — acceptance of the whole project: it runs on the final gate of
  the run. None runs on the baseline.

 They are not in the repo, the loop's
copy, the prompt or the map, and the gate only reports how many failed, never
their names or output, so an agent cannot shape the code to them. The full
output goes to `.dedalo/estado/escenarios_ultimo.log`, for you.

The agent's own gate (DEDALO_GATE_AGENTE=1) does not run them, so they
cannot be probed, and `.dedalo/escenarios/` is a protected path. With the
isolated mode the folder does not even exist inside the agent's sandbox.
"""

import os
import shutil
import subprocess
import sys

from . import rutas

TIEMPO_MAX_S = 600
EJEMPLO = """#!/usr/bin/env bash
# Hidden scenario (the agents never see this file). Exit code 0 = passes.
# It runs with the project as the current folder after every gate.
# Example: the app answers on /salud.
# curl -fsS http://localhost:8000/salud | grep -q ok
exit 0
"""


def carpeta(proyecto):
    return os.environ.get("DEDALO_ESCENARIOS") or os.path.join(rutas.dir_dedalo(proyecto),
                                                             "escenarios")


def listar(proyecto):
    try:
        nombres = sorted(os.listdir(carpeta(proyecto)))
    except OSError:
        return []
    return [os.path.join(carpeta(proyecto), n) for n in nombres
            if n.endswith((".sh", ".py")) and not n.startswith(("_", "."))]


def crear_ejemplo(proyecto):
    """Creates the folder with an example scenario; returns the folder."""
    destino = carpeta(proyecto)
    os.makedirs(destino, exist_ok=True)
    ejemplo = os.path.join(destino, "_ejemplo.sh")
    if not os.path.exists(ejemplo):
        with open(ejemplo, "w", encoding="utf-8") as f:
            f.write(EJEMPLO)
    return destino


def _argv(ruta):
    if ruta.endswith(".py"):
        return [sys.executable, ruta]
    bash = shutil.which("bash")
    return [bash, ruta] if bash else None


def etiquetas(ruta):
    """{"tarea": …, "fase": …} declared in the first lines of a scenario."""
    salida = {}
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            cabeza = [next(f, "") for _ in range(15)]
    except OSError:
        return salida
    for linea in cabeza:
        texto = linea.strip().lstrip("#").strip()
        for clave in ("tarea", "fase"):
            if texto.lower().startswith(clave + ":"):
                salida[clave] = texto.split(":", 1)[1].strip()
    return salida


def _casa(valor, texto):
    valor, texto = valor.lower().strip(), (texto or "").lower()
    return bool(valor) and (valor == texto or all(p in texto for p in valor.split()))


def aplicables(proyecto, tarea="", tarea_id="", fase="", final=False):
    """The scenarios that apply to this gate (see the module doc)."""
    salida = []
    for ruta in listar(proyecto):
        e = etiquetas(ruta)
        if "tarea" in e:
            if tarea and (_casa(e["tarea"], tarea) or e["tarea"].lower() == tarea_id.lower()):
                salida.append(ruta)
        elif "fase" in e:
            if tarea and _casa(e["fase"], fase):
                salida.append(ruta)
        elif final:
            salida.append(ruta)
    return salida


def correr(proyecto, registro=None, escenarios=None):
    """(passed, failed) counts; the output of each goes only to `registro`."""
    escenarios = listar(proyecto) if escenarios is None else escenarios
    registro = registro or rutas.estado(proyecto, "escenarios_ultimo.log")
    pasados = fallidos = 0
    partes = []
    for ruta in escenarios:
        argv = _argv(ruta)
        if argv is None:
            partes.append(f"== {os.path.basename(ruta)}: sin bash, omitido")
            continue
        try:
            p = subprocess.run(argv, cwd=proyecto, capture_output=True, text=True,
                               timeout=TIEMPO_MAX_S)
            ok, salida = p.returncode == 0, (p.stdout + p.stderr)[-4000:]
            estado = "OK" if ok else f"FALLÓ (rc={p.returncode})"
        except (OSError, subprocess.TimeoutExpired) as e:
            ok, salida, estado = False, str(e), "FALLÓ"
        pasados += ok
        fallidos += not ok
        partes.append(f"== {os.path.basename(ruta)}: {estado}\n{salida}")
    if escenarios:
        try:
            os.makedirs(os.path.dirname(registro), exist_ok=True)
            with open(registro, "w", encoding="utf-8") as f:
                f.write("\n".join(partes) + "\n")
        except OSError:
            pass
    return pasados, fallidos
