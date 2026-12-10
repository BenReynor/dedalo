#!/usr/bin/env python3
"""Dédalo MCP (Model Context Protocol) server.

Exposes project state and loop actions (install, gate, start/stop, resolve manual
review) to an MCP client —e.g. a "pilot" agent— over stdio (JSON-RPC). It is a
non-Qt process: it only imports modules without PySide, so it can run headless.

Transport: stdio (no ports opened). Start:

    python -m dedalo.mcp_server

The loop's manual review is resolved by writing to
`<proyecto>/.dedalo/review/decision` (APPROVE / "REJECT <motivo>"), which is
exactly what `resolver_revision` does: a pilot can answer a pending review
when the loop pauses (subject to `REVISION_APRUEBA_AGENTE` for APPROVE).

Security note: `iniciar_loop` launches the engine in the background with
`start_new_session=True` and its stdout/stderr go to /dev/null —NEVER to the
server's stdio, as that would corrupt the JSON-RPC channel.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time

from . import (
    consentimiento,
    loop_launch,
    loop_proceso,
    loops_estado,
    modelos,
    net,
    plantillas,
    proyectos,
    rutas,
)
from .gate import argv_gate

try:
    from mcp.server.mcpserver import MCPServer
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "El servidor MCP necesita la dependencia opcional 'mcp'. "
        "Instálala con: pip install 'dedalo[mcp]'"
    ) from exc

# Curated program manual: delivered as `instructions` in initialize
# (context shown to MCP clients by the model) and as resource
# `dedalo://manual`. Embedded in the code so it's available in the
# packaged/frozen app where docs/ are not distributed.
MANUAL = """\
Dédalo is a desktop panel (PySide6) and an MCP server for orchestrating CLI
AI agents (opencode, codex, claude) that work autonomously on a project,
iterating task by task on `plan.md`.

HOW THE LOOP WORKS
- Takes the first pending task from `plan.md`, passes it to an agent and,
  after executing it, runs the project's "gate" (tests + lint).
- Only commits if the gate passes; if it fails, the iteration does not commit.
- With `revision_manual` active, the loop PAUSES before committing and waits for
  a decision (APPROVE / REJECT) from a human. By default an agent's APPROVE is
  ignored (`REVISION_APRUEBA_AGENTE=0`); REJECT is always honored.
- If there is no internet, the loop stops.

PROJECT FILES (same as exposed at dedalo://{nombre}/{fichero})
- plan.md ......... tasks: `- [ ]` pending, `- [x]` done, `- [B]` blocked.
- lecciones.md .... lessons accumulated across iterations.
- CONTEXTO.md ..... summary state / continuity notes.
- progreso.log .... iteration trace (text).
- metrics.jsonl ... metrics per iteration (one JSON line each).
- incidencias.jsonl structured incidents (one JSON line each).
- mapeo.txt ....... project map/index.

CONCEPTS
- "project": directory registered in Dédalo (name -> path).
- "gate": project verification command (tests + lint).
- "manual review": loop pause awaiting diff approval.
- "task agent" / "reviewer agent": CLIs assigned to execute and to review.

TYPICAL FLOW WITH THESE TOOLS (spend few tokens)
1. resumen_proyecto: state in a few lines (start here, not with the log).
2. validar_plan / grafo: is the plan valid, what runs in which order, what
   each task unlocks and which agent/model will run it (`usara`).
3. instalar_proyecto + confiar_gate for a new project (the gate needs consent).
4. configurar_lanzamiento, then iniciar_loop (returns pid and baseline).
5. esperar_evento: one long call per event instead of polling; then
   cola_log with few lines only if you need detail.
6. agregar_tareas while it runs; editar_tarea to change one task (weight,
   agent/model, gate, dependencies, criterion, state; never «done»);
   pista_tarea before retrying a blocked task;
   tareas_en_curso for what is being done now. estado_loop also says if the
   run waits for quota (cuota) or stopped at the end of a phase (pausa_fase):
   do its manual checks, then continuar_fase. ensayo = dry run with cost.
   With propuestas_con_aprobacion, tasks the agents add wait in
   tareas_propuestas (listar / aprobar / descartar).
7. resolver_revision(APPROVE|REJECT) for a pending manual review.
8. integrar_run / limpiar / deshacer_run after the run; detener_loop to stop.
Reading: estado_proyecto, leer_plan / leer_lecciones / leer_contexto /
leer_fichero, leer_incidencias, resumen_metricas, estado_agentes,
listar_modelos, listar_plantillas, correr_gate (blocking).
Options worth knowing (configurar_lanzamiento): reanudar_tras_cuota makes the
loop wait for the provider's reset when the quota runs out (off: it stops);
respaldo goes on at once with the next agent of a chain; pesos maps
ligero/normal/pesado to an agent and model; modelo_escalado gives the retries
of a task that resists a stronger model; max_agentes > 1 runs ready tasks of
a graph plan (`depende:`) in parallel lanes (experimental; registro_cambios
says what each task changed; without `depende:` tasks go one after another);
aislar puts agents and gate in a sandbox with the network closed. Hidden test scenarios (.dedalo/escenarios/) are the
user's: never write or look for them, or they stop being hidden.
Optional skills with this guidance: instalar_skills. To explain Dédalo to a
person, read the guide: guia() for its index, guia("4") or guia("plan") for
a section (resource dedalo://guia has it whole). For an EXISTING project,
propose changes by delta: cambios(accion="nuevo", texto=…) against ESPEC.md,
then validar and aplicar.

The full text of this manual is in the resource `dedalo://manual`.
"""

mcp = MCPServer("dedalo", instructions=MANUAL)

# Files a client can read via resource dedalo://{name}/{file}.
FICHEROS_RECURSO = (
    "plan.md",
    "lecciones.md",
    "CONTEXTO.md",
    "progreso.log",
    "metrics.jsonl",
    "incidencias.jsonl",
    "mapeo.txt",
)

# Loops launched from THIS process: name → subprocess.Popen. The persisted
# state (pid/origin) lives in `loops_estado` and is shared with the GUI, so a
# restarted MCP server (or the GUI) can still see/stop it.
_LOOPS: dict[str, subprocess.Popen] = {}
RC_TIMEOUT_LOOP = loop_proceso.RC_TIMEOUT


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _ruta_de(nombre):
    """Project path in the registry (raises ValueError if it does not exist)."""
    proy = proyectos.cargar().get(nombre)
    if not proy or not proy.get("ruta"):
        raise ValueError(f"proyecto desconocido: {nombre!r}")
    return proy["ruta"]


def _leer_texto(ruta):
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _cola(texto, lineas):
    try:
        n = max(1, int(lineas))
    except (TypeError, ValueError):
        n = 1
    return "\n".join(texto.splitlines()[-n:])


def _leer_jsonl(ruta):
    """List of dicts from a .jsonl; ignores corrupt or empty lines."""
    if not os.path.isfile(ruta):
        return []
    datos = []
    with open(ruta, encoding="utf-8", errors="replace") as f:
        for linea in f:
            linea = linea.strip()
            if not linea:
                continue
            try:
                obj = json.loads(linea)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                obj["_crudo"] = linea
                datos.append(obj)
    return datos


def _ruta_de_fichero(nombre, fichero):
    """Resolves a project file to its current location (`.dedalo/` or legacy)."""
    proyecto = _ruta_de(nombre)
    if fichero in rutas.PROYECTO or fichero == ".gitignore":
        return rutas.proyecto_archivo(proyecto, fichero)
    if fichero in rutas.ESTADO_LEGACY:
        return rutas.estado(proyecto, fichero)
    return os.path.join(proyecto, fichero)


# One automatic relaunch per project after an out-of-memory kill, at most
# every REINTENTO_MEMORIA_S seconds (a machine that keeps running out of memory
# must not relaunch forever).
REINTENTO_MEMORIA_S = 2 * 3600
_REINTENTOS_MEMORIA = {}


def _unidad_de(argv):
    """`--unit=` value of a `systemd-run` command, or ""."""
    for a in argv or []:
        if str(a).startswith("--unit="):
            return str(a)[len("--unit="):]
    return ""


def _tras_muerte(nombre, proc, unidad, relanzar, murio=None, ahora=None):
    """After the engine exits: relaunch once if systemd-oomd killed its scope.

    On ARGUS (2026-11-28) the loop died three times for lack of memory and
    stayed stopped until someone noticed. The engine cannot save itself (the
    whole scope is killed), but this server lives outside it. Returns True if
    it relaunched.
    """
    if not nombre or not unidad or proc.returncode is None or proc.returncode >= 0:
        return False
    if murio is None:
        from .loop import murio_por_memoria as murio  # lazy: heavy module
    if not murio(nombre, unidad=unidad):
        return False
    ahora = time.time() if ahora is None else ahora
    if ahora - _REINTENTOS_MEMORIA.get(nombre, 0) < REINTENTO_MEMORIA_S:
        return False
    _REINTENTOS_MEMORIA[nombre] = ahora
    relanzar(nombre)
    return True


def _recoger_al_terminar(proc, nombre="", unidad=""):
    """Waits for `proc` in a daemon thread so it is reaped as soon as it exits.

    Reaping only in `_recoger_terminados` left a finished loop as a zombie
    until some tool was called again, and a zombie still answers `kill -0`.
    With `nombre` and `unidad` it also relaunches once after an OOM kill."""
    def _esperar():
        proc.wait()
        try:
            _tras_muerte(nombre, proc, unidad,
                         lambda n: _iniciar(n, memoria_baja=True))
        except Exception:  # noqa: BLE001 - a reaper thread must never raise
            pass
    threading.Thread(target=_esperar, name=f"dedalo-wait-{proc.pid}",
                     daemon=True).start()


def _recoger_terminados():
    """Reaps loops this server launched that already exited (no zombies)."""
    for nombre, proc in list(_LOOPS.items()):
        if proc.poll() is not None:
            _LOOPS.pop(nombre, None)

def _estado_loop(nombre):
    """Dict with the project's loop state: running, pid, origin, pending review.

    The running state comes from `loops_estado`, the shared registry the GUI
    also reads/writes, so this reflects loops started by EITHER the MCP or the
    GUI (not just this process's own children).
    """
    _recoger_terminados()
    est = loops_estado.estado(nombre)
    fondo = rutas.dir_review(_ruta_de(nombre))
    pendiente = os.path.isfile(os.path.join(fondo, "waiting"))
    tarea = ""
    tarea_ruta = os.path.join(fondo, "tarea.txt")
    if pendiente and os.path.isfile(tarea_ruta):
        try:
            with open(tarea_ruta, encoding="utf-8", errors="replace") as f:
                tarea = f.read().strip()
        except OSError:
            tarea = ""
    return {
        "nombre": nombre,
        "corriendo": est["corriendo"],
        "pid": est["pid"],
        "origen": est["origen"],
        "revision_pendiente": pendiente,
        "tarea_en_revision": tarea,
        "baseline": _baseline_del_ultimo_run(_ruta_de(nombre)),
        **_espera_y_pausa(_ruta_de(nombre), est["corriendo"]),
    }


def _ultimo_run(ruta):
    texto = _leer_texto(rutas.log(ruta)) or ""
    corte = texto.rfind("== DEDALO INICIADO")
    return texto[corte:] if corte >= 0 else ""


def _en_curso(ruta, corriendo):
    """[{carril, iteracion, tarea, rama}] of the tasks being worked on now.

    One lane today (tasks in a row); the list shape is ready for several."""
    run = _ultimo_run(ruta)
    if not corriendo or not run:
        return []
    from .carriles import en_curso_del_log
    return en_curso_del_log(run)


def _espera_y_pausa(ruta, corriendo):
    """Quota wait, phase pause and lanes of the latest run, for estado_loop."""
    run = _ultimo_run(ruta)
    cuota = {"esperando": False}
    espera = run.rfind("ESPERANDO CUOTA")
    if corriendo and espera >= 0 and "== Iteración" not in run[espera:]:
        m = re.search(r"se reanuda a las (\d{1,2}:\d{2})", run[espera:espera + 200])
        cuota = {"esperando": True, "reanuda": m.group(1) if m else ""}
    pausa = None
    if "PAUSA DEL PLAN: " in run and not corriendo:
        ultima = list(re.finditer(r"PAUSA DEL PLAN: (fase terminada «(.*?)»|[^\n]*)", run))[-1]
        verificacion = re.findall(r"\n  - ([^\n]+)", run[ultima.end():ultima.end() + 2000])
        pausa = {"fase": ultima.group(2) or "", "motivo": ultima.group(1)[:200],
                 "verificacion_manual": verificacion[:10],
                 "como_seguir": "continuar_fase(nombre)"}
    carriles = _en_curso(ruta, corriendo)
    aislado = bool(run) and "AISLADO: agentes y gate en" in run[:6000]
    return {"cuota": cuota, "pausa_fase": pausa, "carriles": carriles,
            "carriles_activos": len(carriles), "aislado": aislado}


def _baseline_del_ultimo_run(ruta, desde=0):
    """State of the latest run's baseline: ok / tolerado / fallo / pendiente.

    On a failure it carries the failed checks (from the abort line) and the
    last lines of gate_ultimo.log, so a client sees WHY without reading files.
    """
    # `desde` is a byte offset (os.path.getsize): slice the bytes, not the
    # decoded text, or a log with \r\n line ends (Windows) is cut elsewhere.
    try:
        with open(rutas.log(ruta), "rb") as f:
            f.seek(desde)
            texto = f.read().decode("utf-8", "replace").replace("\r\n", "\n")
    except OSError:
        texto = ""
    corte = texto.rfind("== DEDALO INICIADO")
    run = texto[corte:] if corte >= 0 else ""
    if not run:
        return {"estado": "sin_run"}
    if "Baseline GATE OK" in run:
        return {"estado": "ok"}
    if "baseline rojo en un proyecto sin tareas hechas" in run:
        return {"estado": "tolerado"}
    marca = "ABORTADO: baseline falló: "
    i = run.find(marca)
    if i >= 0:
        detalle = run[i + len(marca):].split("\n", 1)[0].strip()
        salida = _leer_texto(rutas.estado(ruta, "gate_ultimo.log")) or ""
        return {"estado": "fallo", "checks": detalle,
                "salida": "\n".join(salida.strip().splitlines()[-15:])}
    return {"estado": "pendiente"}


# Seconds iniciar_loop waits for the baseline before returning.
ESPERA_BASELINE_S = 120


def _esperar_baseline(ruta, proc, desde=0, espera=None, dormir=time.sleep):
    """Waits until the new run's baseline is decided or the engine exits."""
    limite = time.time() + (ESPERA_BASELINE_S if espera is None else espera)
    estado = {"estado": "pendiente"}
    while time.time() < limite:
        estado = _baseline_del_ultimo_run(ruta, desde)
        if estado["estado"] not in ("pendiente", "sin_run") or proc.poll() is not None:
            break
        dormir(1)
    return estado


# ---------------------------------------------------------------------------
# READ tools
# ---------------------------------------------------------------------------

def listar_proyectos() -> str:
    """Lists the registered projects: name, path and whether the path exists."""
    reg = proyectos.cargar()
    return json.dumps([
        {"nombre": n, "ruta": d.get("ruta", ""), "existe": os.path.isdir(d.get("ruta", ""))}
        for n, d in reg.items()
    ], ensure_ascii=False, indent=2)


def estado_proyecto(nombre: str) -> str:
    """Summary of a project: plan, lessons, context and loop state."""
    ruta = _ruta_de(nombre)
    from .plan import Plan as _Plan
    p = _Plan(rutas.proyecto_archivo(ruta, "plan.md"))
    p.cargar()
    pend, hechas, bloq = p.conteo()
    lecciones = rutas.proyecto_archivo(ruta, "lecciones.md")
    contexto = rutas.proyecto_archivo(ruta, "CONTEXTO.md")
    return json.dumps({
        "nombre": nombre,
        "ruta": ruta,
        "existe": os.path.isdir(ruta),
        "plan": {"pendientes": pend, "hechas": hechas, "bloqueadas": bloq,
                 "para_persona": len(p.manuales)},
        "lecciones": {"existe": os.path.isfile(lecciones),
                      "bytes": os.path.getsize(lecciones) if os.path.isfile(lecciones) else 0},
        "contexto": {"existe": os.path.isfile(contexto),
                     "bytes": os.path.getsize(contexto) if os.path.isfile(contexto) else 0},
        "loop": _estado_loop(nombre),
        "run_sin_integrar": _run_sin_integrar(
            ruta, (loop_launch.config_de_proyecto(nombre)[0].get("padre") or "").strip()),
    }, ensure_ascii=False, indent=2)


def leer_fichero(nombre: str, fichero: str) -> str:
    """Returns the content of an allowed project file.

    `fichero` must be in the whitelist (plan.md, lecciones.md,
    CONTEXTO.md, progreso.log, metrics.jsonl, incidencias.jsonl, mapeo.txt).
    """
    if fichero not in FICHEROS_RECURSO:
        raise ValueError(
            f"fichero no permitido: {fichero!r}. Permitidos: {list(FICHEROS_RECURSO)}")
    return _leer_fichero(nombre, fichero)


def _leer_fichero(nombre, fichero):
    ruta = _ruta_de_fichero(nombre, fichero)
    if not os.path.isfile(ruta):
        return ""
    with open(ruta, encoding="utf-8", errors="replace") as f:
        return f.read()


def leer_incidencias(nombre: str, limite: int = 10, completo: bool = False) -> str:
    """Latest structured incidents (incidencias.jsonl) of the project.

    Short by default: the last 10 with their reason cut to 300 characters;
    `completo=true` returns them whole (and `limite` raises the count).
    """
    datos = _leer_incidencias(nombre, limite)
    if not completo and isinstance(datos, list):
        datos = [{**d, "motivo": str(d.get("motivo", ""))[:300]} if isinstance(d, dict) else d
                 for d in datos]
    return json.dumps(datos, ensure_ascii=False, indent=2)


def _leer_incidencias(nombre, limite):
    ruta = _ruta_de_fichero(nombre, "incidencias.jsonl")
    incidencias = _leer_jsonl(ruta)
    for inc in incidencias:
        inc.pop("_crudo", None)
    return incidencias[-max(1, int(limite)):]


def resumen_metricas(nombre: str, iteraciones: int = 5) -> str:
    """Project metrics summary (progreso.log + metrics.jsonl); the last
    `iteraciones` iterations (5 by default, up to 100)."""
    from .metricas import parsear_log as _parsear
    ruta = _ruta_de_fichero(nombre, "progreso.log")
    datos = _parsear(ruta)
    from .metricas import (
        checks_lentos,
        coste_acumulado,
        resumen_revisor,
        tamano_prompts,
    )
    proyecto = _ruta_de(nombre)
    return json.dumps({
        "resumen": datos.get("resumen", {}),
        "acumulado": coste_acumulado(proyecto, rutas.proyecto_archivo(proyecto, "plan.md"), ruta),
        "revisor": resumen_revisor(proyecto),
        "checks_lentos": checks_lentos(proyecto),
        "prompts": tamano_prompts(proyecto),
        "iteraciones": datos.get("iteraciones", [])[-max(0, min(int(iteraciones), 100)):],
    }, ensure_ascii=False, indent=2)


def cola_log(nombre: str, lineas: int = 30, solo_ultimo_run: bool = True) -> str:
    """Last `lineas` lines of progreso.log.

    By default only lines of the latest run (from its `== DEDALO INICIADO`
    header), so an old run's ABORTADO is not read as the current state.
    """
    ruta = _ruta_de_fichero(nombre, "progreso.log")
    if not os.path.isfile(ruta):
        return ""
    texto = _leer_fichero(nombre, "progreso.log")
    if solo_ultimo_run:
        corte = texto.rfind("== DEDALO INICIADO")
        if corte >= 0:
            texto = texto[texto.rfind("\n", 0, corte) + 1:]
    return _cola(texto, lineas)


def estado_agentes() -> str:
    """State of each CLI agent: installed, path and whether it has a session."""
    return json.dumps(modelos.estado_agentes(), ensure_ascii=False, indent=2)


def listar_modelos() -> str:
    """Known models (opencode catalog) with the suggested one first."""
    disponibles = modelos.lista_modelos()
    return json.dumps({
        "sugerido": modelos.sugerido(disponibles),
        "modelos": disponibles,
    }, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# ACTION tools
# ---------------------------------------------------------------------------

def listar_plantillas() -> str:
    """Gate templates available to install (web, python, node, rust, go, generic)."""
    return json.dumps({"plantillas": plantillas.disponibles()},
                      ensure_ascii=False, indent=2)


# Places an agent must never turn into a project: installing writes files and
# runs `git init` there. Home-relative entries are matched as subtrees.
# `/var` is listed by subtree because /var/www is a normal project location and
# macOS keeps temp dirs under /private/var/folders.
_SISTEMA_PROHIBIDO = ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/boot",
                      "/dev", "/proc", "/sys", "/root", "/opt", "/snap",
                      "/var/lib", "/var/log", "/var/cache", "/var/spool",
                      "/var/run", "/var/mail")
_HOME_PROHIBIDO = (".ssh", ".gnupg", ".config", ".local", ".cache", ".claude",
                   ".opencode", ".mozilla", ".pki", ".docker", ".kube", ".aws")


def _ruta_prohibida(ruta):
    """Reason why `ruta` (already resolved) is unsafe as a project, or ""."""
    home = os.path.realpath(os.path.expanduser("~"))
    if ruta in (os.sep, home):
        return "la raíz o el $HOME completo"
    for base in _SISTEMA_PROHIBIDO:
        # Resolved too: on macOS /etc is a symlink to /private/etc.
        base = os.path.realpath(base)
        if ruta == base or ruta.startswith(base + os.sep):
            return f"un directorio del sistema ({base})"
    for nombre in _HOME_PROHIBIDO:
        base = os.path.join(home, nombre)
        if ruta == base or ruta.startswith(base + os.sep):
            return f"un directorio sensible (~/{nombre})"
    return ""


def instalar_proyecto(ruta: str, nombre: str = "", plantilla: str = "",
                      sobrescribir: bool = False) -> str:
    """Installs the templates in `ruta`, initializes git and registers the project.

    `plantilla` picks one or more gate templates (see `listar_plantillas`),
    comma separated, e.g. `"rust,go"`; empty uses the persisted choice or the
    default Python/backend checks. Special value `"auto"` detects stacks from
    project files. The selection accumulates and is persisted in `.dedalo/plantilla`.

    Safety: a name already registered at a DIFFERENT path is refused unless
    `sobrescribir=True`. Otherwise a prompt-injected agent could repoint an
    existing project (say, your main repo) to an attacker-controlled gate.
    System directories, `$HOME` itself and dotfile trees (`~/.ssh`,
    `~/.config`...) are always refused, symlinks resolved.
    """
    ruta = os.path.realpath(os.path.expanduser(ruta))
    motivo = _ruta_prohibida(ruta)
    if motivo:
        raise ValueError(f"{ruta} no puede ser un proyecto: es {motivo}.")
    nombre = (nombre or os.path.basename(ruta.rstrip(os.sep))).strip()
    previo = (proyectos.cargar().get(nombre) or {}).get("ruta")
    if previo and os.path.realpath(previo) != ruta and not sobrescribir:
        raise ValueError(
            f"el proyecto {nombre!r} ya está registrado en {previo}. "
            "Usa otro nombre o sobrescribir=True para cambiarlo.")
    os.makedirs(ruta, exist_ok=True)
    creados = plantillas.instalar(ruta, plantilla or None)
    git = plantillas.inicializar_git(ruta)
    proyectos.registrar(nombre, ruta)
    # New projects: the loop works in its own copy, the user's folder stays free.
    config = dict(proyectos.leer_config_proyecto(nombre))
    config.setdefault("lanzamiento", {}).setdefault("trabajo_aislado", True)
    proyectos.guardar_config_proyecto(proyectos.cargar(), nombre, config)
    activas = plantillas.plantillas_de(ruta)
    return json.dumps({"nombre": nombre, "ruta": ruta,
                       "plantillas": activas,
                       "creados": creados, "git": git,
                       "avisos_plan": plantillas.validar_orden(
                           ruta, activas, rutas.proyecto_archivo(ruta, "plan.md")),
                       "agentes": [{"nombre": a["nombre"], "version": a["version"]}
                                   for a in modelos.estado_agentes() if a["instalado"]]},
                      ensure_ascii=False, indent=2)


def confiar_gate(nombre: str) -> str:
    """Approves the project's gate_checks (the consent the gate needs).

    The engine and `correr_gate` refuse to run a repo's gate without consent
    and the GUI asks the user; a headless MCP client has no terminal, so it
    needs this tool.
    """
    ruta = _ruta_de(nombre)
    consentimiento.confiar(ruta)
    return json.dumps({"proyecto": nombre,
                       "gate_confiado": consentimiento.concedido(ruta)},
                      ensure_ascii=False, indent=2)


def correr_gate(nombre: str, timeout_s: int = 1800) -> str:
    """Runs the project gate (blocking, with timeout) and returns its output.

    It requires the same consent as the engine: a cloned repo can bring
    arbitrary commands in `gate_checks/`. On timeout the whole gate process
    group is stopped, so a backend started by a check cannot keep running.
    """
    ruta = _ruta_de(nombre)
    argv = argv_gate(getattr(sys, "frozen", False))
    env = loop_launch.filtrar_entorno(os.environ)
    loop_launch.entorno_python(env, getattr(sys, "frozen", False))
    # Same as the loop: the project's .venv first, or pytest/ruff/python
    # called by name in the checks miss its dependencies.
    from .loop import con_venv_del_proyecto
    env = dict(con_venv_del_proyecto(env, ruta))
    if not consentimiento.concedido(ruta, env):
        return json.dumps({
            "rc": 3, "timeout": False, "stdout": "",
            "stderr": "gate sin consentimiento; ejecuta confiar_gate primero",
        }, ensure_ascii=False, indent=2)
    try:
        loop_launch.juez_del_proyecto(
            env, loop_launch.config_de_proyecto(nombre)[0], ruta)
    except ValueError as e:
        return json.dumps({"rc": 2, "stdout": "", "stderr": str(e)})
    try:
        proc = subprocess.Popen(
            argv, cwd=ruta, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=(os.name != "nt"))
    except OSError as e:
        return json.dumps({"rc": 127, "timeout": False, "stdout": "",
                           "stderr": str(e)},
                          ensure_ascii=False, indent=2)
    try:
        salida, error = proc.communicate(timeout=max(1, int(timeout_s)))
    except subprocess.TimeoutExpired:
        loops_estado.matar(proc.pid, espera=5)
        try:
            salida, error = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            salida, error = proc.communicate()
        return json.dumps({"rc": -1, "timeout": True,
                           "stdout": salida or "", "stderr": error or ""},
                          ensure_ascii=False, indent=2)
    return json.dumps({"rc": proc.returncode, "stdout": salida or "",
                       "stderr": error or ""},
                      ensure_ascii=False, indent=2)


def iniciar_loop(nombre: str) -> str:
    """Launches the loop in the background for the project (returns the pid)."""
    return _iniciar(nombre)


def _iniciar(nombre, memoria_baja=False):
    ruta = _ruta_de(nombre)
    estado = _estado_loop(nombre)
    if estado["corriendo"]:
        return json.dumps({"iniciado": False, "motivo": "ya está corriendo",
                           **estado}, ensure_ascii=False, indent=2)
    if not net.hay_internet():
        return json.dumps({"iniciado": False,
                           "motivo": "sin conexión a internet"},
                          ensure_ascii=False, indent=2)
    if not consentimiento.concedido(
            ruta, loop_launch.filtrar_entorno(os.environ)):
        return json.dumps({
            "iniciado": False,
            "motivo": "gate sin consentimiento; ejecuta confiar_gate primero",
        }, ensure_ascii=False, indent=2)
    conf, nav = loop_launch.config_de_proyecto(nombre)
    plan = loop_launch.preparar(conf, nav, nombre=nombre, origen="mcp")
    if not plan["detectados"]:
        return json.dumps({"iniciado": False, "detectados": [],
                           "motivo": "ningún agente CLI con sesión"},
                          ensure_ascii=False, indent=2)
    if memoria_baja:
        # Relaunch after an OOM kill: lighter builds, and say why in the log.
        plan["env"]["CARGO_BUILD_JOBS"] = "1"
        plan["env"]["DEDALO_TRAS_MEMORIA"] = "1"
    programa, argv = loop_launch.en_scope_propio(
        plan["programa"], plan["argv"], nombre, plan["env"])
    try:
        desde_log = os.path.getsize(rutas.log(ruta))
    except OSError:
        desde_log = 0
    proc = subprocess.Popen(
        [programa] + argv, cwd=ruta,
        env=plan["env"], stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=(os.name != "nt"))
    _LOOPS[nombre] = proc
    _recoger_al_terminar(proc, nombre, _unidad_de(argv))
    # Register immediately so the GUI (which reads the same file) sees the loop
    # even before the engine has finished booting; the engine re-registers
    # itself with the same pid once it holds its lock.
    loops_estado.registrar(nombre, proc.pid, origen="mcp")
    baseline = (_esperar_baseline(ruta, proc, desde_log) if not memoria_baja
                else {"estado": "pendiente"})
    return json.dumps({
        "nombre": nombre, "pid": proc.pid, "baseline": baseline,
        "agente_tarea": plan["agente_tarea"],
        "agente_revisor": plan["agente_revisor"],
        "revision_manual": bool(conf.get("revision_manual")),
    }, ensure_ascii=False, indent=2)


def estado_loop(nombre: str) -> str:
    """Loop state: running, pid, pending manual review and its task."""
    return json.dumps(_estado_loop(nombre), ensure_ascii=False, indent=2)


def detener_loop(nombre: str, espera_s: int = 5) -> str:
    """Stops the project loop (TERM→KILL for its whole process group)."""
    estado = _estado_loop(nombre)
    if not estado["pid"]:
        return json.dumps({"nombre": nombre, "detenido": False,
                           "motivo": "no estaba corriendo"},
                          ensure_ascii=False, indent=2)
    proc = _LOOPS.pop(nombre, None)
    espera = max(0, int(espera_s))
    terminado = True
    if proc and proc.poll() is None:
        terminado = loops_estado.matar(proc.pid, espera=espera)
        if not terminado:
            _LOOPS[nombre] = proc
        proc.poll()  # reap it: our own child stays a zombie otherwise
    elif proc is None:
        terminado = loops_estado.matar(estado["pid"], espera=espera)
    if not terminado:
        return json.dumps({
            "nombre": nombre, "pid": estado["pid"], "detenido": False,
            "motivo": "el proceso sigue vivo; no se pudo detener",
        }, ensure_ascii=False, indent=2)
    loops_estado.olvidar(nombre)
    return json.dumps({"nombre": nombre, "pid": estado["pid"], "detenido": True},
                      ensure_ascii=False, indent=2)


def resolver_revision(nombre: str, decision: str, motivo: str = "") -> str:
    """Resolves the pending manual review by writing `.dedalo/review/decision`.

    `decision`: "APPROVE" (accept the diff) or "REJECT" (reject; uses `motivo`).
    It is what lets a pilot agent answer a pending review when the loop pauses
    awaiting approval.

    The file carries a `# origen=mcp` marker so the loop can audit
    who decided and apply the `REVISION_APRUEBA_AGENTE` policy: by default
    (0) the loop IGNORES an APPROVE issued by an agent and keeps waiting for a
    person. With `REVISION_APRUEBA_AGENTE=1` the agent may approve.
    """
    decision = decision.strip().upper()
    if decision not in ("APPROVE", "REJECT"):
        raise ValueError("decision debe ser APPROVE o REJECT")
    fondo = rutas.dir_review(_ruta_de(nombre))
    os.makedirs(fondo, exist_ok=True)
    texto = ("APPROVE" if decision == "APPROVE"
             else "REJECT " + (motivo or "").strip()) + "\n# origen=mcp\n"
    destino = os.path.join(fondo, "decision")
    # 0o600: the decision is sensitive and only the same user's loop reads it.
    fd = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texto)
    return json.dumps({"nombre": nombre, "decision": decision,
                       "detalle": texto.strip()}, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Resources: dedalo://{nombre}/{fichero}
# ---------------------------------------------------------------------------

def leer_contexto(nombre: str) -> str:
    """Returns the content of the project's `CONTEXTO.md` (alias of leer_fichero)."""
    return _leer_fichero(nombre, "CONTEXTO.md")


def leer_plan(nombre: str, con_claves: bool = False) -> str:
    """Returns the content of the project's `plan.md`.

    With `con_claves`, a JSON list of its tasks instead: line, state, text and
    the per-task keys (agente, modelo, peso, revisor, modelo_revisor), plus
    `errores` for invalid key values.
    """
    if not con_claves:
        return _leer_fichero(nombre, "plan.md")
    from .plan import Plan, validar_claves
    p = Plan(rutas.proyecto_archivo(_ruta_de(nombre), "plan.md"))
    texto = p.cargar()
    return json.dumps({"tareas": p.tareas, "errores": validar_claves(texto)},
                      ensure_ascii=False, indent=2)


def _run_sin_integrar(ruta, padre):
    """Newest run branch with work the parent branch lacks, or ""."""
    from . import loop_git
    if not padre or not loop_git._ok(ruta, "rev-parse", "--verify", "-q", padre):
        return ""
    _rc, out, _ = loop_git.run_git(ruta, "for-each-ref", "--format=%(refname:short)",
                                   "refs/heads/dedalo/")
    ramas = sorted((r.strip() for r in out.splitlines()
                    if loop_git._RAMA_RUN.match(r.strip())), reverse=True)
    for rama in ramas[:1]:  # only the newest run: older ones were superseded
        _rc, n, _ = loop_git.run_git(ruta, "rev-list", "--count", f"{padre}..{rama}")
        if n.strip().isdigit() and int(n.strip()) > 0:
            return rama
    return ""


def integrar_run(nombre: str) -> str:
    """Fast-forwards the project's parent branch (launch «padre») to the newest
    run branch that has work not yet in it.

    Refuses while the loop runs or with uncommitted changes. If the parent has
    moved on (no fast-forward) nothing is touched and it says so.
    """
    from . import loop_git
    ruta = _ruta_de(nombre)
    if _estado_loop(nombre)["corriendo"]:
        return json.dumps({"integrado": False, "motivo": "el loop está corriendo"},
                          ensure_ascii=False, indent=2)
    conf, _nav = loop_launch.config_de_proyecto(nombre)
    padre = (conf.get("padre") or "").strip()
    run = _run_sin_integrar(ruta, padre)
    if not run:
        return json.dumps({"integrado": False, "motivo": f"no hay trabajo de un run "
                           f"sin integrar en {padre or '(sin rama padre)'}"},
                          ensure_ascii=False, indent=2)
    if loop_git.cambios_pendientes(ruta):
        return json.dumps({"integrado": False, "motivo": "hay cambios sin commitear"},
                          ensure_ascii=False, indent=2)
    _rc, actual, _ = loop_git.run_git(ruta, "rev-parse", "--abbrev-ref", "HEAD")
    if loop_git.run_git(ruta, "checkout", "-q", padre)[0] != 0:
        return json.dumps({"integrado": False, "motivo": f"no se pudo cambiar a {padre}"},
                          ensure_ascii=False, indent=2)
    if loop_git.merge_ff(ruta, run) != 0:
        loop_git.run_git(ruta, "checkout", "-q", actual.strip())
        return json.dumps({"integrado": False, "motivo": f"{padre} avanzó por su cuenta: "
                           f"no hay fast-forward a {run}; intégralo a mano"},
                          ensure_ascii=False, indent=2)
    return json.dumps({"integrado": True, "rama": padre, "desde": run},
                      ensure_ascii=False, indent=2)


# progreso.log line markers per event type (first match wins).
EVENTOS = (
    ("bloqueo", ("tarea BLOQUEADA",)),
    ("pausa", ("PAUSA DEL PLAN",)),
    ("cuota", ("ESPERANDO CUOTA", "tokens/cuota agotados")),
    ("fin", ("== DEDALO FINALIZADO", "ABORTADO:")),
    ("commit", ("commit en dedalo/",)),
    ("fallo", ("GATE FALLÓ", "REVISOR FAIL", "AGENTE FALLÓ")),
)


def _clasificar(linea):
    for tipo, marcas in EVENTOS:
        if any(mk in linea for mk in marcas):
            return tipo
    return ""


def esperar_evento(nombre: str, tipos: list[str] | None = None, timeout: int = 300,
                   desde: int | None = None) -> str:
    """Waits for the loop's next event and returns it, without reading the log.

    `tipos`: any of commit, fallo, bloqueo, pausa, cuota, fin (default: all).
    `desde`: byte offset of progreso.log returned by a previous call (default:
    only events from now on). Returns {evento, linea, desde} or
    {evento: "timeout"}; if the loop stops without a matching line, "fin".
    """
    ruta = rutas.log(_ruta_de(nombre))
    tipos = set(tipos or [t for t, _m in EVENTOS])
    try:
        pos = os.path.getsize(ruta) if desde is None else int(desde)
    except OSError:
        pos = 0
    limite = time.time() + max(1, min(int(timeout), 3600))
    while True:
        try:
            with open(ruta, "rb") as f:
                f.seek(pos)
                datos = f.read()
        except OSError:
            datos = b""
        completo = datos[:datos.rfind(b"\n") + 1]
        for cruda in completo.splitlines(keepends=True):
            pos += len(cruda)
            linea = cruda.decode("utf-8", "replace").strip()
            tipo = _clasificar(linea)
            if tipo and tipo in tipos:
                return json.dumps({"evento": tipo, "linea": linea[:400], "desde": pos},
                                  ensure_ascii=False, indent=2)
        if not _estado_loop(nombre)["corriendo"] and "fin" in tipos:
            return json.dumps({"evento": "fin", "linea": "el loop no está corriendo",
                               "desde": pos}, ensure_ascii=False, indent=2)
        if time.time() >= limite:
            return json.dumps({"evento": "timeout", "desde": pos}, ensure_ascii=False, indent=2)
        time.sleep(2)


def resumen_proyecto(nombre: str) -> str:
    """The project in a few lines: loop state, current task, last failure and
    what it needs from the user. Start here instead of reading the log."""
    from .plan import Plan
    ruta = _ruta_de(nombre)
    est = _estado_loop(nombre)
    p = Plan(rutas.proyecto_archivo(ruta, "plan.md"))
    p.cargar()
    pend, hechas, bloq = p.conteo()
    texto = _leer_texto(rutas.log(ruta)) or ""
    run = texto[texto.rfind("== DEDALO INICIADO"):] if "== DEDALO INICIADO" in texto else ""
    ultima = lambda marca: next((li for li in reversed(run.splitlines()) if marca in li), "")  # noqa: E731
    actual = ultima("== Iteración")
    estado = ("corriendo" if est["corriendo"] else "parado")
    if est["corriendo"] and ultima("ESPERANDO CUOTA") and ultima("ESPERANDO CUOTA") == run.strip().splitlines()[-1]:
        estado = "esperando cuota"
    necesita = []
    if est.get("revision_pendiente"):
        necesita.append("aprobar o rechazar la revisión manual")
    if est.get("baseline", {}).get("estado") == "fallo":
        necesita.append("arreglar el baseline: " + est["baseline"].get("checks", ""))
    if bloq:
        necesita.append(f"{bloq} tarea(s) bloqueada(s)")
    lineas = [f"{nombre}: {estado}; plan {hechas} hechas, {pend} pendientes, {bloq} bloqueadas",
              "tarea: " + (actual.split("== Iteración", 1)[1].split("(rama")[0].strip(" :")
                           if actual else "—"),
              "último fallo: " + (ultima("BLOQUEADA") or ultima("ABORTADO") or ultima("FALLÓ")
                                  or "—")[22:][:200],
              "necesita: " + ("; ".join(necesita) or "nada")]
    return "\n".join(lineas)


def grafo(nombre: str) -> str:
    """Tasks with id, level (piso), state and what each needs (dependencies)."""
    from . import grafo as _grafo
    from .loop import claves_tarea
    ruta = _ruta_de(nombre)
    plan = rutas.proyecto_archivo(ruta, "plan.md")
    texto = _leer_texto(plan)
    v = _grafo.validar(texto)
    corriendo = _estado_loop(nombre)["corriendo"]
    carril_de = {c["tarea"]: c["carril"] for c in _en_curso(ruta, corriendo)}
    from .arbol import _conf_lanzamiento, agente_de
    conf = _conf_lanzamiento(ruta)
    abre = {}
    for t in v["tareas"]:
        for d in t["depende"]:
            abre.setdefault(d, []).append(t["id"])
    tareas = []
    for t in v["tareas"]:
        claves = claves_tarea(plan, t["titulo"]) if t["estado"] == "pendiente" else {}
        cli, modelo = agente_de({"peso": claves.get("peso", ""), "agente": claves.get("agente", ""),
                                 "modelo": claves.get("modelo", "")}, conf)
        tareas.append({"id": t["id"], "titulo": t["titulo"], "piso": v["pisos"].get(t["id"]),
                       "estado": t["estado"], "fase": t["fase"],
                       "necesita": sorted(v["necesita"].get(t["id"], ())),
                       "desbloquea": sorted(abre.get(t["id"], [])),
                       "peso": claves.get("peso", ""),
                       "agente": claves.get("agente") or claves.get("peso") or "",
                       # What will run it: its own keys, then «pesos», then the project.
                       "usara": ({"agente_cli": cli, "modelo": modelo}
                                 if t["estado"] == "pendiente" else None),
                       "carril": carril_de.get(t["titulo"])})
    return json.dumps({"errores": v["errores"],
                       "modo": "dependencias" if _grafo.con_dependencias(texto) else "en fila",
                       "tareas": tareas}, ensure_ascii=False, indent=2)


def instalar_skills(destino: str = "") -> str:
    """Copies Dédalo's four short skills (dedalo-piloto, dedalo-plan,
    dedalo-diagnostico, dedalo-reglas) to `destino` (default ~/.claude/skills).
    Optional; an existing skill of the user with the same name is never
    overwritten."""
    import shutil as _sh
    origen = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plantillas_data", "skills")
    destino = os.path.realpath(os.path.expanduser(destino or "~/.claude/skills"))
    casa = os.path.realpath(os.path.expanduser("~"))
    try:
        dentro = os.path.commonpath([destino, casa]) == casa
    except ValueError:  # another drive (Windows): certainly not inside the home
        dentro = False
    if not dentro:
        # An MCP client must not write anywhere on disk through this tool.
        return json.dumps({"copiadas": [], "motivo": "el destino debe estar dentro de tu carpeta "
                           "personal"}, ensure_ascii=False, indent=2)
    copiadas, existian = [], []
    for nombre in sorted(os.listdir(origen)):
        dst = os.path.join(destino, nombre)
        if os.path.exists(dst):
            existian.append(nombre)
            continue
        _sh.copytree(os.path.join(origen, nombre), dst)
        copiadas.append(nombre)
    return json.dumps({"destino": destino, "copiadas": copiadas, "ya_existian": existian},
                      ensure_ascii=False, indent=2)


def validar_plan(nombre: str) -> str:
    """Validates plan.md (duplicate ids, unknown dependencies, cycles, invalid
    task keys) and returns a dry run: pending tasks by level with their agent
    and a cost/time estimate from this project's metrics («sin datos» if none).
    """
    from .metricas import _leer_metrics_jsonl
    from .plan import ensayo
    ruta = _ruta_de(nombre)
    texto = _leer_texto(rutas.proyecto_archivo(ruta, "plan.md"))
    conf, _nav = loop_launch.config_de_proyecto(nombre)
    protegidos = conf.get("protegidos") or []
    if isinstance(protegidos, str):
        protegidos = protegidos.split(",")
    return json.dumps(ensayo(texto, _leer_metrics_jsonl(ruta), protegidos),
                      ensure_ascii=False, indent=2)


def deshacer_run(nombre: str, confirmar: bool = False) -> str:
    """Takes the parent branch back to how it was before the last integrated
    run, without needing git. Without `confirmar` it only shows what would go
    away; with it, it keeps everything in a backup branch dedalo/deshecho/<run>
    first (so it can be recovered) and then moves the branch back.

    Refuses while the loop runs, with uncommitted changes, or when there is no
    integrated run on the parent branch.
    """
    import re as _re

    from . import loop_git
    ruta = _ruta_de(nombre)
    if _estado_loop(nombre)["corriendo"]:
        return json.dumps({"deshecho": False, "motivo": "el loop está corriendo"},
                          ensure_ascii=False, indent=2)
    if loop_git.cambios_pendientes(ruta):
        return json.dumps({"deshecho": False, "motivo": "hay cambios sin commitear: haz "
                           "commit o guárdalos antes de deshacer"}, ensure_ascii=False, indent=2)
    conf, _nav = loop_launch.config_de_proyecto(nombre)
    rama = (conf.get("trabajo") or conf.get("padre") or "").strip()
    _rc, log, _ = loop_git.run_git(ruta, "log", "--first-parent", "--format=%H %P\t%s",
                                   "-n", "200", rama)
    for linea in log.splitlines():
        cabeza, _t, asunto = linea.partition("\t")
        m = _re.match(r"dedalo: integrar (dedalo/\S+)", asunto)
        if m:
            commit, *padres = cabeza.split()
            antes, run = padres[0], m.group(1)
            break
    else:
        return json.dumps({"deshecho": False, "motivo": f"no hay ningún run integrado en "
                           f"{rama or '(sin rama)'}"}, ensure_ascii=False, indent=2)
    _rc, quitar, _ = loop_git.run_git(ruta, "log", "--format=%h %s", f"{antes}..{rama}")
    vista = {"rama": rama, "run": run, "volver_a": antes[:10],
             "commits_que_se_quitan": quitar.splitlines()[:60]}
    if not confirmar:
        return json.dumps({"deshecho": False, "vista_previa": vista,
                           "nota": "llama de nuevo con confirmar=true para deshacerlo"},
                          ensure_ascii=False, indent=2)
    respaldo = "dedalo/deshecho/" + run.split("/", 1)[1]
    if loop_git.run_git(ruta, "branch", "-f", respaldo, rama)[0] != 0:
        return json.dumps({"deshecho": False, "motivo": "no se pudo crear la rama de respaldo"},
                          ensure_ascii=False, indent=2)
    _rc, actual, _ = loop_git.run_git(ruta, "rev-parse", "--abbrev-ref", "HEAD")
    if actual.strip() == rama:
        rc = loop_git.run_git(ruta, "reset", "-q", "--hard", antes)[0]
    else:
        rc = loop_git.run_git(ruta, "branch", "-f", rama, antes)[0]
    if rc != 0:
        return json.dumps({"deshecho": False, "motivo": "git no pudo mover la rama",
                           "respaldo": respaldo}, ensure_ascii=False, indent=2)
    return json.dumps({"deshecho": True, **vista, "respaldo": respaldo,
                       "recuperar": f"git merge --ff-only {respaldo} (en {rama})"},
                      ensure_ascii=False, indent=2)


def tareas_en_curso(nombre: str) -> str:
    """Tasks being worked on now: lane, iteration, task title and branch."""
    ruta = _ruta_de(nombre)
    corriendo = _estado_loop(nombre)["corriendo"]
    return json.dumps({"nombre": nombre, "corriendo": corriendo,
                       "tareas": _en_curso(ruta, corriendo)}, ensure_ascii=False, indent=2)


def registro_cambios(nombre: str, ultimos: int = 10) -> str:
    """Change report of the latest integrated tasks (parallel mode): files with
    +/- lines, what each task did and files outside its `zona:`."""
    ruta = rutas.estado(_ruta_de(nombre), "registro_cambios.jsonl")
    lineas = (_leer_texto(ruta) or "").splitlines()
    datos = []
    for linea in lineas[-max(1, min(ultimos, 100)):]:
        try:
            datos.append(json.loads(linea))
        except ValueError:
            continue
    return json.dumps({"cambios": datos}, ensure_ascii=False, indent=2)


def cambios(nombre: str, accion: str = "listar", id: str = "", texto: str = "") -> str:
    """Changes by delta (cambios/<id>/cambio.md against ESPEC.md), for
    existing projects. accion: listar | nuevo (with `texto`: the whole
    cambio.md, or empty for the template) | ver | validar | aplicar (its tasks
    go into plan.md as their own phase, queued if the loop runs) | archivar
    (merge the delta into ESPEC.md once its tasks are done)."""
    from . import cambios as _c
    ruta = _ruta_de(nombre)
    try:
        if accion == "listar":
            return json.dumps({"cambios": _c.listar(ruta)}, ensure_ascii=False, indent=2)
        if accion == "nuevo":
            destino = _c.nuevo(ruta, id)
            if texto.strip():
                with open(destino, "w", encoding="utf-8") as f:
                    f.write(texto.rstrip("\n") + "\n")
            return json.dumps({"creado": os.path.relpath(destino, ruta),
                               "errores": _c.validar(ruta, id)}, ensure_ascii=False, indent=2)
        if accion == "ver":
            return _leer_texto(_c.ruta_cambio(ruta, id)) or json.dumps({"error": "no existe"})
        if accion == "validar":
            errores = _c.validar(ruta, id)
            return json.dumps({"valido": not errores, "errores": errores}, ensure_ascii=False,
                              indent=2)
        if accion == "aplicar":
            if _estado_loop(nombre)["corriendo"]:
                errores = _c.validar(ruta, id)
                if errores:
                    return json.dumps({"aplicado": False, "errores": errores},
                                      ensure_ascii=False, indent=2)
                c = _c.leer(_leer_texto(_c.ruta_cambio(ruta, id)))
                titulo = c["titulo"].split("—", 1)[-1].strip()
                return agregar_tareas(nombre, _c.cabecera_fase(id, titulo) + "\n" + c["tareas"])
            n = _c.aplicar(ruta, id)
            return json.dumps({"aplicado": True, "tareas": n}, ensure_ascii=False, indent=2)
        if accion == "archivar":
            destino = _c.archivar(ruta, id)
            return json.dumps({"archivado": os.path.relpath(destino, ruta)}, ensure_ascii=False,
                              indent=2)
    except ValueError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False, indent=2)
    return json.dumps({"error": "accion: listar | nuevo | ver | validar | aplicar | archivar"},
                      ensure_ascii=False, indent=2)


def guia_completa() -> str:
    from .ayuda import texto_guia
    return texto_guia("es")


def guia(tema: str = "", idioma: str = "es") -> str:
    """Dédalo's step-by-step guide for people (how to go from an idea to a
    project): without `tema` the index; with a section number or words of
    its title, that section. Read it to explain Dédalo to someone."""
    from .ayuda import seccion
    return seccion(tema, "es" if str(idioma).lower().startswith("es") else "en")


def continuar_fase(nombre: str) -> str:
    """Goes on after a phase pause: relaunches the loop with the same settings.

    Only when the latest run stopped at the end of a phase (`| pausa` in the
    phase header or the option pausa_por_fase) and no loop is running; do the
    phase's manual checks (estado_loop → pausa_fase) first.
    """
    ruta = _ruta_de(nombre)
    estado = _estado_loop(nombre)
    if estado["corriendo"]:
        return json.dumps({"continuado": False, "motivo": "el loop ya está corriendo"},
                          ensure_ascii=False, indent=2)
    pausa = _espera_y_pausa(ruta, False)["pausa_fase"]
    if not pausa:
        return json.dumps({"continuado": False, "motivo": "el último run no paró por fase; "
                           "usa iniciar_loop"}, ensure_ascii=False, indent=2)
    lanzado = json.loads(iniciar_loop(nombre))
    return json.dumps({"continuado": "pid" in lanzado, "fase_anterior": pausa["fase"],
                       **lanzado}, ensure_ascii=False, indent=2)


def ensayo(nombre: str) -> str:
    """Dry run of the plan, without running anything: order by levels, agent,
    model and gate of each task, and an estimate of cost and time from the
    project's metrics history («sin datos» when there is none)."""
    from .metricas import _leer_metrics_jsonl
    from .plan import ensayo as _ensayo
    ruta = _ruta_de(nombre)
    texto = _leer_texto(rutas.proyecto_archivo(ruta, "plan.md")) or ""
    return json.dumps(_ensayo(texto, _leer_metrics_jsonl(ruta)), ensure_ascii=False, indent=2)


def tareas_propuestas(nombre: str, accion: str = "listar",
                      numeros: list[int] | None = None) -> str:
    """Tasks an agent proposed while working (launch option
    propuestas_con_aprobacion): accion «listar», «aprobar» (they go into the
    plan, queued if the loop runs) or «descartar», with `numeros` from the list.
    """
    from .loop import guardar_propuestas, leer_propuestas
    ruta = _ruta_de(nombre)
    propuestas = leer_propuestas(ruta)
    if accion == "listar":
        return json.dumps({"propuestas": [{k: p.get(k) for k in ("n", "titulo", "propuesta_por",
                                                                  "fecha")} for p in propuestas]},
                          ensure_ascii=False, indent=2)
    if accion not in ("aprobar", "descartar") or not numeros:
        return json.dumps({"error": "accion: listar | aprobar | descartar, con numeros"},
                          ensure_ascii=False, indent=2)
    elegidas = [p for p in propuestas if p.get("n") in set(numeros)]
    if not elegidas:
        return json.dumps({"error": "ningún número coincide; mira tareas_propuestas(nombre)"},
                          ensure_ascii=False, indent=2)
    resultado = {}
    if accion == "aprobar":
        resultado = json.loads(añadir_tareas(nombre, "\n".join(p["bloque"] for p in elegidas)))
        if not resultado.get("añadidas"):
            return json.dumps({"aprobadas": 0, **resultado}, ensure_ascii=False, indent=2)
    guardar_propuestas(ruta, [p for p in propuestas if p not in elegidas])
    clave = "aprobadas" if accion == "aprobar" else "descartadas"
    return json.dumps({clave: [p["titulo"] for p in elegidas], **resultado},
                      ensure_ascii=False, indent=2)


def pista_tarea(nombre: str, tarea: str, texto: str) -> str:
    """Leaves a hint for the next attempt of a task (e.g. a blocked one you will
    retry): it is added to the agent's prompt once and then discarded.

    `tarea`: the task's text as in plan.md (without «- [ ] »), or its line
    number. To retry a blocked task, also turn its «- [B]» back into «- [ ]».
    """
    from .loop import PISTAS, _clave_pista
    from .plan import Plan
    ruta = _ruta_de(nombre)
    if not rutas.es_nuevo(ruta):
        return json.dumps({"guardada": False, "motivo": "proyecto sin carpeta .dedalo"},
                          ensure_ascii=False, indent=2)
    texto = (texto or "").strip()
    if not texto or len(texto) > 2000:
        return json.dumps({"guardada": False, "motivo": "pista vacía o de más de 2000 "
                           "caracteres"}, ensure_ascii=False, indent=2)
    p = Plan(rutas.proyecto_archivo(ruta, "plan.md"))
    p.cargar()
    elegida = next((t for t in p.tareas if str(t["linea"]) == str(tarea).strip()
                    or _clave_pista(t["texto"]) == _clave_pista(tarea)), None)
    if elegida is None:
        return json.dumps({"guardada": False, "motivo": "no encuentro esa tarea en plan.md"},
                          ensure_ascii=False, indent=2)
    archivo = rutas.estado(ruta, PISTAS)
    try:
        with open(archivo, encoding="utf-8") as f:
            pistas = json.load(f)
    except (OSError, ValueError):
        pistas = {}
    pistas[_clave_pista(elegida["texto"])] = texto
    os.makedirs(os.path.dirname(archivo), exist_ok=True)
    with open(archivo, "w", encoding="utf-8") as f:
        json.dump(pistas, f, ensure_ascii=False, indent=2)
    return json.dumps({"guardada": True, "tarea": elegida["texto"],
                       "estado": elegida["estado"]}, ensure_ascii=False, indent=2)


def limpiar(nombre: str, descartar: list[str] | None = None) -> str:
    """Deletes the project's dedalo/* branches whose work is already in the
    launch's parent branch, and lists the kept work of blocked tasks
    (dedalo/bloqueadas/*). `descartar`: blocked branches to delete for good.
    """
    from . import loop_git
    ruta = _ruta_de(nombre)
    if _estado_loop(nombre)["corriendo"]:
        return json.dumps({"limpiado": False, "motivo": "el loop está corriendo"},
                          ensure_ascii=False, indent=2)
    padre = (loop_launch.config_de_proyecto(nombre)[0].get("padre") or "").strip()
    borradas = loop_git.limpiar_ramas(ruta, padre)
    bloqueadas = loop_git.ramas_bloqueadas(ruta)
    descartadas = []
    for rama in descartar or []:
        if rama in bloqueadas and loop_git.run_git(ruta, "branch", "-q", "-D", rama)[0] == 0:
            descartadas.append(rama)
    return json.dumps({"limpiado": True, "borradas": len(borradas),
                       "descartadas": descartadas,
                       "bloqueadas": [b for b in bloqueadas if b not in descartadas]},
                      ensure_ascii=False, indent=2)


AGENTES_CLI = ("auto", "claude", "codex", "opencode")


def configurar_lanzamiento(nombre: str, iteraciones: int | None = None,
                           agente_cli: str | None = None, agente: str | None = None,
                           revisor_cli: str | None = None, revisor: str | None = None,
                           costo_max: float | None = None, hasta: str | None = None,
                           dual: bool | None = None,
                           reanudar_tras_cuota: bool | None = None,
                           pausa_por_fase: bool | None = None,
                           revisor_estricto: bool | None = None,
                           capturas_cmd: str | None = None,
                           respaldo: list[dict] | None = None,
                           pesos: dict | None = None,
                           revision_cruzada: bool | None = None,
                           trabajo_aislado: bool | None = None,
                           costo_iter: float | None = None,
                           modelo_juez: str | None = None,
                           padre: str | None = None,
                           trabajo: str | None = None,
                           pausar_si_crece: bool | None = None,
                           razonamiento: dict | None = None,
                           propuestas_con_aprobacion: bool | None = None,
                           revision_manual: bool | None = None,
                           red_agente: bool | None = None,
                           aislar: bool | None = None,
                           max_agentes: int | None = None,
                           compilacion: str | None = None,
                           modelo_escalado: str | None = None) -> str:
    """Validates and saves the project's launch settings (what the GUI's Run
    panel shows), so nobody has to edit proyectos.json by hand.

    Only the given fields change. iteraciones 0 = automatic (pending + 30 %).
    agente_cli / revisor_cli: auto, claude, codex or opencode; agente / revisor
    are models («anthropic/sonnet», empty = the CLI's default). hasta is HH:MM
    or empty (no limit).

    Options that LOWER safety are GUI-only on purpose, so an MCP client
    cannot lift its own limits: push, sin_sandbox_codex, comandos_extra and
    protegidos are not accepted here; revision_manual and aislar can only be
    turned on and red_agente only off (red_permitida and aislar_o_seguir are
    GUI-only too).
    """
    _ruta_de(nombre)
    cambios, errores = {}, []
    if costo_iter is not None:
        if costo_iter < 0:
            errores.append("costo_iter: 0 (sin límite) o más")
        else:
            cambios["costo_iter"] = float(costo_iter)
    if modelo_juez is not None:
        if len(modelo_juez) > 120 or any(c.isspace() for c in modelo_juez):
            errores.append("modelo_juez: modelo sin espacios")
        else:
            cambios["modelo_juez"] = modelo_juez
    import re as _re_rama
    for clave, valor in (("padre", padre), ("trabajo", trabajo)):
        if valor is not None:
            if valor and not _re_rama.fullmatch(r"[\w./-]{1,100}", valor) or valor.startswith("-"):
                errores.append(f"{clave}: nombre de rama git válido o vacío")
            else:
                cambios[clave] = valor
    if razonamiento is not None:
        niveles = ("", "minimal", "low", "medium", "high", "xhigh")
        for rol, nivel in (razonamiento.items() if isinstance(razonamiento, dict) else [(None, None)]):
            if rol not in ("tarea", "revisor", "juez") or str(nivel or "").lower() not in niveles:
                errores.append("razonamiento: {tarea|revisor|juez: minimal|low|medium|high|xhigh}")
                break
            cambios["razonamiento_" + rol] = str(nivel or "").lower()
    if revision_manual is not None:
        if revision_manual:
            cambios["revision_manual"] = True
        else:
            errores.append("revision_manual: solo se puede activar por MCP; apagarla es desde la GUI")
    if max_agentes is not None:
        if not isinstance(max_agentes, int) or not 1 <= max_agentes <= 8:
            errores.append("max_agentes: entero de 1 (en fila) a 8 (experimental)")
        else:
            cambios["max_agentes"] = max_agentes
    if modelo_escalado is not None:
        if len(modelo_escalado) > 120 or any(c.isspace() for c in modelo_escalado):
            errores.append("modelo_escalado: modelo sin espacios o vacío")
        else:
            cambios["modelo_escalado"] = modelo_escalado
    if compilacion is not None:
        if compilacion not in ("compartida", "propia"):
            errores.append("compilacion: compartida | propia")
        else:
            cambios["compilacion"] = compilacion
    if aislar is not None:
        if aislar:
            cambios["aislar"] = True
        else:
            errores.append("aislar: solo se puede activar por MCP; quitarlo es desde la GUI")
    if red_agente is not None:
        if not red_agente:
            cambios["red_agente"] = False
        else:
            errores.append("red_agente: solo se puede apagar por MCP; activarla es desde la GUI")
    if iteraciones is not None:
        if not isinstance(iteraciones, int) or iteraciones < 0 or iteraciones > 1000:
            errores.append("iteraciones: entero entre 0 (automático) y 1000")
        else:
            cambios["iteraciones"] = iteraciones
    for clave, valor in (("agente_cli", agente_cli), ("revisor_cli", revisor_cli)):
        if valor is not None:
            if valor not in AGENTES_CLI:
                errores.append(f"{clave}: uno de {', '.join(AGENTES_CLI)}")
            else:
                cambios[clave] = valor
    for clave, valor in (("agente", agente), ("revisor", revisor)):
        if valor is not None:
            if len(valor) > 120 or any(c.isspace() for c in valor):
                errores.append(f"{clave}: modelo sin espacios (p. ej. anthropic/sonnet)")
            else:
                cambios[clave] = valor
    if costo_max is not None:
        if costo_max < 0:
            errores.append("costo_max: 0 (sin límite) o más")
        else:
            cambios["costo_max"] = float(costo_max)
    if hasta is not None:
        import re as _re
        if hasta and not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hasta):
            errores.append("hasta: HH:MM o vacío")
        else:
            cambios["hasta"] = hasta
    for clave, valor in (("dual", dual), ("reanudar_tras_cuota", reanudar_tras_cuota),
                         ("pausa_por_fase", pausa_por_fase),
                         ("revisor_estricto", revisor_estricto),
                         ("revision_cruzada", revision_cruzada),
                         ("trabajo_aislado", trabajo_aislado),
                         ("pausar_si_crece", pausar_si_crece),
                         ("propuestas_con_aprobacion", propuestas_con_aprobacion)):
        if valor is not None:
            cambios[clave] = bool(valor)
    if respaldo is not None:
        validos = []
        for e in respaldo if isinstance(respaldo, list) else [None]:
            if (not isinstance(e, dict) or e.get("agente_cli") not in AGENTES_CLI[1:]
                    or any(c.isspace() for c in str(e.get("agente") or ""))):
                errores.append("respaldo: lista de {agente_cli: claude|codex|opencode, "
                               "agente: modelo opcional}")
                break
            validos.append({"agente_cli": e["agente_cli"], "agente": str(e.get("agente") or "")})
        else:
            cambios["respaldo"] = validos
    if pesos is not None:
        if (not isinstance(pesos, dict) or any(
                k not in ("ligero", "normal", "pesado") or not isinstance(v, dict)
                or v.get("agente_cli") not in AGENTES_CLI[1:] for k, v in pesos.items())):
            errores.append("pesos: {ligero|normal|pesado: {agente_cli, agente}}")
        else:
            cambios["pesos"] = {k: {"agente_cli": v["agente_cli"],
                                    "agente": str(v.get("agente") or "")}
                                for k, v in pesos.items()}
    if capturas_cmd is not None:
        if len(capturas_cmd) > 500 or "\n" in capturas_cmd:
            errores.append("capturas_cmd: una línea de comando (máx. 500 caracteres)")
        else:
            cambios["capturas_cmd"] = capturas_cmd.strip()
    if errores:
        return json.dumps({"guardado": False, "errores": errores}, ensure_ascii=False, indent=2)
    config = dict(proyectos.leer_config_proyecto(nombre))
    lanz = dict(config.get("lanzamiento") or {})
    lanz.update(cambios)
    config["lanzamiento"] = lanz
    proyectos.guardar_config_proyecto(proyectos.cargar(), nombre, config)
    return json.dumps({"guardado": True, "cambios": cambios,
                       "nota": "se aplica en el próximo iniciar_loop"},
                      ensure_ascii=False, indent=2)


_CAMBIOS_TAREA = ("titulo", "estado", "peso", "agente", "modelo", "revisor", "modelo_revisor",
                  "gate", "gate+", "depende", "zona", "criterio")


def editar_tarea(nombre: str, tarea: str, cambios: dict) -> str:
    """Edits one task of plan.md, like the task editor of the GUI.

    `tarea`: its title, id or line number. `cambios`: any of titulo, estado
    (pendiente | manual | bloqueada; «hecha» only through the gate), peso
    (ligero|normal|pesado), agente, modelo, revisor, modelo_revisor, gate,
    gate+, depende (list or comma text of ids), zona, criterio; "" removes a
    key. Refused if it would create a cycle or touches the task the loop is
    working on now. Only that task's lines change.
    """
    from . import editor_tarea as ed
    from . import grafo as _grafo
    ruta = _ruta_de(nombre)
    plan = rutas.proyecto_archivo(ruta, "plan.md")
    texto = _leer_texto(plan)
    v = _grafo.validar(texto)
    elegida = next((x for x in v["tareas"] if str(tarea).strip() in
                    (x["titulo"], x["id"], str(x["linea"]))), None)
    if elegida is None:
        return json.dumps({"editada": False, "motivo": f"no hay una tarea «{tarea}» en plan.md"},
                          ensure_ascii=False, indent=2)
    cambios = dict(cambios or {})
    desconocidas = sorted(set(cambios) - set(_CAMBIOS_TAREA))
    if desconocidas:
        return json.dumps({"editada": False, "motivo": "claves no admitidas: "
                           + ", ".join(desconocidas), "admitidas": list(_CAMBIOS_TAREA)},
                          ensure_ascii=False, indent=2)
    marcas = {"pendiente": " ", "manual": "M", "bloqueada": "B"}
    if "estado" in cambios:
        if cambios["estado"] not in marcas:
            return json.dumps({"editada": False, "motivo": "estado: pendiente, manual o "
                               "bloqueada (una tarea solo pasa a hecha con el gate)"},
                              ensure_ascii=False, indent=2)
        cambios["marca"] = marcas[cambios.pop("estado")]
    if cambios.get("peso") and cambios["peso"] not in ("ligero", "normal", "pesado"):
        return json.dumps({"editada": False, "motivo": "peso: ligero, normal o pesado"},
                          ensure_ascii=False, indent=2)
    if isinstance(cambios.get("depende"), list):
        cambios["depende"] = ", ".join(str(d).strip() for d in cambios["depende"] if str(d).strip())
    if any(c["tarea"] == elegida["titulo"]
           for c in _en_curso(ruta, _estado_loop(nombre)["corriendo"])):
        return json.dumps({"editada": False, "motivo": "el loop está haciendo esta tarea ahora; "
                           "usa pista_tarea o espera a que termine"}, ensure_ascii=False, indent=2)
    usados = {d for x in v["tareas"] for d in x["depende"]}
    nuevo = ed.aplicar(texto, elegida["linea"], cambios, ids_anteriores=usados)
    errores = _grafo.validar(nuevo)["errores"]
    if errores:
        return json.dumps({"editada": False, "motivo": "; ".join(errores[:3])},
                          ensure_ascii=False, indent=2)
    with open(plan, "w", encoding="utf-8") as f:
        f.write(nuevo)
    return json.dumps({"editada": True, "tarea": elegida["titulo"], "linea": elegida["linea"],
                       "cambios": sorted(cambios), "nota": "plan.md cambiado (sin commit); un "
                       "loop en marcha lo usa desde su siguiente tarea"},
                      ensure_ascii=False, indent=2)


def agregar_tareas(nombre: str, tareas: str) -> str:
    """Adds tasks (`- [ ] …` lines with their `criterio:`) to the end of plan.md.

    Safe while the loop runs: the tasks are queued and the engine appends them
    at the start of its next iteration, on the branch it is working on, and
    commits them. With the loop stopped they go straight into plan.md.
    """
    ruta = _ruta_de(nombre)
    texto = (tareas or "").strip("\n")
    nuevas = [li for li in texto.splitlines() if li.startswith("- [ ] ")]
    if not nuevas or any(li.startswith(("- [x] ", "- [B] ")) for li in texto.splitlines()):
        return json.dumps({"añadidas": 0, "motivo": "pasa tareas pendientes "
                           "(líneas «- [ ] …»), sin tareas hechas ni bloqueadas"},
                          ensure_ascii=False, indent=2)
    if _estado_loop(nombre)["corriendo"] and rutas.es_nuevo(ruta):
        from .loop import TAREAS_NUEVAS
        cola = rutas.estado(ruta, TAREAS_NUEVAS)
        os.makedirs(os.path.dirname(cola), exist_ok=True)
        with open(cola, "a", encoding="utf-8") as f:
            f.write(texto + "\n")
        return json.dumps({"añadidas": len(nuevas), "en_cola": True,
                           "nota": "el loop las incorpora al empezar la siguiente iteración"},
                          ensure_ascii=False, indent=2)
    if _estado_loop(nombre)["corriendo"]:
        return json.dumps({"añadidas": 0, "motivo": "proyecto sin carpeta .dedalo: "
                           "detén el loop antes de añadir tareas"},
                          ensure_ascii=False, indent=2)
    plan = rutas.proyecto_archivo(ruta, "plan.md")
    with open(plan, encoding="utf-8") as f:
        actual = f.read()
    with open(plan, "w", encoding="utf-8") as f:
        f.write(actual.rstrip("\n") + "\n" + texto + "\n")
    return json.dumps({"añadidas": len(nuevas), "en_cola": False,
                       "nota": "añadidas a plan.md (sin commit)"},
                      ensure_ascii=False, indent=2)



# Old Python name (tests, internal callers). MCP tool names must be ASCII
# (SEP-986), so the tool is published as `agregar_tareas`.
añadir_tareas = agregar_tareas

def leer_lecciones(nombre: str) -> str:
    """Returns the content of the project's `lecciones.md`."""
    return _leer_fichero(nombre, "lecciones.md")


def leer_recurso(nombre: str, fichero: str) -> str:
    """Content of an allowed project file (read via resource)."""
    if fichero not in FICHEROS_RECURSO:
        raise ValueError(f"fichero no permitido: {fichero!r}")
    return _leer_fichero(nombre, fichero)


def manual() -> str:
    """Dédalo manual: what the program is and how to use it (resource dedalo://manual)."""
    return MANUAL


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

def _registrar(server):
    for fn in (listar_proyectos, estado_proyecto, leer_fichero, leer_plan, agregar_tareas,
               editar_tarea,
               configurar_lanzamiento, integrar_run, esperar_evento, limpiar,
               pista_tarea, deshacer_run, validar_plan, resumen_proyecto, grafo,
               tareas_en_curso, continuar_fase, ensayo, tareas_propuestas,
               registro_cambios, guia, cambios,
               instalar_skills,
               leer_lecciones, leer_contexto, leer_incidencias, resumen_metricas,
               cola_log, estado_agentes, listar_modelos, listar_plantillas,
               instalar_proyecto, confiar_gate, correr_gate, iniciar_loop, estado_loop,
               detener_loop,
               resolver_revision):
        server.tool()(fn)
    server.resource("dedalo://{nombre}/{fichero}",
                    name="fichero_proyecto",
                    description="Lee un fichero permitido del proyecto",
                    mime_type="text/markdown")(leer_recurso)
    server.resource("dedalo://guia",
                    name="guia",
                    title="Guía de Dédalo",
                    description="Cómo pasar de una idea a un proyecto hecho con Dédalo",
                    mime_type="text/markdown")(lambda: guia_completa())
    server.resource("dedalo://manual",
                    name="manual",
                    title="Manual de Dédalo",
                    description="Qué es Dédalo y cómo usarlo",
                    mime_type="text/markdown")(manual)
    return server


_MCPSERVER = None


def servidor():
    """The MCPServer with the tools and resources registered (singleton)."""
    global _MCPSERVER
    if _MCPSERVER is None:
        from mcp.server.mcpserver import MCPServer
        _MCPSERVER = _registrar(MCPServer("dedalo", instructions=MANUAL))
    return _MCPSERVER


def main():
    """Starts the MCP server over stdio."""
    servidor().run(transport="stdio")


if __name__ == "__main__":
    main()
