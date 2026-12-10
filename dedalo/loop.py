#!/usr/bin/env python3
"""Dedalo loop engine in Python (port of dedalo.sh, W2 F3).

Replaces the bash script while keeping the SAME log contract (the GUI parses
it with metricas.py regexes) and the same observable behavior. The gate runs as
a portable Python subprocess (dedalo.gate): it runs .py checks and delegates
.sh checks to bash if available (so on Unix the usual behavior is preserved and
on Windows it works without Git Bash). gate.sh and gate_checks/ remain framework
code.

Usage (direct and from the GUI; current directory = project):
    python -m dedalo.loop [plan.md] [--hasta HH:MM] [--push]
                                  [--padre rama] [--trabajo rama]

No PySide dependencies (no loop_* imports Qt): the engine runs even on Windows
with the same Python that packages the GUI, without Git Bash.
"""

import datetime
import filecmp
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zoneinfo

from . import (
    codex_cli,
    consentimiento,
    despierto,
    escenarios,
    estado_loop,
    grafo,
    loop_agentes,
    loop_git,
    loop_launch,
    loop_proceso,
    loops_estado,
    mapeo,
    net,
    notificaciones,
    rutas,
)
from .gate import argv_gate
from .loop_agentes import (
    OPENCODE_AGENTE_LECTURA,
    agente_ok,
    bash_permitidos,
    cli_agente,
    detectar_agente,
    elegir_revisor,
    entorno_opencode,
)
from .loop_args import parse_args
from .loop_git import (
    borrar_rama,
    cambios_entre,
    checkout,
    commit_tarea,
    merge_ff,
    preparar_ramas,
    rama_existe,
    registrar_leccion,
    revertir,
    run_git,
    snapshot,
)
from .loop_proceso import limpiar_sesiones, matar_grupo, run_con_timeout
from .loop_util import ahora_ms, hora_limite, incidencia, logx, suma_coste
from .plan import Plan, avisos_intocables

GATE_TIMEOUT = 43200  # 12 h: the bash gate has no cap of its own (like the script)
HIJO = {"proc": None}  # current agent/gate process (the signals kill it)
_RECHAZO_MOTIVO = {"txt": ""}  # global variable in the style of the script's ${RECHAZO_MOTIVO}


def con_venv_del_proyecto(environ, proyecto):
    """Environment with the project's virtualenv first in PATH, if it has one.

    The gate templates and Claude's Bash allowlist call `pytest`, `ruff` or
    `python` by name: without this they ran the system ones, which lack the
    project's dependencies (a PySide/customtkinter app failed to import).
    `.venv` and `venv` are looked for, `bin/` on POSIX and `Scripts\\` on Windows.
    """
    sub = "Scripts" if os.name == "nt" else "bin"
    for nombre in (".venv", "venv"):
        carpeta = os.path.join(proyecto, nombre, sub)
        if os.path.isdir(carpeta):
            env = dict(environ)
            # Always first: the launch prepends the agents' folders (e.g.
            # ~/.local/bin, which may hold a system pytest), so a venv already
            # in PATH but behind them must still be moved to the front.
            resto = [d for d in env.get("PATH", "").split(os.pathsep) if d and d != carpeta]
            env["PATH"] = os.pathsep.join([carpeta] + resto)
            env["VIRTUAL_ENV"] = os.path.dirname(carpeta)
            return env
    return environ

def iteraciones_auto(pendientes):
    """Default iteration cap: pending tasks + 30 % (at least +3) for retries."""
    return pendientes + max(3, -(-pendientes * 3 // 10))


def iteraciones_para(valor, plan_md):
    """MAX_ITER as given, or automatic (0 / empty / "auto") from plan.md.

    A fixed 40 either cut a 60-task plan short or let a 5-task one spin; the
    cap now follows the plan, and a number set by hand still wins.
    """
    try:
        n = int(str(valor).strip() or 0)
    except ValueError:
        n = 0
    if n > 0:
        return n
    try:
        from .plan import Plan
        plan = Plan(plan_md)
        plan.cargar()
        pendientes = plan.conteo()[0]
    except Exception:  # noqa: BLE001 - a bad plan is reported later by the loop
        pendientes = 0
    return iteraciones_auto(pendientes)


PREFIJO_UI = "UI:"
TIMEOUT_CAPTURAS = 180


def capturas_ui(cfg, iteracion, tarea, correr=subprocess.run):
    """PNG screenshots for the reviewer of a «UI:» task (opt-in).

    Visible defects (duplicated or untranslated texts, cut labels, shifting
    bars) passed the gate and the reviewer, who only saw the diff. With the
    project option capturas_cmd, that command (Xvfb, Playwright… the project's
    choice) is run with CAPTURAS_DIR set; the PNGs it leaves there go to the
    reviewer. A failing command only logs a warning.
    """
    cmd = (getattr(cfg, "capturas_cmd", "") or "").strip()
    if not cmd or not (tarea or "").strip().upper().startswith(PREFIJO_UI):
        return []
    destino = rutas.estado(cfg.proyecto, f"capturas_iter_{iteracion}")
    try:
        shutil.rmtree(destino, ignore_errors=True)
        os.makedirs(destino, exist_ok=True)
        env = dict(cfg.environ, CAPTURAS_DIR=destino)
        p = correr(shlex.split(cmd), cwd=cfg.proyecto, env=env, capture_output=True,
                   text=True, timeout=TIMEOUT_CAPTURAS)
        if p.returncode != 0:
            logx(cfg.log, f"AVISO: capturas_cmd salió con rc={p.returncode}; el "
                          "revisor sigue sin capturas")
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        logx(cfg.log, f"AVISO: no se pudieron hacer las capturas ({e})")
        return []
    capturas = sorted(os.path.join(destino, f) for f in os.listdir(destino)
                      if f.lower().endswith(".png"))[:8]
    if capturas:
        logx(cfg.log, f"CAPTURAS para el revisor: {len(capturas)} en {destino}")
    return capturas


PATH_BASELINE = "path_baseline.txt"












def path_del_baseline(environ, proyecto):
    """`environ` with the PATH of the last green baseline first.

    The same loop launched from another session (MCP, GUI, a terminal) got a
    different PATH: on ARGUS (2026-11-28) one launch found a node without
    TypeScript support and the baseline failed. The PATH that passed is kept
    in the project's state and its directories go first; the caller's extra
    ones stay after them.
    """
    try:
        with open(rutas.estado(proyecto, PATH_BASELINE), encoding="utf-8") as f:
            guardado = f.read().strip()
    except OSError:
        return environ
    if not guardado:
        return environ
    antes = [d for d in guardado.split(os.pathsep) if d and os.path.isdir(d)]
    actual = [d for d in environ.get("PATH", "").split(os.pathsep) if d]
    environ = dict(environ)
    environ["PATH"] = os.pathsep.join(antes + [d for d in actual if d not in antes])
    return environ


def guardar_path_del_baseline(cfg):
    # Only in the .dedalo/estado layout: in legacy projects the state files
    # live in the repo root and an untracked file would dirty the tree.
    if not rutas.es_nuevo(cfg.proyecto):
        return
    try:
        with open(rutas.estado(cfg.proyecto, PATH_BASELINE), "w", encoding="utf-8") as f:
            f.write(cfg.environ.get("PATH", ""))
    except OSError:
        pass


class Config:
    """Configuration of the run read from the environment (same defaults as the
    script). Instantiated in main() and passed to all functions."""

    def __init__(self, args, environ=None, proyecto=None):
        env = environ if environ is not None else os.environ
        self.proyecto = str(proyecto) if proyecto else os.getcwd()
        self.environ = dict(path_del_baseline(
            con_venv_del_proyecto(env, self.proyecto), self.proyecto))
        # Agents, judge and gate must not leave __pycache__ in gate_checks/
        # (it used to invalidate the user's gate consent).
        self.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        self.plan_md = args.plan
        self.gate = rutas.gate_sh(self.proyecto)
        self.mapear = rutas.mapear_sh(self.proyecto)
        self.mapa = rutas.mapeo(self.proyecto)
        self.log = rutas.log(self.proyecto)
        self.lecciones = rutas.proyecto_archivo(self.proyecto, "lecciones.md")
        self.contexto = rutas.proyecto_archivo(self.proyecto, "CONTEXTO.md")
        self.incidencias = rutas.incidencias(self.proyecto)
        self.metrics = rutas.metrics(self.proyecto)
        self.ultimo_motivo = None  # dict of the last failure of the current task
        self.para_reintentar = {}  # tarea -> (motivo, rama) blocked in this run
        self.reintentadas = set()  # tasks already given their one extra attempt
        self.vivo = estado_loop.NULO  # live state for observers (set by run)

        self.max_iter = iteraciones_para(env.get("MAX_ITER", "0"), args.plan)
        self.pausa_por_fase = env.get("PAUSA_POR_FASE", "0") == "1"
        # Tasks an agent adds to plan.md wait for approval (tareas_propuestas).
        self.propuestas_con_aprobacion = env.get("PROPUESTAS_CON_APROBACION", "0") == "1"
        # Isolated mode: agents and gate in a sandbox (bwrap / podman / docker).
        self.aislar = env.get("AISLAR", "0") == "1"
        self.aislar_herramienta = env.get("AISLAR_HERRAMIENTA", "")
        self.aislar_imagen = env.get("AISLAR_IMAGEN", "")
        self.aislar_o_seguir = env.get("AISLAR_O_SEGUIR", "0") == "1"
        red = env.get("AISLAR_RED")
        self.aislar_red = None if red is None else [h for h in red.split(",") if h.strip()]
        self.aislamiento = None
        # Several agents at once (experimental): 1 = tasks in a row, as always.
        try:
            self.max_agentes = max(1, int(env.get("MAX_AGENTES", "1") or 1))
        except ValueError:
            self.max_agentes = 1
        self.compilacion = env.get("COMPILACION_CARRILES", "compartida")
        # Model for the retries of a task that resisted (same agent CLI).
        self.modelo_escalado = env.get("MODELO_ESCALADO", "").strip()
        # Group work on GitHub: this person's user; tasks are reserved in main.
        self.grupo_usuario = env.get("GRUPO_USUARIO", "").strip().lstrip("@")
        self.grupo_rama = env.get("GRUPO_RAMA", "main") or "main"
        # PR mode: open a pull request per task and wait for its CI.
        self.modo_pr = env.get("MODO_PR", "0") == "1"
        self.pr_base = env.get("PR_BASE", "") or "main"
        try:
            self.pr_espera_s = int(env.get("PR_ESPERA_S", "1800") or 1800)
        except ValueError:
            self.pr_espera_s = 1800
        try:
            self.pr_cada_s = max(1, int(env.get("PR_CADA_S", "20") or 20))
        except ValueError:
            self.pr_cada_s = 20
        self.ultimo_pr = ""
        self.revisor_estricto = env.get("REVISOR_ESTRICTO", "0") == "1"
        self.capturas_cmd = env.get("CAPTURAS_CMD", "")
        self.revision_cruzada = env.get("REVISION_CRUZADA", "0") == "1"
        self.timeout_por_tarea = int(env.get("TIMEOUT_POR_TAREA", "900"))
        self.max_reintentos = 2  # hardcoded in the script (not passed via env)
        self.agente_tarea = env.get("AGENTE_TAREA", "") or ""
        self.agentes_preferidos = env.get("AGENTES_PREFERIDOS",
                                          "opencode codex claude") or ""
        self.modelo_tarea = env.get("MODELO_TAREA", "") or ""
        self.agente_revisor = env.get("AGENTE_REVISOR", "") or ""
        self.revisor = ""  # resolved in run() (elegir_revisor)
        self.modelo_revisor = env.get("MODELO_REVISOR", "") or ""
        self.modelo_juez = env.get(
            "MODELO_JUEZ", "opencode/nemotron-3.5-lightning-free") or ""
        self.opencode_agente_juez = (env.get("OPENCODE_AGENT_JUEZ")
                                     or OPENCODE_AGENTE_LECTURA)
        self.revision_dual = env.get("REVISION_DUAL", "1")
        self.revision_manual = env.get("REVISION_MANUAL", "0")
        self.timeout_revision_manual = int(
            env.get("TIMEOUT_REVISION_MANUAL", "1800"))
        # Security: an agent (MCP origin) may only APPROVE its own diff when
        # explicitly opted in. Default is safe: agent approvals are ignored.
        self.revision_aprueba_agente = env.get("REVISION_APRUEBA_AGENTE", "0")
        # Pause before rerunning a gate whose judge did not answer (network).
        self.espera_juez = float(env.get("ESPERA_JUEZ", "10"))
        self.max_costo = float(env.get("MAX_COSTO", "0") or 0)
        self.costo_por_iter = env.get("COSTO_POR_ITER", "0.50")
        self.rama_base = args.padre or env.get("RAMA_BASE", "master") or "master"
        # Continue the last interrupted run instead of redoing its tasks
        # from a stale base (RETOMAR=0 disables it).
        self.retomar = env.get("RETOMAR", "1") != "0"
        # BASELINE=estricto: a red baseline always aborts. auto (default):
        # in a project with no task done yet, the checks already failing are
        # tolerated until they pass (a new project cannot be green before its
        # skeleton task).
        self.baseline = (env.get("BASELINE", "auto") or "auto").lower()
        self.rama_run = ""      # current run branch (for clean stops)
        self.rama_tarea = ""    # current task branch, "" between tasks
        self.tarea_actual = ""
        self.criterio_actual = ""
        self.pausar_si_crece = env.get("PAUSAR_SI_CRECE", "0") == "1"
        self.comandos_extra = loop_agentes.comandos_validos(env.get("COMANDOS_EXTRA", ""))
        self.reanudar_tras_cuota = env.get("REANUDAR_TRAS_CUOTA", "0") == "1"
        # The agent finished and only its verification was interrupted (quota
        # in the reviewer or judge): the next launch repeats just that part.
        self.verificar_al_reanudar = False
        self.lanzador_gate = ""
        self.tolerados = set()  # checks red at a new project's baseline
        self.push = args.push
        self.hasta = args.hasta or ""
        self.rama_trabajo = args.trabajo or ""
        self.inicio_ms = ahora_ms()
        # Shared loop registry identity (set by the GUI/MCP launchers). Without
        # a name, fall back to the project folder name so a manual
        # `python -m dedalo.loop` also registers itself.
        self.nombre = (env.get("DEDALO_PROYECTO_NOMBRE")
                       or os.path.basename(self.proyecto.rstrip("/\\")) or "")
        self.origen = env.get("DEDALO_ORIGEN", "cli") or "cli"

    def tmp(self, sufijo=""):
        """New temporary path (equivalent to mktemp; unique per call)."""
        fd, ruta = tempfile.mkstemp(suffix=("-" + sufijo if sufijo else ""))
        os.close(fd)
        return ruta


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _detalle_iter(cfg, iteracion, titulo, texto):
    """Full agent/reviewer/gate text of an iteration goes to
    .dedalo/estado/iter_<run>_<n>.md, and progreso.log gets one line pointing
    to it. Agent prose in progreso.log used to be read as events (a «limit» or
    «fin» in it stopped or confused parsers). Legacy layout: as before.
    """
    if not rutas.es_nuevo(cfg.proyecto):
        _append_log(cfg, texto)
        return
    run = (getattr(cfg, "rama_run", "") or "run").split("/")[-1]
    nombre = f"iter_{run}_{iteracion}.md"
    try:
        with open(rutas.estado(cfg.proyecto, nombre), "a", encoding="utf-8") as f:
            f.write(f"## {titulo}\n\n{texto.rstrip()}\n\n")
    except OSError:
        _append_log(cfg, texto)
        return
    logx(cfg.log, f"DETALLE ({titulo}): .dedalo/estado/{nombre}")


def _append_log(cfg, texto):
    """Equivalent to `cat << EOF >> "$LOG"` (without timestamp, raw)."""
    try:
        with open(cfg.log, "a", encoding="utf-8") as f:
            f.write(texto if texto.endswith("\n") else texto + "\n")
    except OSError:
        pass


def _incidencia(cfg, tipo, motivo, tarea="", iteracion=0, rama=""):
    """Records a structured incident and remembers the last reason.

    `incidencias.jsonl` is independent of `progreso.log` (prose): one
    JSON line per failure/abort, for the GUI's incidents panel and final
    summary. `cfg.ultimo_motivo` allows a blocked task to inherit the real
    reason for its last failure (gate/reviewer), instead of a generic text."""
    incidencia(cfg.incidencias, tipo, motivo, tarea, iteracion, rama)
    cfg.ultimo_motivo = {"tipo": tipo, "motivo": motivo or "",
                         "iteracion": iteracion, "tarea": tarea or ""}


def mensaje(cfg, s):
    """Equivalent to `echo "<s>" | tee -a "$LOG"` of the script: console + log."""
    print(s)
    _append_log(cfg, s)


def _proteger_salidas():
    """In a --windowed binary (Windows), sys.stdout/stderr can be None and the
    first print() would crash. They are redirected to devnull; what matters (the
    log with timestamp) already goes to progreso.log. No-op when a console exists.

    With an inherited console (Git Bash/cmd/PowerShell on Windows) the streams
    are not None but their encoding is the locale (cp1252) and the first ✗ of
    the engine died with UnicodeEncodeError: they are switched to utf-8 with
    errors="replace" so no print kills the process."""
    for nombre in ("stdout", "stderr"):
        s = getattr(sys, nombre, None)
        if s is None:
            setattr(sys, nombre, open(
                os.devnull, "w", encoding="utf-8", errors="replace"))
        elif hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def rama_run_nombre():
    """`dedalo/$(date +%Y-%m-%d_%H-%M-%S)` from the script."""
    return "dedalo/" + time.strftime("%Y-%m-%d_%H-%M-%S")


# Times the gate is rerun when the judge could not give an opinion.
REINTENTOS_JUEZ = 2
# "[GATE] ⚠" lines of 98_criterio (.py and .sh) meaning the judge did not judge.
_JUEZ_SIN_OPINION = re.compile(
    r"\[GATE\] ⚠ (juez agotó el timeout[^;]*|juez salió con rc=\d+[^;]*"
    r"|juez sin veredicto legible|\S+ no disponible para el juez"
    r"|sin CRITERIO)")


def _tolerar(cfg, rc_gate, salida):
    """Gate rc once the checks red since a new project's baseline are discounted.

    Applied right after every gate run, so the judge guards that follow (judge
    gave no opinion, judge out of quota) still see the tolerated result.
    Ratchet: a tolerated check that passes once is required from then on.
    """
    if not cfg.tolerados:
        return rc_gate
    fallan = set(checks_fallidos(salida))
    cfg.tolerados &= fallan
    if rc_gate != 0 and fallan and fallan <= cfg.tolerados:
        logx(cfg.log, "GATE: solo fallan checks ya rojos en el baseline "
                      f"({', '.join(sorted(fallan))}); se toleran")
        return 0
    return rc_gate


def _guardar_gate_ultimo(cfg, salida):
    """Keeps the last failed gate output in gate_ultimo.log (state dir)."""
    try:
        ruta = rutas.estado(cfg.proyecto, "gate_ultimo.log")
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(salida or "")
    except OSError:
        pass


def _guardar_gate_iter(cfg, iteracion, intento, salida):
    """Keeps every gate output of the iteration (also green ones) in
    gate_iter_<n>.log, and writes the judge's line to progreso.log.

    Before, only a failed gate left its output (gate_ultimo.log): after a PASS
    nobody could see what the gate or the judge had said.
    """
    for li in (salida or "").splitlines():
        if li.startswith("[GATE]") and "juez" in li:
            logx(cfg.log, li.strip()[:300])
    if not rutas.es_nuevo(cfg.proyecto):
        return
    try:
        ruta = rutas.estado(cfg.proyecto, f"gate_iter_{iteracion}.log")
        with open(ruta, "w" if intento == 1 else "a", encoding="utf-8") as f:
            f.write(f"== intento {intento} ==\n{salida or ''}\n")
    except OSError:
        pass


def _juez_no_opino(salida_gate):
    """Why the judge gave no verdict (short text), or "" if it did judge.

    98_criterio only warns in those cases ("no bloqueante") so a manual gate
    run is not blocked by a flaky judge; the loop must not take that as a
    pass, or a task is marked done with its criterio never checked.
    """
    m = _JUEZ_SIN_OPINION.search(salida_gate or "")
    return m.group(1) if m else ""


_ANSI = re.compile(r"\x1b(\[[0-9;?]*[A-Za-z]|\([AB0-2])")
_RUIDO_GATE = re.compile(r"^\[GATE\] (✓|⚠|❌|✗ \S+: \S+ falló$)")
_LINEA_ERROR = re.compile(r"\berror\b|✗|FAILED|panicked", re.I)


def _resumen_gate(salida, limite=1200):
    """Retry feedback from a failed gate: error lines first, then the tail.

    Only the tail used to be kept, so a Rust/TS failure reached the agent as
    "cargo check falló" plus the per-check recap, without the error itself.
    """
    lineas = [_ANSI.sub("", li).strip() for li in salida.splitlines()]
    utiles = [li for li in lineas if li and not _RUIDO_GATE.match(li)]
    errores = [li for li in utiles if _LINEA_ERROR.search(li)]
    return " ".join(dict.fromkeys(errores + utiles[-15:]))[:limite]

_CHECK_FALLIDO = re.compile(r"^\[GATE\] ✗ \S+: (\S+) falló\s*$")


def checks_fallidos(salida):
    """Names of the checks the gate summary reports as failed."""
    return [m.group(1) for m in (_CHECK_FALLIDO.match(_ANSI.sub("", li).strip())
                                 for li in (salida or "").splitlines()) if m]


LANZADOR_GATE = "gate"  # .dedalo/estado/gate: runs the gate (or one check)


def _lanzador_gate(cfg):
    """Writes .dedalo/estado/gate so the agent can run the gate or one check.

    The checks only define run(env); without this the agent could not run
    them and "verify with the gate's checks" was impossible to follow.
    Returns the project-relative path, or "" (Windows / write error).
    """
    # Only in the .dedalo/ layout: creating .dedalo/ in a legacy project
    # would switch its layout and hide its gate_checks/.
    if os.name == "nt" or not rutas.es_nuevo(cfg.proyecto):
        return ""
    ruta = os.path.join(rutas.dir_estado(cfg.proyecto), LANZADOR_GATE)
    argv = " ".join(_citar(a) for a in argv_gate())
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n# Generated by Dédalo: run the gate, or one "
                    "check with --solo <number|name>.\n"
                    f"cd {_citar(cfg.proyecto)} || exit 2\n"
                    f"PYTHONPATH={_citar(raiz)} PYTHONDONTWRITEBYTECODE=1 "
                    "DEDALO_GATE_AGENTE=1 "
                    f"exec {argv} \"$@\"\n")
        os.chmod(ruta, 0o755)
    except OSError:
        return ""
    return os.path.relpath(ruta, cfg.proyecto)


def _citar(texto):
    import shlex
    return shlex.quote(str(texto))


def _tareas_pendientes(plan_md):
    """Titles of the pending tasks, to notice the ones added during a run."""
    return [li[len("- [ ] "):] for li in _leer(plan_md).splitlines()
            if li.startswith("- [ ] ")]












def _checks_del_gate(cfg, rel_scripts):
    """Prompt line naming the gate checks, so the agent verifies the same way.

    Without it the agent checked with its own commands (e.g. `python -m
    pytest`, which adds the cwd to sys.path) and handed over work the gate's
    plain `pytest` rejected.
    """
    try:
        nombres = os.listdir(rutas.gate_checks(cfg.proyecto))
    except OSError:
        return ""
    checks = sorted({os.path.splitext(n)[0] for n in nombres
                     if n.endswith((".py", ".sh")) and not n.startswith("_")})
    if not checks:
        return ""
    lanzador = getattr(cfg, "lanzador_gate", "")
    como = (f" Para correrlos: `{lanzador} --solo <número o nombre>` (un check, "
            f"p. ej. `{lanzador} --solo 07`) o `{lanzador}` (todos). Corre así "
            "los checks que afecten a tu cambio antes de terminar."
            if lanzador else "")
    return (f"El gate correrá estos checks ({rel_scripts}/gate_checks/): "
            f"{', '.join(checks)}. Léelos y verifica tu trabajo con sus mismos "
            f"comandos antes de terminar.{como}\n")


def _comandos_permitidos(cfg):
    """Prompt line with the Bash commands Claude's task role may run.

    Claude's allowlist matches the command prefix (`Bash(cargo:*)`), so
    `source ~/.cargo/env && cargo …`, `PATH=… cargo` or an absolute path all
    asked for approval nobody gives in -p mode: the agent never compiled and
    handed in code that did not build (seen on ARGUS).
    """
    if cfg.agente_tarea != "claude":
        return ""
    cmds = bash_permitidos(cfg.proyecto, loop_agentes._comandos_extra(cfg))
    if not cmds:
        return ""
    return ("Comandos Bash permitidos (ya están en el PATH): "
            f"{', '.join(cmds)}. Escríbelos por su nombre, uno por llamada: sin "
            "source, export, PATH=, rutas absolutas, cd, && ni pipes, o se "
            "rechazarán. Para una subcarpeta usa la opción del propio comando "
            "(p. ej. cargo --manifest-path src-tauri/Cargo.toml, npm --prefix "
            "web). Si para cumplir el criterio necesitas un comando que no está "
            "en esa lista, no intentes sortearlo: termina con una línea que "
            "empiece por `DEDALO_BLOQUEO_PERMISO:` seguida del comando.\n")


_BLOQUEO_PERMISO = re.compile(r"^\s*`?DEDALO_BLOQUEO_PERMISO:\s*(.+?)`?\s*$", re.M)


def _criterio_para_juez(cfg, criterio):
    """Criterion the judge reads: says what the claude agent could not run.

    Sent through CRITERIO so installed checks, and the user's gate consent,
    stay unchanged. It used to reject tasks over a command the agent had no
    permission to run.
    """
    if not criterio or cfg.agente_tarea != "claude":
        return criterio or ""
    cmds = bash_permitidos(cfg.proyecto, loop_agentes._comandos_extra(cfg))
    if not cmds:
        return criterio
    return (f"{criterio} (Nota para el juez: el agente solo podía ejecutar estos "
            f"comandos: {', '.join(cmds)}. No rechaces por no haber ejecutado "
            "otros; verifica el resultado con los medios que tengas.)")


_COMANDO_CITADO = re.compile(r"`([a-z][a-z0-9._-]*) [^`]*`")


def _comandos_no_permitidos(plan_md, permitidos):
    """(task, command) pairs where a pending criterion quotes a command the
    agent cannot run. Only commands installed here count: a quoted phrase
    that merely looks like one is not worth a warning."""
    salida = []
    tarea = None
    for linea in _leer(plan_md).splitlines():
        if linea.startswith("- ["):
            tarea = linea[6:] if linea.startswith("- [ ] ") else None
            continue
        if tarea is None or not re.match(r"\s+criterio:", linea):
            continue
        for cmd in dict.fromkeys(_COMANDO_CITADO.findall(linea)):
            if cmd not in permitidos and shutil.which(cmd):
                salida.append((tarea, cmd))
    return salida


def _avisar_comandos_no_permitidos(cfg):
    if cfg.agente_tarea != "claude":
        return
    permitidos = bash_permitidos(cfg.proyecto, cfg.comandos_extra)
    if cfg.lanzador_gate:
        permitidos = [*permitidos, cfg.lanzador_gate]
    for tarea, cmd in _comandos_no_permitidos(cfg.plan_md, permitidos):
        logx(cfg.log, f"AVISO: '{tarea[:60]}' cita `{cmd}` en su criterio y el "
                      "agente no puede ejecutarlo; añádelo a `comandos_extra` en "
                      "el lanzamiento del proyecto")

def _mapear(cfg):
    """Regenerates mapeo.txt (silent: a map failure never stops the loop)."""
    try:
        mapeo.generar(cfg.proyecto, cfg.mapa, env=cfg.environ)
    except OSError:
        pass


PROTEGIDOS_DEFECTO = (".github/workflows/", ".dedalo/scripts/", ".dedalo/escenarios/")


def protegidos_tocados(cfg, rutas_cambiadas):
    """Changed paths under the protected ones (CI workflows, Dédalo's scripts
    and the project's extra list «protegidos»). plan.md stays editable: agents
    may add the tasks they discover."""
    extra = [p.strip() for p in cfg.environ.get("PROTEGIDOS", "").split(",") if p.strip()]
    patrones = list(PROTEGIDOS_DEFECTO) + extra
    fuera = []
    for r in rutas_cambiadas:
        r = r.strip().strip('"')
        if any(r == p.rstrip("/") or (p.endswith("/") and r.startswith(p)) or r == p
               for p in patrones):
            fuera.append(r)
        elif r.endswith("/"):
            # git status shows a new untracked dir as «.github/»: look inside.
            for p in patrones:
                if p.startswith(r):
                    base = os.path.join(getattr(cfg, "proyecto", ""), p)
                    for raiz, _d, ficheros in os.walk(base):
                        fuera += [os.path.relpath(os.path.join(raiz, f),
                                                  getattr(cfg, "proyecto", "")) for f in ficheros]
                    if os.path.isfile(base.rstrip("/")):
                        fuera.append(p.rstrip("/"))
    return sorted(set(fuera))


def restaurar_protegidos(cfg, rutas_tocadas):
    """Puts protected paths back as committed (new ones are removed)."""
    for r in rutas_tocadas:
        if run_git(cfg.proyecto, "ls-files", "--error-unmatch", "--", r)[0] == 0:
            run_git(cfg.proyecto, "checkout", "-q", "HEAD", "--", r)
        else:
            try:
                os.remove(os.path.join(cfg.proyecto, r))
            except OSError:
                pass


def backup_gate(cfg):
    """Copies gate.sh and gate_checks/ to a temporary directory (backup_gate())."""
    dir_backup = tempfile.mkdtemp(prefix="dedalo-gate-")
    if os.path.exists(cfg.gate):
        shutil.copyfile(cfg.gate, os.path.join(dir_backup, "gate.sh"))
    src = rutas.gate_checks(cfg.proyecto)
    if os.path.isdir(src):
        shutil.copytree(src, os.path.join(dir_backup, "gate_checks"))
    return dir_backup


def gate_intacto(dir_backup, cfg):
    """Did the agent modify gate.sh or gate_checks/*.{sh,py}? (gate_intacto())."""
    backup_gate_sh = os.path.join(dir_backup, "gate.sh")
    if os.path.exists(cfg.gate) != os.path.exists(backup_gate_sh):
        return False
    if os.path.exists(cfg.gate) and not filecmp.cmp(
            cfg.gate, backup_gate_sh, shallow=False):
        return False
    proyecto_checks = rutas.gate_checks(cfg.proyecto)
    backup_checks = os.path.join(dir_backup, "gate_checks")
    if not os.path.isdir(backup_checks):
        return True
    for f in sorted(os.listdir(backup_checks)):
        # Covers both the bash checks and the Python port ones (Windows).
        if not f.endswith((".sh", ".py")):
            continue
        original = os.path.join(backup_checks, f)
        if not os.path.isfile(original):
            continue
        actual = os.path.join(proyecto_checks, f)
        if not os.path.exists(actual) or not filecmp.cmp(actual, original,
                                                         shallow=False):
            return False
    return True


def restaurar_gate(dir_backup, cfg):
    """Restores gate.sh/gate_checks from the backup (restaurar_gate())."""
    backup_gate_sh = os.path.join(dir_backup, "gate.sh")
    if os.path.exists(backup_gate_sh):
        shutil.copyfile(backup_gate_sh, cfg.gate)
    backup_checks = os.path.join(dir_backup, "gate_checks")
    if os.path.isdir(backup_checks):
        destino = rutas.gate_checks(cfg.proyecto)
        shutil.rmtree(destino, ignore_errors=True)
        shutil.copytree(backup_checks, destino)


def _notificar(cfg, evento, **datos):
    """Push notification for the project. Never raises: it must not stop the loop."""
    if (evento == "tokens" and "reanuda" not in datos
            and getattr(cfg, "reanudar_tras_cuota", False)):
        return  # _correr_reanudando sends the one that says when it resumes
    if getattr(cfg, "origen", "") == "gui" and evento in (
            "inicio", "fin", "tokens", "error", "bloqueada"):
        # The GUI already derives these from the log it is tailing; sending
        # them from the engine too would duplicate every message.
        return
    try:
        resultados = notificaciones.enviar(
            evento, {"proyecto": cfg.nombre or os.path.basename(cfg.proyecto),
                     **datos},
            proyecto=cfg.nombre or "")
        for plataforma, estado in (resultados or []):
            if estado != "OK" and getattr(cfg, "log", ""):
                logx(cfg.log, f"⚠ notificación {evento} ({plataforma}) "
                              f"falló: {estado}")
    except Exception as e:  # noqa: BLE001
        if getattr(cfg, "log", ""):
            logx(cfg.log, f"⚠ notificación {evento} falló: {e}")


def _archivar_cambios_terminados(cfg, rama_run):
    """Changes (cambios/<id>) whose tasks are all done are merged into
    ESPEC.md and archived, committed on the run branch before integrating."""
    from . import cambios
    listos = [c["id"] for c in cambios.listar(cfg.proyecto, os.path.relpath(cfg.plan_md,
                                                                          cfg.proyecto))
              if c["estado"] == "terminado"]
    hechos = []
    if not listos:
        return hechos
    checkout(cfg.proyecto, rama_run)
    for cid in listos:
        try:
            cambios.archivar(cfg.proyecto, cid, os.path.relpath(cfg.plan_md, cfg.proyecto))
            hechos.append(cid)
        except (OSError, ValueError) as e:
            logx(cfg.log, f"CAMBIO {cid}: no se pudo archivar ({e})")
    if hechos:
        run_git(cfg.proyecto, "add", "-A", "--", cambios.ESPEC, cambios.CARPETA)
        run_git(cfg.proyecto, "commit", "-q", "-m",
                f"dedalo: archivar cambios {', '.join(hechos)} en ESPEC.md")
    return hechos


def cabecera_de_tarea(plan_md, titulo):
    """The «## …» header line (with its keys) of the phase holding a task."""
    cabecera = ""
    for linea in _leer(plan_md).splitlines():
        if linea.startswith("## "):
            cabecera = linea
        elif linea.startswith("- [") and linea[6:].strip() == titulo:
            return cabecera
    return ""


def fase_de_tarea(plan_md, titulo):
    """Name of the phase («## …» header without its keys) holding a task."""
    fase = ""
    for linea in _leer(plan_md).splitlines():
        if linea.startswith("## "):
            fase = linea[3:].split("|")[0].strip()
        elif linea[6:].strip() == titulo and linea.startswith("- ["):
            return fase
    return ""


def _run_gate(cfg, criterio):
    """`python -m dedalo.gate 2>&1 | tee "$GATE_OUT"`.

    Returns (rc, path_with_the_gate_output). The output is shown on the console
    and is used as feedback to the agent if the gate fails. The gate mutates the
    repository (e.g. 98_criterio launches the judge).

    The gate is the portable orchestrator (gate.py): it runs the .py checks and,
    if bash is available, prefers the equivalent .sh ones. In the frozen binary
    it is launched as `dedalo --dedalo-gate`.
    """
    gate_out = cfg.tmp("gate")
    env = dict(cfg.environ)
    env["CRITERIO"] = _criterio_para_juez(cfg, criterio)
    # Hidden scenarios: which task this gate is for (none on the baseline).
    env.pop("DEDALO_TAREA_ACTUAL", None)
    env.pop("DEDALO_FASE_ACTUAL", None)
    env.pop("DEDALO_TAREA_ID", None)
    if criterio is not None and criterio != "" and getattr(cfg, "tarea_actual", ""):
        env["DEDALO_TAREA_ACTUAL"] = cfg.tarea_actual
        env["DEDALO_FASE_ACTUAL"] = fase_de_tarea(cfg.plan_md, cfg.tarea_actual)
        env["DEDALO_TAREA_ID"] = next((t["id"] for t in grafo.leer(_leer(cfg.plan_md))[0]
                                       if t["titulo"] == cfg.tarea_actual), "")
    env["DEDALO_GATE_FINAL"] = "1" if getattr(cfg, "gate_final", False) else "0"
    # «gate:» / «gate+:» of the current task or phase (never on the baseline).
    if criterio and getattr(cfg, "gate_sel", ""):
        env["DEDALO_GATE_SELECCION"] = cfg.gate_sel
    if criterio and getattr(cfg, "gate_extra", ""):
        env["DEDALO_GATE_EXTRA"] = cfg.gate_extra
    env["MODELO_JUEZ"] = cfg.modelo_juez
    env["OPENCODE_AGENT_JUEZ"] = cfg.opencode_agente_juez
    if agente_ok("opencode", cfg):
        # The judge may be opencode whatever the task agent is: it needs the
        # read-only agent defined and the user's MCP servers off.
        env = entorno_opencode(cli_agente("opencode", cfg), env, cfg.proyecto)
    # A claude judge follows the task model unless MODELO_JUEZ names a Claude one.
    modelo_juez = (loop_launch._modelo_para(env.get("AGENTE_JUEZ", cfg.agente_tarea),
                                          cfg.modelo_juez) or cfg.modelo_tarea)
    try:
        loop_launch.entorno_juez(env, modelo_juez, cfg.proyecto)
    except ValueError as e:
        with open(gate_out, "w", encoding="utf-8") as f:
            f.write(f"[GATE] {e}\n")
        return 1, gate_out
    if not getattr(sys, "frozen", False):
        # `python -m dedalo.gate` starts with cwd=project: without this,
        # an interpreter without the installed package (development) won't find it.
        # Inherited entries are replaced so a stale copy of the package is never
        # imported instead of this checkout.
        env["PYTHONPATH"] = os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))
    argv = argv_gate()
    if getattr(cfg, "aislamiento", None) is not None:
        argv, env = cfg.aislamiento.envolver(argv, env, cfg.proyecto,
                                             escritura=[rutas.dir_estado(cfg.proyecto)],
                                             lectura=[escenarios.carpeta(cfg.proyecto)])
    with open(gate_out, "wb") as ftee:
        rc, _salida, _t = run_con_timeout(
            argv, GATE_TIMEOUT, env=env, cwd=cfg.proyecto,
            stdout=ftee, stderr=subprocess.STDOUT, vivo=HIJO)
    contenido = _leer(gate_out)
    if contenido:
        sys.stdout.write(contenido)
        if contenido[-1] != "\n":
            print()
    return rc, gate_out


def proxima_tarea(plan_md):
    """First line `- [ ] ` (column 0) without the prefix; None if none are left."""
    for linea in _leer(plan_md).splitlines():
        if linea.startswith("- [ ] "):
            return linea[len("- [ ] "):]
    return None


PISTAS = "pistas.json"


def _clave_pista(tarea):
    return re.sub(r"\s+", " ", (tarea or "").strip().lower())[:120]


def tomar_pista(proyecto, tarea):
    """User hint for this task (MCP pista_tarea), consumed once used."""
    ruta = rutas.estado(proyecto, PISTAS)
    try:
        with open(ruta, encoding="utf-8") as f:
            pistas = json.load(f)
    except (OSError, ValueError):
        return ""
    texto = pistas.pop(_clave_pista(tarea), "") if isinstance(pistas, dict) else ""
    if texto:
        try:
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump(pistas, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    return texto


def poner_pista(proyecto, tarea, texto):
    """Saves a hint for the next attempt of `tarea` (same store as pista_tarea)."""
    ruta = rutas.estado(proyecto, PISTAS)
    try:
        with open(ruta, encoding="utf-8") as f:
            pistas = json.load(f)
    except (OSError, ValueError):
        pistas = {}
    if not isinstance(pistas, dict):
        pistas = {}
    pistas[_clave_pista(tarea)] = texto[:2000]
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(pistas, f, ensure_ascii=False, indent=2)
    except OSError:
        return False
    return True


# Blocked for reasons another attempt cannot fix.
SIN_REINTENTO = ("protegidos_alterados",)


def reintentar_bloqueadas(cfg):
    """Gives each task blocked in THIS run one more attempt, with a hint.

    The hint is the judge's/gate's last reason plus the branch where the
    previous work was kept, so the agent fixes that instead of starting over.
    Done by hand on 2026-12-09, it got 3 of 3 MultiVoice tasks through.
    Returns how many tasks went back to pending. `REINTENTAR_BLOQUEADAS=0`
    turns it off.
    """
    if cfg.environ.get("REINTENTAR_BLOQUEADAS", "1") == "0":
        return 0
    pendientes, cfg.para_reintentar = dict(getattr(cfg, "para_reintentar", {})), {}
    n = 0
    for tarea, (motivo, rama) in pendientes.items():
        if not desbloquear(cfg.plan_md, tarea):
            continue
        pista = (f"El intento anterior de esta tarea se bloqueó por: {motivo}. "
                 + (f"Su trabajo está en la rama {rama}: parte de él "
                    f"(`git diff HEAD {rama}` / `git checkout {rama} -- <archivo>`) "
                    if rama else "")
                 + "y corrige exactamente ese fallo.")
        poner_pista(cfg.proyecto, tarea, pista)
        cfg.reintentadas.add(tarea)
        n += 1
        logx(cfg.log, f"REINTENTO: «{tarea}» vuelve a pendiente una vez, con el "
                      "motivo del bloqueo como pista")
    return n


def desbloquear(plan_md, tarea):
    """`- [B] <tarea>` → `- [ ] <tarea>` (atomic); False if that line is not there."""
    texto = _leer(plan_md)
    objetivo = "- [B] " + tarea
    lineas = texto.splitlines(keepends=True)
    for i, linea in enumerate(lineas):
        if linea.rstrip("\r\n") == objetivo:
            lineas[i] = linea.replace("- [B] ", "- [ ] ", 1)
            tmp = f"{plan_md}.tmp.{os.getpid()}"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("".join(lineas))
                os.replace(tmp, plan_md)
            except OSError:
                return False
            return True
    return False


MAX_LECCIONES_PROMPT = 8000   # characters of lecciones.md that go into a prompt
MAX_CONTEXTO_PROMPT = 12000   # same for CONTEXTO.md
MAX_LECCIONES_ARCHIVO = 40000  # beyond this, old automatic entries are archived


def _palabras(texto):
    return {w for w in re.findall(r"[a-záéíóúñ0-9_]{4,}", (texto or "").lower())}


def lecciones_para_prompt(texto, tarea="", criterio="", maximo=MAX_LECCIONES_PROMPT):
    """The part of lecciones.md worth sending with this task.

    The whole file went into every prompt (54 KB ≈ 13 500 tokens on ARGUS).
    Now: the hand-written head, then the «## » entries that share words with
    the task or its criterion, then the most recent ones, up to `maximo`.
    """
    if len(texto) <= maximo:
        return texto
    partes = re.split(r"(?m)^(?=## )", texto)
    cabeza, entradas = partes[0], partes[1:]
    if len(cabeza) > maximo // 2:
        cabeza = cabeza[: maximo // 2] + "\n[… cabecera recortada …]\n"
    clave = _palabras(tarea + " " + criterio)
    puntuadas = sorted(range(len(entradas)), key=lambda i: (
        -len(_palabras(entradas[i]) & clave), -i))
    elegidas, usado = [], len(cabeza)
    for i in puntuadas:
        if usado + len(entradas[i]) > maximo:
            continue
        elegidas.append(i)
        usado += len(entradas[i])
    fuera = len(entradas) - len(elegidas)
    nota = (f"\n[{fuera} lección(es) más no incluidas aquí: léelas en lecciones.md si "
            "las necesitas]\n") if fuera else ""
    return cabeza + "".join(entradas[i] for i in sorted(elegidas)) + nota


def _medir(cfg, datos):
    """A measurement line («tipo») in metrics.jsonl; agent-call readers skip it."""
    try:
        with open(cfg.metrics, "a", encoding="utf-8") as f:
            f.write(json.dumps(datos, ensure_ascii=False) + "\n")
    except OSError:
        pass


def recortar(texto, maximo, nombre):
    """`texto` up to `maximo` characters, saying it was cut."""
    if len(texto) <= maximo:
        return texto
    return texto[:maximo] + f"\n[… {nombre} recortado: {len(texto) - maximo} caracteres más; " \
                            "léelo entero en el archivo si lo necesitas]\n"


def archivar_lecciones(cfg, maximo=MAX_LECCIONES_ARCHIVO, conservar=25):
    """When lecciones.md passes `maximo`, its oldest automatic entries («## »)
    move to .dedalo/estado/archivo/, keeping the head and the newest
    `conservar`. Returns how many were archived."""
    texto = _leer(cfg.lecciones)
    if len(texto) <= maximo or not rutas.es_nuevo(cfg.proyecto):
        return 0
    partes = re.split(r"(?m)^(?=## )", texto)
    cabeza, entradas = partes[0], partes[1:]
    if len(entradas) <= conservar:
        return 0
    viejas, nuevas = entradas[:-conservar], entradas[-conservar:]
    carpeta = os.path.join(rutas.dir_estado(cfg.proyecto), "archivo")
    os.makedirs(carpeta, exist_ok=True)
    destino = os.path.join(carpeta, "lecciones-" + time.strftime("%Y%m%d-%H%M%S") + ".md")
    with open(destino, "w", encoding="utf-8") as f:
        f.write("".join(viejas))
    with open(cfg.lecciones, "w", encoding="utf-8") as f:
        f.write(cabeza.rstrip() + f"\n\n> {len(viejas)} lecciones antiguas archivadas en "
                f"{os.path.relpath(destino, cfg.proyecto)}\n\n" + "".join(nuevas))
    return len(viejas)


def claves_tarea(plan_md, titulo=None):
    """Per-task keys (agente, modelo, peso, revisor, modelo_revisor) of the
    first pending task, or of the pending task `titulo`."""
    from .plan import claves_de
    lineas = _leer(plan_md).splitlines()
    for i, linea in enumerate(lineas):
        if linea.startswith("- [ ] ") and (titulo is None
                                           or linea[len("- [ ] "):].strip() == titulo.strip()):
            return claves_de(lineas, i)
    return {}


def gate_de_tarea(plan_md, titulo, claves):
    """(«gate:» selection, «gate+:» command) of a task, inherited from its
    phase header («| gate: rust» / «| gate+: npm run e2e») when it has none."""
    sel, extra = claves.get("gate", ""), claves.get("gate+", "")
    if sel and extra:
        return sel, extra
    cabecera = ""
    for linea in _leer(plan_md).splitlines():
        if linea.startswith("## "):
            cabecera = linea
        elif linea.startswith("- [ ] ") and linea[len("- [ ] "):].strip() == (titulo or "").strip():
            break
    m_sel = re.search(r"\|\s*gate:\s*([^|]+)", cabecera)
    m_extra = re.search(r"\|\s*gate\+:\s*([^|]+)", cabecera)
    return (sel or (m_sel.group(1).strip() if m_sel else ""),
            extra or (m_extra.group(1).strip() if m_extra else ""))


def gates_invalidos(proyecto, plan_md):
    """Errors for «gate:» names (tasks and phase headers) matching no check."""
    from .gate import nombres_sin_check
    errores = []
    for i, linea in enumerate(_leer(plan_md).splitlines(), start=1):
        m = (re.match(r"^[ \t]+gate:[ \t]*(.+?)\s*$", linea)
             or (re.search(r"\|\s*gate:\s*([^|]+)", linea) if linea.startswith("## ") else None))
        if m:
            faltan = nombres_sin_check(proyecto, m.group(1))
            if faltan:
                errores.append(f"línea {i}: gate: ningún check se llama {', '.join(faltan)}")
    return errores


def siguiente_tarea(cfg):
    """Next task title: the first pending one, or in graph mode (plan with
    `depende`) the first ready one by level; logs what is waiting and why."""
    texto = _leer(cfg.plan_md)
    if getattr(cfg, "grupo_usuario", ""):
        return _siguiente_en_grupo(cfg, texto)
    if not grafo.con_dependencias(texto):
        return proxima_tarea(cfg.plan_md)
    elegida, esperando = grafo.siguiente(texto)
    if elegida is None and esperando:
        for tid, culpable in sorted(esperando.items()):
            logx(cfg.log, f"ESPERANDO: «{tid}» espera a «{culpable}» (bloqueada o manual)")
    return elegida["titulo"] if elegida else None






def pesos_del_proyecto(environ):
    """{peso: (agente_cli, modelo)} from PESOS (launch option «pesos»)."""
    try:
        datos = json.loads(environ.get("PESOS", "") or "{}")
    except ValueError:
        return {}
    out = {}
    for peso, e in (datos.items() if isinstance(datos, dict) else []):
        if isinstance(e, dict) and e.get("agente_cli") in ("claude", "codex", "opencode"):
            out[peso] = (e["agente_cli"], str(e.get("agente") or ""))
    return out


def agente_para(claves, proyecto, pesos):
    """(agente, modelo) for a task: explicit key > its weight > project."""
    agente, modelo = proyecto
    if claves.get("peso") in pesos:
        agente, modelo = pesos[claves["peso"]]
    if claves.get("agente") and claves["agente"] != "auto":
        if claves["agente"] != agente:
            modelo = ""  # a model of another CLI would not apply
        agente = claves["agente"]
    if claves.get("modelo"):
        modelo = claves["modelo"]
    return agente, modelo


def criterio_tarea(plan_md, titulo=None):
    """Criterion of the FIRST pending task (or of the pending task `titulo`,
    chosen by the graph scheduler), inline or indented, port of
    criterio_tarea(): `- [ ] ` box with an inline criterion, or an indented line
    under the first pending one; cut when seeing `- [x]`/`- [B]` or a line with no
    indent."""
    en_tarea = 0
    rx_inline = re.compile(r"criterio:[ \t]+(.*)$")
    rx_indent = re.compile(r"criterio:[ \t]*(.*)$")
    for linea in _leer(plan_md).splitlines():
        if linea.startswith("- [ ] ") and (titulo is None or not en_tarea and
                                           linea[len("- [ ] "):].strip() == titulo.strip()):
            m = rx_inline.search(linea)
            if m:
                return m.group(1).strip()
            en_tarea = 1
            continue
        if linea.startswith("- ["):
            if en_tarea:
                return None
            continue
        if en_tarea:
            if not re.match(r"[ \t]", linea):
                return None
            m = rx_indent.search(linea)
            if m:
                return m.group(1).strip()
    return None


def _matar_hijos():
    """Kills the running gate and agent groups (each has its own session)."""
    for registro in (HIJO, loop_agentes.EN_CURSO):
        proc = registro.get("proc")
        if proc is not None and proc.poll() is None:
            matar_grupo(proc, espera=0)

def _instalar_senales(cfg):
    """SIGTERM→143 / SIGINT→130 (like the script's traps): kills the current
    process group, cleans up opencode sessions and exits."""
    if threading.current_thread() is not threading.main_thread():
        return

    def _manejar(sig, _frame):
        try:
            _matar_hijos()
            # os._exit skips run()/main() finally blocks. Close visible state
            # before any CLI cleanup that could outlast the caller's stop timeout.
            for nombre in ("waiting", "decision"):
                try:
                    os.unlink(os.path.join(rutas.dir_review(cfg.proyecto), nombre))
                except OSError:
                    pass
            cfg.vivo.terminar(128 + sig, f"Detenido por señal {sig}")
            logx(cfg.log, f"DETENIDO: señal {sig}")
            _parar_limpio(cfg, f"detenido, señal {sig}")
            if "opencode" in (cfg.agente_tarea, cfg.revisor, cfg.agente_ficha,
                               cfg.environ.get("AGENTE_JUEZ")):
                limpiar_sesiones(cli_agente("opencode", cfg), cfg.proyecto,
                                 cfg.inicio_ms, cfg.log)
        finally:
            os._exit(128 + sig)

    signal.signal(signal.SIGTERM, _manejar)
    signal.signal(signal.SIGINT, _manejar)


def _marcar(cfg, estado, tarea):
    """Marks THE task this iteration worked on (not the first pending one).

    If plan.md changed meanwhile and that task is no longer pending, nothing
    is marked and it is reported.
    """
    p = Plan(cfg.plan_md)
    p.cargar()
    if p.marcar_tarea(tarea, estado):
        return True
    logx(cfg.log, f"AVISO: no se marcó [{estado}] '{tarea}': ya no está "
                  "pendiente en plan.md (¿se editó durante la iteración?)")
    _incidencia(cfg, "marca_no_aplicada",
                f"la tarea ya no estaba pendiente al marcarla [{estado}]",
                tarea=tarea)
    return False


def _parar_limpio(cfg, motivo):
    """Leaves the repo clean on the run branch after any stop mid-task.

    The half-done work goes to a named stash (logged with the command to get
    it back), the task branch is deleted and the run branch checked out. Before,
    a quota abort or a stop left a dirty tree on the task branch and the next
    run started on top of it.
    """
    rama_tarea, rama_run = cfg.rama_tarea, cfg.rama_run
    if not rama_tarea or not rama_run:
        return
    cfg.rama_tarea = ""
    try:
        etiqueta = f"dedalo {rama_tarea}: parcial ({motivo})"
        stash = loop_git.guardar_parcial(cfg.proyecto, etiqueta)
        if stash is None:
            # Never revert what could not be saved: that lost finished work.
            detalle = loop_git.ULTIMO_ERROR["git"] or "sin detalle"
            logx(cfg.log, f"AVISO: no se pudo guardar el trabajo de "
                          f"'{cfg.tarea_actual}' ({detalle}); queda sin tocar en "
                          f"{rama_tarea}")
            _incidencia(cfg, "parada_sin_guardar", detalle,
                        tarea=cfg.tarea_actual, rama=rama_tarea)
            return
        revertir(cfg.proyecto)
        checkout(cfg.proyecto, rama_run)
        _, n, _ = run_git(cfg.proyecto, "rev-list", "--count",
                          f"{rama_run}..{rama_tarea}")
        if n.strip() not in ("", "0"):
            # Stopped between the task commit and its merge: keep that commit.
            logx(cfg.log, f"Rama {rama_tarea} conservada: tiene un commit sin "
                          f"integrar en {rama_run}")
        else:
            borrar_rama(cfg.proyecto, rama_tarea, fuerza=True)
        if stash and getattr(cfg, "verificar_al_reanudar", False):
            _anotar_verificacion(cfg, stash)
        if stash:
            ULTIMO_PARCIAL.update(stash=stash.split(":", 1)[0], tarea=cfg.tarea_actual,
                                  agente=cfg.agente_tarea)
            logx(cfg.log, f"Trabajo a medias de '{cfg.tarea_actual}' guardado en "
                          f"{stash.split(':', 1)[0]} ({etiqueta}); recupéralo con "
                          "`git stash list` / `git stash apply`")
        logx(cfg.log, f"Repo limpio en {rama_run} tras parar ({motivo})")
    except Exception as e:  # noqa: BLE001 — a cleanup must never mask the stop
        logx(cfg.log, f"AVISO: no se pudo dejar limpio el repo: {e}")


def _recuperar_tras_muerte(cfg):
    """Cleans up after an engine that died without its own cleanup (SIGKILL, OOM).

    main() already holds the project's lock, so being on a task branch here
    means nobody is working on it. Its files go to a named stash and the repo
    returns to that run's branch, instead of refusing to start on a dirty tree.
    Returns False if the work could not be saved (nothing is touched).
    """
    _, actual, _ = run_git(cfg.proyecto, "branch", "--show-current")
    m = re.fullmatch(r"dedalo/tareas/([^/]+)/t\d+", actual.strip())
    if not m:
        return True
    rama_tarea = actual.strip()
    stash = loop_git.guardar_parcial(
        cfg.proyecto, f"dedalo {rama_tarea}: recuperado tras muerte del loop")
    if stash is None:
        detalle = loop_git.ULTIMO_ERROR["git"] or "sin detalle"
        logx(cfg.log, f"ABORTADO: no se pudo guardar el trabajo de {rama_tarea} "
                      f"tras la muerte del loop ({detalle})")
        _incidencia(cfg, "aborto_sin_guardar", detalle, rama=rama_tarea)
        return False
    rama_run = f"dedalo/{m.group(1)}"
    destino = rama_run if rama_existe(cfg.proyecto, rama_run) else cfg.rama_base
    if checkout(cfg.proyecto, destino) != 0:
        logx(cfg.log, f"ABORTADO: no se pudo volver a {destino} desde {rama_tarea}")
        return False
    _, n, _ = run_git(cfg.proyecto, "rev-list", "--count", f"{destino}..{rama_tarea}")
    if n.strip() in ("", "0"):
        borrar_rama(cfg.proyecto, rama_tarea, fuerza=True)
    logx(cfg.log, f"RECUPERADO tras muerte del loop: {rama_tarea} -> {destino}"
                  + (f"; trabajo en {stash.split(':', 1)[0]}" if stash else ""))
    _incidencia(cfg, "recuperado_tras_muerte", stash or "sin trabajo a medias",
                rama=rama_tarea)
    if murio_por_memoria(cfg.nombre or os.path.basename(cfg.proyecto)):
        # systemd-oomd kills the whole scope without a word in progreso.log;
        # say it, or the user only sees a loop that silently stopped.
        logx(cfg.log, "AVISO: el motor anterior probablemente murió por falta "
                      "de memoria (systemd registró un oom-kill de este "
                      "proyecto en las últimas 24 h). Cierra programas pesados o limita la "
                      "compilación (p. ej. CARGO_BUILD_JOBS=2)")
        _incidencia(cfg, "muerte_por_memoria", "systemd-oomd mató el motor",
                    rama=rama_tarea)
        _notificar(cfg, "error", detalle="el loop murió por falta de memoria")
    return True


_SIN_ESPACIO = re.compile(r"No space left on device|Disk quota exceeded|"
                          r"\bENOSPC\b|\bEDQUOT\b", re.I)
MINIMO_LIBRE = 100 * 1024 * 1024


def sin_espacio(salida_gate, rutas, libre=None):
    """Why the gate could not run for lack of space, or "" if that is not it.

    A space error in the gate output counts; an EMPTY gate output only counts
    when one of `rutas` has less than MINIMO_LIBRE free. `libre(ruta)` returns
    free bytes (injectable for tests).
    """
    m = _SIN_ESPACIO.search(salida_gate or "")
    if m:
        return m.group(0)
    if (salida_gate or "").strip():
        return ""
    libre = libre or (lambda r: shutil.disk_usage(r).free)
    for ruta in rutas:
        try:
            if libre(ruta) < MINIMO_LIBRE:
                return f"{ruta} con menos de {MINIMO_LIBRE // (1024 * 1024)} MB libres"
        except OSError:
            continue
    return ""


def murio_por_memoria(nombre, leer_journal=None, unidad=""):
    """Did systemd kill this project's engine scope for memory in the last day?

    `leer_journal` returns the user journal text (injectable for tests).
    With `unidad` only that exact scope counts. False when the journal is
    unavailable.
    """
    unidad = unidad or ("dedalo-" + re.sub(r"[^A-Za-z0-9_-]", "-", str(nombre or "loop")) + "-")
    if leer_journal is None:
        def leer_journal():
            try:
                p = subprocess.run(["journalctl", "--user", "-q", "-o", "cat",
                                    "--since", "-24h"],
                                   capture_output=True, text=True, timeout=20)
            except (OSError, subprocess.TimeoutExpired):
                return ""
            return p.stdout if p.returncode == 0 else ""
    return any(unidad in li and "oom" in li.lower()
               for li in (leer_journal() or "").splitlines())


def _ruta_verificacion(cfg):
    return rutas.estado(cfg.proyecto, "verificacion_pendiente.json")


def _anotar_verificacion(cfg, stash):
    """Records that this stash holds finished work still to be verified."""
    _, sha, _ = run_git(cfg.proyecto, "rev-parse", stash.split(":", 1)[0])
    ruta = _ruta_verificacion(cfg)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({"tarea": cfg.tarea_actual, "criterio": cfg.criterio_actual,
                   "stash": sha.strip()}, f, ensure_ascii=False)


def _restaurar_verificacion(cfg, tarea, criterio):
    """True if the work of an interrupted verification was restored.

    The agent is then skipped on the first attempt, so a quota that ran out
    in the reviewer or judge no longer costs redoing the whole task.
    """
    ruta = _ruta_verificacion(cfg)
    try:
        with open(ruta, encoding="utf-8") as f:
            nota = json.load(f)
    except (OSError, ValueError):
        return False
    try:
        os.unlink(ruta)
    except OSError:
        pass
    sha = nota.get("stash", "")
    if nota.get("tarea") != tarea or nota.get("criterio") != criterio:
        logx(cfg.log, f"AVISO: la tarea '{nota.get('tarea')}' cambió desde la "
                      f"parada; se empieza de cero (su trabajo sigue en {sha})")
        return False
    if run_git(cfg.proyecto, "stash", "apply", "-q", sha)[0] != 0:
        logx(cfg.log, f"AVISO: no se pudo restaurar {sha}; se empieza de cero")
        revertir(cfg.proyecto)
        return False
    _, lista, _ = run_git(cfg.proyecto, "stash", "list", "--format=%H")
    hashes = lista.split()
    if sha in hashes:
        run_git(cfg.proyecto, "stash", "drop", "-q", f"stash@{{{hashes.index(sha)}}}")
    logx(cfg.log, f"REANUDANDO verificación de '{tarea}': no se llama al agente")
    return True


def _conservar_bloqueada(cfg, fecha_run, iteracion, tarea):
    """Saves a blocked task's work before it is discarded.

    Returns the branch or stash holding it, "" if there was no work, or None
    if it could not be saved: the caller must not discard anything then.
    """
    cambios = loop_git.cambios_pendientes(cfg.proyecto)
    if not cambios:
        return ""
    rama_actual = cfg.rama_tarea
    destino = f"dedalo/bloqueadas/{fecha_run}/t{iteracion}"
    if checkout(cfg.proyecto, destino, crear=True) == 0:
        if commit_tarea(cfg.proyecto, cambios, "dedalo: bloqueada: " + tarea[:40],
                        tarea) == 0:
            return destino
        checkout(cfg.proyecto, rama_actual)
        borrar_rama(cfg.proyecto, destino, fuerza=True)
    return loop_git.guardar_parcial(
        cfg.proyecto, f"dedalo {rama_actual}: bloqueada ({tarea[:40]})")


def _commit_memoria(cfg, tarea, iteracion):
    """Commits plan marks and lessons on the run branch.

    `_marcar` and `registrar_leccion` run after the task commit, so without
    this the remote plan keeps every task as pending and the working tree
    stays dirty after a successful run.
    """
    archivos = []
    rutas_memoria = [cfg.plan_md, cfg.lecciones]
    if pide_contexto(tarea, _bloque_tarea(cfg.plan_md, tarea)):
        rutas_memoria.append(cfg.contexto)
    for ruta in rutas_memoria:
        if os.path.exists(ruta):
            archivos.append(os.path.relpath(ruta, cfg.proyecto))
    if not archivos:
        return
    rc, salida, _ = run_git(cfg.proyecto, "status", "--porcelain", "--",
                            *archivos)
    if rc != 0 or not salida.strip():
        return
    asunto = f"dedalo: plan y lecciones (iter {iteracion})"
    if commit_tarea(cfg.proyecto, archivos, asunto, tarea) == 0:
        logx(cfg.log, f"memoria commiteada: {asunto}")
        print(f"[dedalo] ✔ commit: {asunto}")


def _resumen_bloqueadas(cfg):
    """Summary lines of the [B] tasks in plan.md with their last reason.

    The reason is looked up in `incidencias.jsonl` (last incident per task), so
    the closing answers "what was left undone and why" without digging into the log."""
    try:
        p = Plan(cfg.plan_md)
        p.cargar()
        bloqueadas = [t["texto"] for t in p.tareas
                      if t["estado"] == "bloqueada"]
    except Exception:
        bloqueadas = []
    try:
        manuales = p.manuales
    except Exception:  # noqa: BLE001
        manuales = []
    extra = ["", "== TAREAS PARA UNA PERSONA ==",
             *[f"- [M] {t}" for t in manuales]] if manuales else []
    if not bloqueadas:
        return extra
    motivos = {}
    for li in _leer(cfg.incidencias).splitlines():
        try:
            d = json.loads(li)
        except ValueError:
            continue
        if d.get("tarea"):
            motivos[d["tarea"]] = d.get("motivo", "")
    lineas = ["", "== TAREAS SIN COMPLETAR =="]
    for t in bloqueadas:
        m = motivos.get(t, "")
        lineas.append(f"- [B] {t}" + (f" — {m}" if m else ""))
    return lineas + extra


























def run(cfg):
    """Full loop; returns the exit code (0-9, like the script).

    Publishes `estado_loop.json` for observers and always closes it with the
    final state, whichever of the many return paths the run takes."""
    try:
        cfg.vivo = estado_loop.EstadoLoop(
            cfg.proyecto, cfg.max_iter, cfg.max_reintentos,
            agente=cfg.agente_tarea, revisor=cfg.agente_revisor)
    except Exception:  # noqa: BLE001 — observing must never stop the loop
        cfg.vivo = estado_loop.NULO
    rc = 1
    try:
        rc = _run(cfg)
        return rc
    finally:
        if getattr(cfg, "aislamiento", None) is not None:
            devueltas = cfg.aislamiento.terminar()
            if devueltas:
                logx(cfg.log, "AISLADO: sesión renovada de vuelta a tu home: "
                              + ", ".join(devueltas))
            if cfg.aislamiento.proxy.bloqueados:
                logx(cfg.log, "AISLADO: conexiones bloqueadas: "
                              + ", ".join(sorted(set(cfg.aislamiento.proxy.bloqueados))[:20]))
        if cfg.rama_tarea:
            # Any abort mid-task (quota, judge, auth, exception): stash the
            # partial work and return to the run branch.
            _parar_limpio(cfg, _motivo_aborto(cfg) or f"rc={rc}")
        cfg.vivo.terminar(rc, "" if rc == 0 else _motivo_aborto(cfg))


def _motivo_aborto(cfg):
    """Last 'ABORTADO: …' line of the log, for the observers."""
    for linea in reversed(_leer(cfg.log).splitlines()[-60:]):
        if "ABORTADO:" in linea:
            return linea.split("ABORTADO:", 1)[1].strip()
    return ""








def _run(cfg):
    _proteger_salidas()
    _RECHAZO_MOTIVO["txt"] = ""
    _instalar_senales(cfg)

    # Autodetection: "auto" and empty = first available agent.
    if not cfg.agente_tarea or cfg.agente_tarea == "auto":
        cfg.agente_tarea = detectar_agente(cfg)
        if not cfg.agente_tarea:
            mensaje(cfg, "[dedalo] ✗ No se encontró ningún agente "
                         "(opencode, codex, claude).")
            return 2
        print(f"[dedalo] Agente autodetectado: {cfg.agente_tarea}")

    if not agente_ok(cfg.agente_tarea, cfg):
        binario = cli_agente(cfg.agente_tarea, cfg)
        cli_env = cfg.agente_tarea.upper()
        mensaje(cfg, f"[dedalo] ✗✗ agente '{cfg.agente_tarea}' no "
                     f"encontrado (busqué '{binario}'). Instálalo o configura "
                     f"el PATH (o CLI_{cli_env}) y relanza.")
        logx(cfg.log, f"ABORTADO: agente no disponible ({cfg.agente_tarea})")
        _notificar(cfg, "error", detalle=f"agente no disponible: {cfg.agente_tarea}")
        _incidencia(cfg, "aborto_agente",
                    f"agente '{cfg.agente_tarea}' no disponible en el PATH")
        return 2

    cfg.revisor = elegir_revisor(cfg)
    usa_codex = "codex" in (cfg.agente_tarea, cfg.revisor,
                            cfg.environ.get("AGENTE_JUEZ", ""))
    if usa_codex and cfg.environ.get("CODEX_SIN_SANDBOX", "") != "1":
        ok_sb, detalle_sb = codex_cli.sandbox_funciona(
            cli_agente("codex", cfg), cfg.environ, cfg.proyecto)
        if not ok_sb:
            mensaje(cfg, f"[dedalo] ✗✗ {codex_cli.MENSAJE_SANDBOX_ROTO}. "
                         f"Detalle: {detalle_sb}")
            logx(cfg.log, "ABORTADO: sandbox de Codex bloqueado (bwrap)")
            _notificar(cfg, "error", detalle="sandbox de Codex bloqueado (bwrap)")
            _incidencia(cfg, "aborto_sandbox", codex_cli.MENSAJE_SANDBOX_ROTO)
            return 10
    inicio_run = time.time()
    if cfg.origen != "gui":
        _notificar(cfg, "externo", origen=cfg.origen,
                   modelo_tarea=cfg.modelo_tarea or "auto",
                   modelo_revisor=cfg.modelo_revisor or "ninguno")
    logx(cfg.log,
         f"== DEDALO INICIADO (agente={cfg.agente_tarea}, "
         f"modelo={cfg.modelo_tarea}, revisor={cfg.revisor or 'ninguno'}, "
         f"modelo_rev={cfg.modelo_revisor}, dual={cfg.revision_dual}, "
         f"manual={cfg.revision_manual}, "
         f"max_iter={cfg.max_iter}, "
         f"hasta={cfg.hasta or 'sin limite'}, base={cfg.rama_base}, "
         f"costo_max={cfg.max_costo}) ==")
    rc_aislar = preparar_aislamiento(cfg)
    if rc_aislar is not None:
        return rc_aislar
    if cfg.environ.get("DEDALO_TRAS_MEMORIA") == "1":
        logx(cfg.log, "REANUDADO tras falta de memoria (systemd-oomd mató el motor): "
                      "relanzado solo una vez, con CARGO_BUILD_JOBS=1")
        _notificar(cfg, "error", detalle="el loop murió por falta de memoria y "
                                         "se relanzó solo, con compilación ligera")

    print(f"[dedalo] Agente de tarea: {cfg.agente_tarea}"
          + (f" ({cfg.modelo_tarea})" if cfg.modelo_tarea else ""))
    print(f"[dedalo] Revisor dual:    {cfg.revisor or 'NINGUNO'}"
          + (f" ({cfg.modelo_revisor})" if cfg.modelo_revisor else "")
          + f" (dual={cfg.revision_dual})")

    print("[dedalo] Comprobando internet…")
    if not net.hay_internet():
        print("[dedalo] ✗ SIN INTERNET. Los modelos IA no pueden "
              "responder; abortando.")
        logx(cfg.log, "ABORTADO: sin internet")
        _notificar(cfg, "error", detalle="sin conexión a internet")
        _incidencia(cfg, "aborto_internet", "sin conexión a internet")
        return 4
    logx(cfg.log, "Internet OK")

    if not consentimiento.concedido(cfg.proyecto, cfg.environ):
        fichas = consentimiento.ficheros(cfg.proyecto)
        mensaje(cfg, "[dedalo] ⚠ El gate va a ejecutar código del repo SIN "
                     "sandbox: " + ", ".join(fichas))
        if sys.stdin is not None and sys.stdin.isatty():
            try:
                resp = input("[dedalo] ¿Confiar y ejecutar el gate? [y/N] ")
            except EOFError:
                resp = ""
            if resp.strip().lower() in ("y", "yes", "s", "si", "sí"):
                consentimiento.confiar(cfg.proyecto)
                logx(cfg.log, "GATE: checks aprobados por el usuario")
            else:
                mensaje(cfg, "[dedalo] ✗ gate no aprobado; abortando.")
                logx(cfg.log, "ABORTADO: gate_checks sin consentimiento")
                _notificar(cfg, "error", detalle="gate_checks sin consentimiento")
                _incidencia(cfg, "aborto_consentimiento",
                            "el usuario no aprobó los gate_checks")
                return 3
        else:
            print(f"[dedalo] ✗ gate_checks sin consentimiento (sin terminal). "
                  f"Aprueba con {consentimiento.CONSENT_ENV}=1 o desde la GUI.")
            logx(cfg.log, "ABORTADO: gate_checks sin consentimiento")
            _notificar(cfg, "error", detalle="gate_checks sin consentimiento (no interactivo)")
            _incidencia(cfg, "aborto_consentimiento",
                        "gate_checks sin consentimiento (no interactivo)")
            return 3

    if not _recuperar_tras_muerte(cfg):
        return 1

    sucios = loop_git.cambios_pendientes(cfg.proyecto)
    if sucios:
        lista = ", ".join(sucios[:8]) + (" …" if len(sucios) > 8 else "")
        mensaje(cfg, "[dedalo] ✗ hay cambios sin commitear en el proyecto: "
                     f"{lista}. Haz commit o `git stash -u` y relanza (si no, "
                     "se mezclarían con el trabajo de la primera tarea).")
        logx(cfg.log, f"ABORTADO: árbol sucio ({lista})")
        _notificar(cfg, "error", detalle="cambios sin commitear en el proyecto")
        _incidencia(cfg, "aborto_arbol_sucio", f"cambios sin commitear: {lista}")
        return 1

    # Continue an interrupted run: its branch is ahead of the base and its
    # tasks are [x] there. Starting again from the base redid all of them.
    desde = cfg.rama_base  # branch the new run starts from
    if cfg.retomar:
        previa = loop_git.ultima_rama_run(cfg.proyecto, cfg.rama_base)
        if previa:
            _, n, _ = run_git(cfg.proyecto, "rev-list", "--count",
                              f"{cfg.rama_base}..{previa}")
            if checkout(cfg.proyecto, previa) == 0:
                logx(cfg.log, f"RETOMANDO desde {previa} ({n.strip()} commits "
                              f"aún no integrados en {cfg.rama_base}); "
                              "RETOMAR=0 para empezar desde la base")
                print(f"[dedalo] ↻ Retomando la ejecución anterior: {previa}")
                desde = previa

    cfg.lanzador_gate = _lanzador_gate(cfg)
    _avisar_comandos_no_permitidos(cfg)
    extra = [x for x in cfg.environ.get("PROTEGIDOS", "").split(",") if x.strip()]
    for aviso in avisos_intocables(_leer(cfg.plan_md), extra):
        logx(cfg.log, f"AVISO: {aviso}")
    dir_gate = backup_gate(cfg)
    from .plan import validar_claves
    errores_plan = validar_claves(_leer(cfg.plan_md))
    if grafo.con_dependencias(_leer(cfg.plan_md)):
        errores_plan += grafo.validar(_leer(cfg.plan_md))["errores"]
    errores_plan += gates_invalidos(cfg.proyecto, cfg.plan_md)
    if errores_plan:
        mensaje(cfg, "[dedalo] ✗ plan.md tiene claves de tarea no válidas:\n  "
                     + "\n  ".join(errores_plan))
        logx(cfg.log, f"ABORTADO: plan inválido: {'; '.join(errores_plan)[:400]}")
        _incidencia(cfg, "aborto_plan", "; ".join(errores_plan))
        return 1
    print("[dedalo] Baseline: gate.sh...")
    poco = despierto.espacio_insuficiente(cfg.proyecto, cfg.environ)
    if poco:
        consejo = despierto.consejo_espacio(cfg.proyecto)
        mensaje(cfg, f"[dedalo] ✗ poco espacio en disco: {poco}. {consejo}")
        logx(cfg.log, f"ABORTADO: poco espacio en disco ({poco})")
        _notificar(cfg, "error", detalle=f"poco espacio en disco: {poco}")
        _incidencia(cfg, "aborto_sin_espacio", poco)
        return 10
    rc_base, base_out = _run_gate(cfg, "")
    cfg.tolerados = set()
    if rc_base != 0:
        salida_base = _leer(base_out)
        _guardar_gate_ultimo(cfg, salida_base)
        fallidos = checks_fallidos(salida_base)
        detalle = (", ".join(fallidos) or "sin detalle") + " — " + \
            _resumen_gate(salida_base, 400)
        p = Plan(cfg.plan_md)
        p.cargar()
        hechas = p.conteo()[1]
        if (cfg.baseline != "estricto" and hechas == 0 and fallidos
                and "98_criterio" not in fallidos):
            cfg.tolerados = set(fallidos)
            logx(cfg.log, "AVISO: baseline rojo en un proyecto sin tareas hechas; "
                          f"se toleran ({', '.join(fallidos)}) hasta que pasen. "
                          "Una tarea solo falla si rompe otro check. "
                          "BASELINE=estricto para abortar.")
            _incidencia(cfg, "baseline_tolerado", detalle)
        else:
            print(f"El repo NO pasa la verificación baseline: {detalle}\nCorrige y relanza.")
            logx(cfg.log, f"ABORTADO: baseline falló: {detalle}")
            _notificar(cfg, "error",
                       detalle=f"el repo no pasa el gate baseline: {detalle}")
            _incidencia(cfg, "aborto_baseline", f"baseline falló: {detalle}")
            return 1
    else:
        logx(cfg.log, "Baseline GATE OK")
        guardar_path_del_baseline(cfg)
    try:
        if base_out:
            os.unlink(base_out)
    except OSError:
        pass
    cfg.vivo.corriendo(cfg.agente_tarea, cfg.revisor)

    _mapear(cfg)
    if os.path.exists(cfg.mapa) and os.path.getsize(cfg.mapa) > 0:
        logx(cfg.log, "mapeo.txt regenerado")
    else:
        print("[dedalo] ⚠ no se pudo generar mapeo.txt")

    rama_run = rama_run_nombre()
    rama_trabajo, msgs = preparar_ramas(cfg.proyecto, desde,
                                        rama_run, cfg.rama_trabajo)
    for m in msgs:
        print(m)
    if rama_trabajo is None:
        logx(cfg.log, "ABORTADO: no se pudo crear la rama base")
        _notificar(cfg, "error", detalle="no se pudo crear la rama base")
        _incidencia(cfg, "aborto_rama", "no se pudo crear la rama base")
        return 1
    logx(cfg.log, f"Rama base: {rama_run}")
    cfg.rama_run = rama_run
    # The working branch only receives the final integration. Staying on it
    # made the first task come from its stale plan.md (a finished task redone).
    checkout(cfg.proyecto, rama_run)
    if cfg.rama_trabajo and cfg.rama_trabajo != rama_run:
        logx(cfg.log, f"Rama de trabajo: {rama_trabajo}")
    else:
        logx(cfg.log, f"Rama de trabajo (default): {rama_trabajo}")

    iteracion = 0
    costo_total = "0.00"
    detener_por_plan = False
    if cfg.max_agentes > 1:
        rc_par = _bucle_paralelo(cfg, rama_run, usa_codex, dir_gate)
        if rc_par is not None:
            return rc_par
        iteracion = cfg.max_iter  # the lanes did the work: go to the end of the run
    while iteracion < cfg.max_iter:
        if hora_limite(cfg.hasta):
            logx(cfg.log, f"Hora límite ({cfg.hasta}) alcanzada.")
            print("[dedalo] ⏰ Hora límite alcanzada.")
            break
        if cfg.max_costo > 0 and float(costo_total) >= cfg.max_costo:
            logx(cfg.log, f"Presupuesto agotado ({costo_total}/"
                          f"{cfg.max_costo} USD).")
            print(f"[dedalo] 💸 Presupuesto agotado ({costo_total}/"
                  f"{cfg.max_costo} USD).")
            _notificar(cfg, "error", detalle="presupuesto agotado")
            break
        if not net.hay_internet():
            logx(cfg.log, "SIN INTERNET: loop detenido para no lanzar tareas "
                          "sin modelo disponible.")
            print("[dedalo] ✗ SIN INTERNET. Deteniendo el loop "
                  "(los modelos IA no responden).")
            _notificar(cfg, "error", detalle="sin internet (loop detenido)")
            break

        if iteracion and sys.platform.startswith("linux"):
            # Dev servers, watchers or daemons an agent left running (some open
            # their own session) kept eating memory into the next iteration.
            sobrantes = loop_proceso.limpiar_procesos_sobrantes()
            if sobrantes:
                logx(cfg.log, f"Procesos sobrantes de la iteración {iteracion} "
                              f"terminados: {len(sobrantes)} (pids "
                              f"{', '.join(map(str, sobrantes[:10]))})")
        if _pausas_antes_de_tarea(cfg, iteracion):
            break
        poco = despierto.espacio_insuficiente(cfg.proyecto, cfg.environ)
        if poco:
            # Before the agent works: a full disk later discards the task's work.
            consejo = despierto.consejo_espacio(cfg.proyecto)
            mensaje(cfg, f"[dedalo] ✗ poco espacio en disco: {poco}. {consejo}")
            logx(cfg.log, f"DETENIDO: poco espacio en disco antes de la tarea ({poco})")
            _notificar(cfg, "error", detalle=f"poco espacio en disco: {poco}")
            _incidencia(cfg, "aborto_sin_espacio", poco)
            break

        tarea = siguiente_tarea(cfg)
        if tarea is None:
            reintentos = reintentar_bloqueadas(cfg)
            if reintentos:
                # Each task gets one extra attempt at most: the iteration
                # budget grows by exactly that much.
                cfg.max_iter += reintentos
                _commit_memoria(cfg, "reintento de bloqueadas", iteracion)
                tarea = siguiente_tarea(cfg)
        if tarea is None:
            logx(cfg.log, f"No quedan tareas pendientes en "
                          f"{os.path.basename(cfg.plan_md)}.")
            print("[dedalo] ✔ No quedan tareas pendientes.")
            break

        iteracion += 1
        costo_iter = "0.00"
        # Per-task agent/model/reviewer from plan.md, back to the project's
        # values for the next task.
        if not hasattr(cfg, "_por_defecto"):
            cfg._por_defecto = (cfg.agente_tarea, cfg.modelo_tarea, cfg.revisor,
                                cfg.modelo_revisor)
        cfg.agente_tarea, cfg.modelo_tarea, cfg.revisor, cfg.modelo_revisor = cfg._por_defecto
        claves = claves_tarea(cfg.plan_md, tarea)
        if claves:
            cfg.agente_tarea, cfg.modelo_tarea = agente_para(
                claves, (cfg.agente_tarea, cfg.modelo_tarea), pesos_del_proyecto(cfg.environ))
            if claves.get("revisor") and claves["revisor"] != "auto":
                cfg.revisor = claves["revisor"]
                cfg.modelo_revisor = ""
            if claves.get("modelo_revisor"):
                cfg.modelo_revisor = claves["modelo_revisor"]
            logx(cfg.log, f"Tarea con claves propias: agente={cfg.agente_tarea}"
                          f"{'/' + cfg.modelo_tarea if cfg.modelo_tarea else ''}, "
                          f"revisor={cfg.revisor or 'ninguno'}")
        if cfg.revision_cruzada and cfg.revisor and not (claves.get("revisor")
                                                         or claves.get("modelo_revisor")):
            revisor, nota = loop_agentes.revisor_cruzado(
                cfg, cfg.agente_tarea, cfg.modelo_tarea, cfg.revisor, cfg.modelo_revisor)
            if revisor != cfg.revisor:
                cfg.revisor, cfg.modelo_revisor = revisor, ""
            if nota:
                logx(cfg.log, nota)
        cfg.gate_sel, cfg.gate_extra = gate_de_tarea(cfg.plan_md, tarea, claves)
        if cfg.gate_sel or cfg.gate_extra:
            cfg.gate_parcial = True
            logx(cfg.log, "Gate de esta tarea: "
                          + (f"checks {cfg.gate_sel}" if cfg.gate_sel else "completo")
                          + (f" + «{cfg.gate_extra}»" if cfg.gate_extra else ""))
        fecha_run = rama_run.split("/")[1]
        rama_tarea = f"dedalo/tareas/{fecha_run}/t{iteracion}"
        criterio = criterio_tarea(cfg.plan_md, tarea) or ""
        logx(cfg.log, f"== Iteración {iteracion}: {tarea} (rama {rama_tarea})"
                      + (f" | criterio: {criterio}" if criterio else "") + " ==")
        print(f"[dedalo] [{iteracion}/{cfg.max_iter}] {tarea} -> {rama_tarea}")
        cfg.vivo.nueva_tarea(iteracion, tarea, criterio)
        if criterio:
            print(f"[dedalo]   criterio: {criterio}")

        checkout(cfg.proyecto, rama_run)
        if rama_existe(cfg.proyecto, rama_tarea):
            _, actual, _ = run_git(cfg.proyecto, "branch", "--show-current")
            if actual.strip() != rama_tarea:
                borrar_rama(cfg.proyecto, rama_tarea, fuerza=True)
                print(f"[dedalo] ⚠ rama huérfana {rama_tarea} eliminada "
                      "(run anterior)")
        checkout(cfg.proyecto, rama_tarea, crear=True, desde=rama_run)
        cfg.rama_tarea = rama_tarea
        cfg.tarea_actual = tarea
        pendientes_antes = _tareas_pendientes(cfg.plan_md)
        cfg.criterio_actual = criterio
        cfg.verificar_al_reanudar = False

        before = cfg.tmp("before")
        after = cfg.tmp("after")
        out = cfg.tmp("out")
        snapshot(cfg.proyecto, before)
        ignoradas_antes = loop_git.ignoradas_presentes(cfg.proyecto)
        verificacion_restaurada = _restaurar_verificacion(cfg, tarea, criterio)
        hecho = 0
        gate_out = None
        gate_salida = ""
        resultado_revision = "no_ejecutado"
        commit_msg = ""
        cfg.ultimo_motivo = None

        # Feedback for the NEXT attempt: set at the end of a failed attempt
        # (gate, reviewer, manual review...) and consumed by the next prompt.
        # It used to be reset at the top of every attempt, so none of it ever
        # reached the agent.
        pre = ""
        nota = cfg.environ.get("DEDALO_RESPALDO_NOTA", "")
        if nota and iteracion == 1:
            pre = nota + " "
        pista = tomar_pista(cfg.proyecto, tarea)
        if pista:
            logx(cfg.log, f"PISTA del usuario para esta tarea: {pista[:200]}")
            pre += f"PISTA DEL USUARIO (tenla en cuenta antes que nada): {pista} "
        fallos_gate = []  # "[GATE] ✗" lines of failed attempts, for lecciones.md
        detalle_gate = ""  # error lines of the last failed gate (for the lesson)
        checks_gate = []
        fallos_agente = 0  # attempts where the agent failed without changes
        st = EstadoTarea(
            after=after, before=before, checks_gate=checks_gate, costo_iter=costo_iter,
            criterio=criterio, detalle_gate=detalle_gate, dir_gate=dir_gate,
            fallos_agente=fallos_agente, fallos_gate=fallos_gate, gate_out=gate_out,
            gate_salida=gate_salida, hecho=hecho, ignoradas_antes=ignoradas_antes,
            iteracion=iteracion, out=out, pre=pre, rama_run=rama_run, rama_tarea=rama_tarea,
            resultado_revision=resultado_revision, tarea=tarea, usa_codex=usa_codex,
            verificacion_restaurada=verificacion_restaurada)
        _rc_abortar = ejecutar_tarea(cfg, st)
        if _rc_abortar is not None:
            return _rc_abortar
        (checks_gate, costo_iter, detalle_gate, fallos_agente, fallos_gate, gate_out, gate_salida, hecho, motivo, nuevos, pre, rc, resultado_revision) = (
            st.checks_gate, st.costo_iter, st.detalle_gate, st.fallos_agente, st.fallos_gate, st.gate_out, st.gate_salida, st.hecho, st.motivo, st.nuevos, st.pre, st.rc, st.resultado_revision)

        logx(cfg.log, f"Costo iteración {iteracion}: {costo_iter} USD")
        snapshot(cfg.proyecto, after)

        if hecho == 1:
            cfg.vivo.fase("Commit")
            nuevos, _b = cambios_entre(before, after)
            if nuevos:
                subj = "dedalo: " + tarea[:40]
                rc_c = commit_tarea(cfg.proyecto, nuevos, subj, tarea)
                if rc_c == 0:
                    commit_msg = subj
                    logx(cfg.log, f"commit en {rama_tarea}: {subj}")
                    print(f"[dedalo] ✔ commit: {subj}")
                    if loop_git.OMITIDAS_IGNORADAS:
                        omitidas = ", ".join(loop_git.OMITIDAS_IGNORADAS[:8])
                        logx(cfg.log, f"AVISO: no se commitean rutas nuevas "
                                      f"ignoradas por .gitignore: {omitidas}")
                else:
                    # Never mark a task done whose work is not committed: it
                    # stayed loose in the tree and leaked into later tasks.
                    detalle = loop_git.ULTIMO_ERROR["git"] or "sin detalle"
                    cfg.rama_tarea = ""  # changes stay on the branch, untouched
                    logx(cfg.log, f"ABORTADO: commit falló en {rama_tarea} "
                                  f"(rc={rc_c}): {detalle}")
                    mensaje(cfg, f"[dedalo] ✗✗ no se pudo commitear la tarea "
                                 f"en {rama_tarea}: {detalle}. Los cambios "
                                 "quedan en la rama sin tocar.")
                    _incidencia(cfg, "aborto_commit", detalle, tarea=tarea,
                                iteracion=iteracion, rama=rama_tarea)
                    _notificar(cfg, "error", detalle=f"commit falló: {detalle}")
                    return 9
            else:
                logx(cfg.log, "tarea completada sin cambios nuevos")
                print("[dedalo] ✔ tarea completada sin cambios nuevos")

            pr_ok = True
            if getattr(cfg, "modo_pr", False):
                pr_ok = _ciclo_pr(cfg, st, tarea, rama_tarea, iteracion)
            if not pr_ok:
                # The PR stays open with the work; the task waits for a person.
                checkout(cfg.proyecto, rama_run)
                _marcar(cfg, "B", tarea)
                cfg.vivo.cerrar_tarea("bloqueada")
                logx(cfg.log, f"tarea BLOQUEADA por el CI del pull request: {tarea} "
                              f"(rama {rama_tarea} con su PR abierto)")
                _incidencia(cfg, "ci_pr", cfg.ultimo_pr or "CI del PR en rojo o sin terminar",
                            tarea=tarea, iteracion=iteracion, rama=rama_tarea)
                registrar_leccion(cfg.lecciones, f"CI del PR: {tarea}",
                                  "El CI del pull request no quedó en verde.",
                                  cfg.ultimo_pr or "sin detalle",
                                  "Revisa el PR y el log del CI; corrígelo a mano o en otra tarea.")
            elif (checkout(cfg.proyecto, rama_run) == 0
                    and merge_ff(cfg.proyecto, rama_tarea) == 0):
                borrar_rama(cfg.proyecto, rama_tarea)
                logx(cfg.log, f"mergeada {rama_tarea} -> {rama_run}")
                _mapear(cfg)
                logx(cfg.log, f"mapeo.txt actualizado tras {tarea}")
                _marcar(cfg, "x", tarea)
                cfg.vivo.resultado("Commit", True, commit_msg or
                                   "sin cambios nuevos")
                cfg.vivo.cerrar_tarea("hecha")
                if fallos_gate:
                    # Kept short: lecciones.md goes into every later prompt.
                    como = (" con `" + cfg.lanzador_gate + " --solo "
                            + (checks_gate[0] if checks_gate else "<check>")
                            + "`" if cfg.lanzador_gate else "")
                    registrar_leccion(
                        cfg.lecciones, f"Corregida en reintento: {tarea}",
                        "El gate falló antes de pasar: "
                        + ("; ".join(dict.fromkeys(fallos_gate))[:200]),
                        (detalle_gate or "sin detalle")[:600],
                        "Evita exactamente ese fallo y compruébalo"
                        f"{como} antes de terminar"
                        + (f" ({', '.join(checks_gate)})" if checks_gate else "")
                        + ".")
                    logx(cfg.log, "lección registrada (gate corregido en reintento)")
                _notificar(cfg, "tarea", tarea=tarea, iteracion=iteracion,
                           rama=rama_run,
                           commit=(f"\nCommit: `{commit_msg}`"
                                   if commit_msg else ""))
            else:
                mensaje(cfg, f"[dedalo] ⚠ merge fallido; rama {rama_tarea} "
                             "conservada y tarea marcada [B].")
                _marcar(cfg, "B", tarea)
                cfg.vivo.resultado("Commit", False, "merge fallido")
                cfg.vivo.cerrar_tarea("bloqueada")
                _incidencia(cfg, "merge_fail",
                            f"git merge --ff-only {rama_tarea} -> {rama_run} "
                            "falló; rama conservada",
                            tarea=tarea, iteracion=iteracion, rama=rama_tarea)
                registrar_leccion(
                    cfg.lecciones, f"Merge fallido: {tarea}",
                    f"git merge --ff-only {rama_tarea} -> {rama_run} falló; "
                    "rama conservada.",
                    "La rama de la tarea sigue en "
                    f"{rama_tarea}; revisar conflictos o historial.",
                    "Resolver el merge manualmente o ajustar la base si es "
                    "necesario.")
                logx(cfg.log, "lección registrada (merge fallido)")
        else:
            conservada = _conservar_bloqueada(cfg, fecha_run, iteracion, tarea)
            if conservada is None:
                detalle = loop_git.ULTIMO_ERROR["git"] or "sin detalle"
                logx(cfg.log, f"ABORTADO: no se pudo conservar el trabajo de "
                              f"'{tarea}' ({detalle}); queda sin tocar")
                _incidencia(cfg, "aborto_sin_guardar", detalle, tarea=tarea,
                            iteracion=iteracion, rama=rama_tarea)
                cfg.rama_tarea = ""
                return 9
            if conservada:
                logx(cfg.log, f"Trabajo de la tarea bloqueada conservado en "
                              f"{conservada}")
            checkout(cfg.proyecto, rama_run)
            borrar_rama(cfg.proyecto, rama_tarea, fuerza=True)
            revertir(cfg.proyecto)
            _marcar(cfg, "B", tarea)
            cfg.vivo.cerrar_tarea("bloqueada")
            _notificar(cfg, "bloqueada", tarea=tarea)
            logx(cfg.log, f"tarea BLOQUEADA: {tarea} "
                          + (f"(trabajo en {conservada})" if conservada
                             else f"(rama {rama_tarea} sin cambios)"))
            print(f"[dedalo] ✗ tarea bloqueada tras {cfg.max_reintentos} "
                  "intentos. Marcada [B] en plan.md")
            motivo = cfg.ultimo_motivo or {}
            detalle = (
                f"{motivo.get('tipo', 'fallo')} en la iteración {iteracion}: "
                f"{motivo.get('motivo') or 'sin detalle'}"
                if motivo else
                f"gate.sh/revisor fallaron en la iteración {iteracion}.")
            if (motivo.get("tipo") not in SIN_REINTENTO
                    and tarea not in cfg.reintentadas):
                cfg.para_reintentar[tarea] = (motivo.get("motivo") or detalle,
                                              conservada or "")
            _incidencia(cfg, "bloqueada", detalle,
                        tarea=tarea, iteracion=iteracion, rama=rama_tarea)
            registrar_leccion(
                cfg.lecciones, f"Tarea bloqueada: {tarea}",
                "El agente no cumplió el criterio tras "
                f"{cfg.max_reintentos} intentos.",
                detalle,
                "Reformular la tarea en plan.md, dividirla en pasos más "
                "pequeños o revisar los criterios.")
            logx(cfg.log, "lección registrada en lecciones.md (tarea bloqueada)")
            if proxima_tarea(cfg.plan_md) is None:
                # Last pending task: retry now, before the iteration budget
                # (sized for the pending tasks) ends the run.
                cfg.max_iter += reintentar_bloqueadas(cfg)

        cfg.rama_tarea = ""
        nuevas = [t for t in _tareas_pendientes(cfg.plan_md)
                  if t not in pendientes_antes]
        _commit_memoria(cfg, tarea, iteracion)
        if nuevas:
            logx(cfg.log, f"PLAN AMPLIADO: {len(nuevas)} tarea(s) nueva(s) durante "
                          f"la iteración: {'; '.join(nuevas)[:400]}")
            _notificar(cfg, "plan_crecio", n=len(nuevas),
                       titulos="\n".join(f"• {t}" for t in nuevas[:10]))
            if cfg.pausar_si_crece:
                logx(cfg.log, "PAUSA: el plan creció; revísalo y relanza para continuar")
                print("[dedalo] ⏸ El plan creció: revísalo y relanza.")
                detener_por_plan = True

        try:
            if gate_out:
                os.unlink(gate_out)
        except OSError:
            pass

        costo_total = suma_coste(costo_total, costo_iter)
        logx(cfg.log, f"Costo estimado acumulado: {costo_total} USD")
        print(f"[dedalo] 💰 Costo estimado acumulado: {costo_total} USD")
        for f in (before, after, out, out + ".err"):
            try:
                os.unlink(f)
            except OSError:
                pass
        if detener_por_plan:
            break

    archivados = _archivar_cambios_terminados(cfg, rama_run)
    if archivados:
        logx(cfg.log, f"CAMBIOS archivados en ESPEC.md: {', '.join(archivados)}")

    # --- Integrate work into the destination branch (--trabajo different from run) ---
    if cfg.rama_trabajo and cfg.rama_trabajo != rama_run:
        print(f"[dedalo] Integrando {rama_run} -> {cfg.rama_trabajo}")
        donde = _destino_integracion(cfg)
        if donde != cfg.proyecto and loop_git.cambios_pendientes(donde):
            mensaje(cfg, f"[dedalo] ⚠ tu carpeta tiene cambios sin commitear: el trabajo "
                         f"queda en {rama_run}; intégralo con integrar_run")
        elif ((donde != cfg.proyecto or checkout(cfg.proyecto, cfg.rama_trabajo) == 0) and
                run_git(donde, "merge", "-q", "--no-ff", rama_run,
                        "-m", f"dedalo: integrar {rama_run}")[0] == 0):
            logx(cfg.log, f"integrado {rama_run} -> {cfg.rama_trabajo}")
        else:
            mensaje(cfg, f"[dedalo] ⚠ no se pudo integrar en "
                         f"{cfg.rama_trabajo}; el trabajo queda en {rama_run}")

    if cfg.push:
        asegurar_remote_origin(cfg)
        rc, url, _ = run_git(cfg.proyecto, "remote", "get-url", "origin")
        if rc == 0:
            push_rama = cfg.rama_trabajo or rama_run
            # Safeguard: never push the (protected) base branch by accident.
            if push_rama in (cfg.rama_base, "master", "main"):
                mensaje(cfg, f"[dedalo] ✗ push abortado: '{push_rama}' es la "
                             "rama base; el trabajo debe ir en una rama dedalo/*.")
                logx(cfg.log, f"push abortado: '{push_rama}' es rama base")
            else:
                # Visibility: make clear which remote it is pushed to before doing it.
                print(f"[dedalo] push → origin ({url.strip()}) rama "
                      f"{push_rama}")
                logx(cfg.log, f"push: origin ({url.strip()}) {push_rama}")
                if run_git(cfg.proyecto, "push", "-u", "origin", push_rama,
                           timeout=300)[0] == 0:
                    logx(cfg.log, f"push: origin/{push_rama}")
                    print(f"[dedalo] ✔ push OK: origin/{push_rama}")
                    print(f"[dedalo] abre el PR de {push_rama} -> "
                          f"{cfg.rama_base}")
                else:
                    mensaje(cfg, f"[dedalo] ⚠ falló el push a origin/"
                                 f"{push_rama}. El trabajo queda local.")
        else:
            mensaje(cfg, "[dedalo] ℹ sin remote origin (repo no creado). "
                         "Trabajo queda local.")

    aceptacion = escenarios.aplicables(cfg.proyecto, final=True) if iteracion else []
    if getattr(cfg, "gate_parcial", False) or aceptacion:
        # Tasks ran only part of the gate, or there are hidden acceptance
        # scenarios of the whole project: the run ends with the whole gate.
        cfg.gate_sel = cfg.gate_extra = ""
        cfg.gate_final = True  # untagged hidden scenarios run here
        rc_final, out_final = _run_gate(cfg, "")
        cfg.gate_final = False
        logx(cfg.log, "GATE FINAL completo: " + ("OK" if rc_final == 0 else
                      "FALLÓ (" + ", ".join(checks_fallidos(_leer(out_final))) + ")"))
        if aceptacion:
            logx(cfg.log, "ESCENARIOS OCULTOS de aceptación: "
                          + next((li.split("escenarios ocultos: ", 1)[1].split(" (")[0]
                                  for li in _leer(out_final).splitlines()
                                  if "escenarios ocultos: " in li), "sin resultado")
                          + " (detalle en .dedalo/estado/escenarios_ultimo.log)")
        if rc_final != 0:
            _notificar(cfg, "error", detalle="el gate completo final falló")

    # Branches whose work is already in the main line are noise (BUGS_CONOCIDOS
    # #3). Without a work branch the run branch IS the result: keep it.
    principal = cfg.rama_trabajo or cfg.rama_base
    borradas = loop_git.limpiar_ramas(
        cfg.proyecto, principal, conservar=() if cfg.rama_trabajo else (rama_run,))
    if borradas:
        logx(cfg.log, f"Ramas ya integradas en {principal} borradas: {len(borradas)}")

    print()
    resumen = _resumen_bloqueadas(cfg)
    if resumen:
        print("\n".join(resumen))
        _append_log(cfg, "\n".join(resumen))
    print("== RESUMEN (final de progreso.log) ==")
    print("\n".join(_leer(cfg.log).splitlines()[-25:]))
    logx(cfg.log, f"== DEDALO FINALIZADO (iter={iteracion}, "
                  f"rama={rama_run}, costo≈{costo_total}) ==")
    if cfg.origen != "gui":
        try:
            p_plan = Plan(cfg.plan_md)
            p_plan.cargar()
            pend, hechas, bloqueadas = p_plan.conteo()
        except Exception:  # noqa: BLE001
            pend = hechas = bloqueadas = 0
        _notificar(cfg, "fin", hechas=hechas, total=pend + hechas + bloqueadas,
                   coste=float(costo_total),
                   duracion_min=(time.time() - inicio_run) / 60.0)
    return 0


def _gh_api_owner(token):
    req = urllib.request.Request(
        "https://api.github.com/user",
        headers={"Authorization": f"Bearer {token}",
                 "User-Agent": "dedalo"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return (json.load(r) or {}).get("login") or ""
    except Exception:
        return ""


def _gh_api_crear_repo(owner, nombre, token):
    data = json.dumps({"name": nombre, "private": True,
                       "auto_init": False}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/user/repos", data=data,
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json",
                 "User-Agent": "dedalo"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return b"ssh_url" in r.read()
    except Exception:
        return False


def asegurar_remote_origin(cfg):
    """Port of _asegurar_remote_origin(): creates a GitHub repo if there is no
    origin (gh preferred, fallback GITHUB_TOKEN via API)."""
    rc, _, _ = run_git(cfg.proyecto, "remote", "get-url", "origin")
    if rc == 0:
        return
    nombre = os.path.basename(os.path.normpath(cfg.proyecto))
    env = cfg.environ
    if shutil.which("gh"):
        st = subprocess.run(["gh", "auth", "status"], capture_output=True,
                            env=env)
        if st.returncode == 0:
            owner = subprocess.run(["gh", "api", "user", "--jq", ".login"],
                                   capture_output=True, text=True,
                                   env=env).stdout.strip()
            if owner:
                crea = subprocess.run(
                    ["gh", "repo", "create", f"{owner}/{nombre}", "--private"],
                    capture_output=True, env=env)
                if crea.returncode == 0:
                    print(f"[dedalo] ✔ repo creado en GitHub: "
                          f"{owner}/{nombre}")
                    run_git(cfg.proyecto, "remote", "add", "origin",
                            f"https://github.com/{owner}/{nombre}.git")
                    logx(cfg.log, "repo creado y remote origin configurado: "
                                  f"https://github.com/{owner}/{nombre}.git")
                    return
            mensaje(cfg, "[dedalo] ⚠ no se pudo crear repo con gh "
                         "(respuesta API)")
    token = env.get("GITHUB_TOKEN", "") or ""
    if token:
        print(f"[dedalo] Creando repo GitHub: {nombre} ...")
        owner = _gh_api_owner(token)
        if owner and _gh_api_crear_repo(owner, nombre, token):
            url = f"git@github.com:{owner}/{nombre}.git"
            run_git(cfg.proyecto, "remote", "add", "origin", url)
            print(f"[dedalo] ✔ repo creado en GitHub: {owner}/{nombre}")
            logx(cfg.log, f"repo creado y remote origin configurado: {url}")
        else:
            mensaje(cfg, "[dedalo] ⚠ no se pudo crear repo (respuesta "
                         "API)")
    else:
        registrar_leccion(
            cfg.lecciones, "GitHub: remote origin ausente",
            "No hay gh autenticado ni GITHUB_TOKEN para crear repo "
            "automático.",
            "Crea el repo manualmente en GitHub y ejecuta: "
            "git remote add origin <url>",
            "Con gh autenticado o GITHUB_TOKEN, Dédalo crea el repo solo.")
        logx(cfg.log, "lección registrada: remote origin ausente (sin "
                      "credenciales)")


def _origen_decision(crudo):
    """Origin marker of the review decision file ("mcp", "gui" or "").

    The writer adds a `# origen=<quien>` line (GUI: `gui`, MCP tool: `mcp`).
    Files without a marker (older clients, manual writes) return "" and are
    treated as human, so the historical behavior is preserved."""
    for linea in crudo.splitlines()[1:]:
        linea = linea.strip()
        if linea.startswith("# origen="):
            return linea[len("# origen="):].strip().lower()
    return ""


def _motivo_rechazo(crudo):
    """REJECT reason: everything after the word REJECT, without the origin
    marker line (`# origen=...` and any other `#` bookkeeping line)."""
    lineas = crudo.splitlines()
    if not lineas or not lineas[0].strip().upper().startswith("REJECT"):
        return ""
    partes = [lineas[0].strip()[len("REJECT"):]]
    partes += [ln for ln in lineas[1:] if not ln.strip().startswith("#")]
    return "\n".join(partes).strip()


def _esperar_revision_manual(cfg, tarea, forzar=False):
    """Port of esperar_revision_manual(): returns 0 approved, 2 timeout,
    1 rejected (leaves the reason in _RECHAZO_MOTIVO), 4 no internet
    (aborts the run like the script's `exit 4`). `forzar`: wait even when
    manual review is off (high risk reported by the reviewer)."""
    if cfg.revision_manual != "1" and not forzar:
        return 0
    cfg.vivo.fase("Revisor", esperando_humano=True)
    dir_rev = rutas.dir_review(cfg.proyecto)
    os.makedirs(dir_rev, exist_ok=True)
    _, diff_all, _ = run_git(cfg.proyecto, "diff", "--stat")
    _, diff_full, _ = run_git(cfg.proyecto, "diff")
    with open(os.path.join(dir_rev, "diff.txt"), "w", encoding="utf-8") as f:
        f.write(diff_all + "\n" + diff_full)
    with open(os.path.join(dir_rev, "tarea.txt"), "w", encoding="utf-8") as f:
        f.write(tarea)
    with open(os.path.join(dir_rev, "waiting"), "w", encoding="utf-8") as f:
        f.write("waiting")
    print(f"[dedalo] ⏸ Esperando revisión manual en {dir_rev}...")
    logx(cfg.log, f"ESPERANDO REVISIÓN MANUAL: {tarea}")

    decision_path = os.path.join(dir_rev, "decision")
    esperado = 0
    while True:
        while not os.path.exists(decision_path):
            time.sleep(2)
            esperado += 2
            if esperado % 30 == 0 and not net.hay_internet():
                mensaje(cfg, "[dedalo] ✗ sin internet durante la revisión "
                             "manual: abortando.")
                logx(cfg.log, "ABORTADO: sin internet durante revisión manual")
                _notificar(cfg, "error", detalle="sin internet durante la revisión manual")
                for f in ("waiting", "decision"):
                    try:
                        os.unlink(os.path.join(dir_rev, f))
                    except OSError:
                        pass
                return 4
            if (cfg.timeout_revision_manual > 0
                    and esperado >= cfg.timeout_revision_manual):
                mensaje(cfg, f"[dedalo] ✗ timeout de revisión manual "
                             f"({cfg.timeout_revision_manual}s): tarea "
                             f"bloqueada.")
                logx(cfg.log, "REVISIÓN MANUAL: timeout sin respuesta")
                for f in ("waiting", "decision"):
                    try:
                        os.unlink(os.path.join(dir_rev, f))
                    except OSError:
                        pass
                return 2
        crudo = _leer(decision_path)
        origen = _origen_decision(crudo)
        if (crudo.strip().upper().startswith("APPROVE") and origen == "mcp"
                and cfg.revision_aprueba_agente != "1"):
            # Policy: an agent must not approve its own work. Ignore the
            # decision and keep waiting so a human can still approve in the GUI.
            mensaje(cfg, "[dedalo] ⚠ aprobación emitida por un agente ignorada "
                         "(política REVISION_APRUEBA_AGENTE=0); sigue esperando "
                         "aprobación humana.")
            logx(cfg.log, "REVISIÓN MANUAL: APROBACIÓN POR AGENTE IGNORADA "
                          "(política)")
            _incidencia(cfg, "revision_agente",
                        "aprobación por agente ignorada", tarea)
            for f in ("waiting", "decision"):
                try:
                    os.unlink(os.path.join(dir_rev, f))
                except OSError:
                    pass
            with open(os.path.join(dir_rev, "waiting"), "w",
                      encoding="utf-8") as f:
                f.write("waiting")
            continue
        break
    for f in ("waiting", "decision"):
        try:
            os.unlink(os.path.join(dir_rev, f))
        except OSError:
            pass
    quien = f"origen={origen}" if origen else "origen=humano"
    if crudo.startswith("APPROVE"):
        print("[dedalo] ✔ Diff aprobado manualmente")
        logx(cfg.log, f"REVISIÓN MANUAL: APROBADO ({quien})")
        return 0
    if crudo.startswith("REJECT"):
        motivo = _motivo_rechazo(crudo)
        print(f"[dedalo] ✗ Diff rechazado: {motivo}")
        logx(cfg.log, f"REVISIÓN MANUAL: RECHAZADO - {motivo} ({quien})")
        _RECHAZO_MOTIVO["txt"] = motivo
        return 1
    print(f"[dedalo] ⚠ Decisión desconocida: {crudo}")
    return 1


_LOCK = {"handle": None}


_RESETEO = re.compile(
    r"(?:resets?|try\s+again)\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?:\s*\(([^)]+)\))?", re.I)
ESPERAS_CUOTA = (300, 600, 1200, 2400, 3600)  # without a reset time
MARGEN_CUOTA = 120
CUOTA_INMEDIATA = 120  # seconds: a run this short after waking did no work


def pide_contexto(tarea, criterio):
    """Does the task or its criterion ask to update CONTEXTO.md?

    The prompt forbade it and the task commit skipped it (a CONTROL file), so a
    criterion like «CONTEXTO.md con los módulos nuevos» could never pass: the
    agent obeyed and the judge rejected it every time (MultiVoice, 2026-12-09).
    """
    return "contexto.md" in f"{tarea or ''} {criterio or ''}".lower()


def _bloque_tarea(plan_md, titulo):
    """Indented lines under the task `titulo` in plan.md, in any state.

    criterio_tarea() only sees pending tasks, and the memory commit runs after
    the task is marked done.
    """
    bloque, dentro = [], False
    for linea in _leer(plan_md).splitlines():
        m = re.match(r"- \[.\] (.*)$", linea)
        if m:
            dentro = m.group(1).strip() == (titulo or "").strip()
            continue
        if dentro and linea[:1] in (" ", "\t"):
            bloque.append(linea.strip())
        elif dentro and linea.strip():
            dentro = False
    return " ".join(bloque)


def archivos_protegidos(tarea, criterio):
    """Tail of the prompt's "do not edit" list.

    SECURITY.md is not a secret: when the task or its criterion asks for it,
    forbidding it made the agent write it elsewhere and the judge rejected the
    task twice (ARGUS, 2026-11-17). .env and endpoints.txt stay protected.
    """
    pedido = f"{tarea or ''} {criterio or ''}".lower()
    if "security.md" in pedido:
        return "endpoints.txt ni .env"
    return "endpoints.txt, .env ni SECURITY.md"


def segundos_hasta_reseteo(texto, ahora=None):
    """Seconds until the time in "resets 3:40am (America/Lima)" (claude) or
    "try again at 2:02 PM" (codex); None if absent."""
    m = _RESETEO.search(texto or "")
    if not m or not (m.group(2) or m.group(3)):
        return None
    hora, minuto = int(m.group(1)), int(m.group(2) or 0)
    sufijo = (m.group(3) or "").lower()
    if sufijo:
        if not 1 <= hora <= 12:
            return None
        hora = hora % 12 + (12 if sufijo == "pm" else 0)
    if hora > 23 or minuto > 59:
        return None
    try:
        zona = zoneinfo.ZoneInfo(m.group(4)) if m.group(4) else None
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        zona = None
    actual = (ahora or datetime.datetime.now(datetime.timezone.utc)).astimezone(zona)
    objetivo = actual.replace(hour=hora, minute=minuto, second=0, microsecond=0)
    if objetivo <= actual:
        objetivo += datetime.timedelta(days=1)
    return (objetivo - actual).total_seconds()


ULTIMO_PARCIAL = {"stash": "", "tarea": "", "agente": ""}


def cadena_respaldo(environ):
    """Ordered fallback chain [(agente_cli, modelo), …] from CADENA_RESPALDO."""
    try:
        datos = json.loads(environ.get("CADENA_RESPALDO", "") or "[]")
    except ValueError:
        return []
    cadena = []
    for e in datos if isinstance(datos, list) else []:
        if isinstance(e, dict) and e.get("agente_cli") in ("claude", "codex", "opencode"):
            cadena.append((e["agente_cli"], str(e.get("agente") or "")))
    return cadena


def _usar_agente(agente, modelo, nota=""):
    """Next Config reads os.environ: switch the task agent there."""
    os.environ["AGENTE_TAREA"] = agente
    os.environ["MODELO_TAREA"] = modelo
    if nota:
        os.environ["DEDALO_RESPALDO_NOTA"] = nota
    else:
        os.environ.pop("DEDALO_RESPALDO_NOTA", None)


def _correr_reanudando(cfg, nueva_cfg):
    """run(), and with `reanudar_tras_cuota` sleeps through quota stops.

    Each stop already left the repo clean and the next run continues from it,
    so waiting for the provider's reset is all that was missing. Without the
    option, a quota stop ends the process as before.
    """
    intento = 0
    seguidas = 0  # quota stops right after waking, in a row
    principal = (getattr(cfg, "agente_tarea", ""), getattr(cfg, "modelo_tarea", ""))
    cadena = [principal] + [e for e in cadena_respaldo(getattr(cfg, "environ", {}))
                            if e != principal]
    eslabon = 0
    while True:
        loop_agentes.ULTIMA_CUOTA["texto"] = ""
        ULTIMO_PARCIAL.update(stash="", tarea="", agente="")
        t0 = time.monotonic()
        rc = run(cfg)
        if rc == 5 and eslabon + 1 < len(cadena) and not hora_limite(cfg.hasta):
            # Fallback chain: on a quota stop go on with the next agent at once
            # instead of waiting for the provider (ARGUS 2026-11-28: Codex ran
            # out and the loop sat idle until someone switched it to Claude).
            eslabon += 1
            agente, modelo = cadena[eslabon]
            previo = cfg.agente_tarea
            nota = ""
            if ULTIMO_PARCIAL["stash"]:
                nota = (f"El agente anterior ({previo}) se quedó sin cuota a mitad de "
                        f"esta tarea; su trabajo parcial está en {ULTIMO_PARCIAL['stash']} "
                        f"(«git stash show -p {ULTIMO_PARCIAL['stash']}» para verlo, "
                        f"«git stash apply {ULTIMO_PARCIAL['stash']}» si te sirve).")
            logx(cfg.log, f"RESPALDO: {previo} sin cuota; sigue con {agente}"
                          + (f" ({modelo})" if modelo else ""))
            _notificar(cfg, "tokens", reanuda=f"\nSigue con {agente} (cadena de respaldo).")
            _usar_agente(agente, modelo, nota)
            cfg = nueva_cfg()
            continue
        if rc != 5 or not cfg.reanudar_tras_cuota or hora_limite(cfg.hasta):
            return rc
        if eslabon:
            # Whole chain out of quota: wait, then start again from the main agent.
            eslabon = 0
            _usar_agente(*principal)
        # A run that hits the quota again within seconds of waking did no work:
        # on ARGUS (2026-11-28) Codex kept saying "try again in a few minutes"
        # and the loop woke up 27 times. Those waits grow; a run that worked
        # for a while resets the count.
        seguidas = seguidas + 1 if intento and time.monotonic() - t0 < CUOTA_INMEDIATA else 0
        espera = segundos_hasta_reseteo(loop_agentes.ULTIMA_CUOTA["texto"])
        if espera is None:
            espera = ESPERAS_CUOTA[min(intento, len(ESPERAS_CUOTA) - 1)]
        else:
            espera += MARGEN_CUOTA
        if seguidas:
            espera = max(espera, ESPERAS_CUOTA[min(seguidas, len(ESPERAS_CUOTA) - 1)])
        cuando = time.strftime("%H:%M", time.localtime(time.time() + espera))
        nota = (f" (sigue sin cuota al reanudar, {seguidas + 1}ª vez seguida)"
                if seguidas else "")
        logx(cfg.log, f"ESPERANDO CUOTA: se reanuda a las {cuando}{nota}")
        print(f"[dedalo] ⏳ Sin cuota: se reanuda a las {cuando}{nota}")
        if seguidas in (0, 2):  # don't flood the phone with every retry
            _notificar(cfg, "tokens", reanuda=f"\nSe reanuda a las {cuando}.{nota}")
        time.sleep(espera)
        intento += 1
        cfg = nueva_cfg()










def main(argv=None):
    args = parse_args(argv)
    proyecto = None
    if os.environ.get("TRABAJO_AISLADO") == "1" and rutas.es_nuevo(os.getcwd()):
        original = os.getcwd()
        base = args.padre or os.environ.get("RAMA_BASE", "master") or "master"
        copia = preparar_copia(original, base)
        if copia:
            os.environ["DEDALO_COPIA"] = copia
            os.environ["DEDALO_CARPETA_USUARIO"] = original
            if os.path.isabs(args.plan or "") and os.path.realpath(args.plan).startswith(
                    os.path.realpath(original) + os.sep):
                args.plan = os.path.join(copia, os.path.relpath(args.plan, original))
            proyecto = copia
        else:
            print("[dedalo] ⚠ no se pudo preparar la copia de trabajo propia "
                  f"({rutas.dir_copia(original)}); el loop trabaja en tu carpeta")
    cfg = Config(args, proyecto=proyecto)
    if proyecto:
        logx(cfg.log, f"COPIA DE TRABAJO: el loop trabaja en {proyecto}; tu carpeta queda libre")
    if cfg.nombre:
        # Single-run guard: an exclusive lock held for the whole run. A second
        # engine for the same project (another GUI click, an MCP call or a
        # manual launch) cannot take it and aborts instead of duplicating work.
        handle = loops_estado.adquirir(cfg.nombre)
        if handle is None:
            print(f"[dedalo] ✗ Ya hay un bucle corriendo para '{cfg.nombre}'. "
                  f"Deténlo antes de lanzar otro.")
            logx(cfg.log, f"ABORTADO: ya hay un bucle en marcha ({cfg.nombre})")
            return 5
        _LOCK["handle"] = handle
        loops_estado.registrar(cfg.nombre, os.getpid(), origen=cfg.origen)
    try:
        with despierto.Inhibidor(f"loop de {cfg.nombre or os.path.basename(cfg.proyecto)}",
                                 cfg.environ) as inhibidor:
            if inhibidor.metodo:
                logx(cfg.log, f"El equipo no se suspenderá mientras corre el loop "
                              f"({inhibidor.metodo}; DEDALO_DESPIERTO=0 lo desactiva)")
            return _correr_reanudando(cfg, lambda: Config(args, proyecto=proyecto))
    finally:
        if cfg.nombre:
            loops_estado.olvidar(cfg.nombre)
        loops_estado.liberar(_LOCK.pop("handle", None))


from .loop_agentes import (  # noqa: E402,F401
    revisar_diff,
    run_agente,
    sin_autenticacion,
    tokens_agotados,
)
from .loop_carriles import (  # noqa: E402,F401 - moved out of loop.py
    COMPARTIDOS_CARRIL,
    REHACER_CONFLICTO,
    _bloquear_carril,
    _bucle_paralelo,
    _bucle_paralelo_dentro,
    _claves_en_carril,
    _correr_carril,
    _explicar_fuera_de_zona,
    _integrar_carril,
    _registrar_cambios,
    _tareas_nuevas_del_carril,
)
from .loop_ejecutor import (  # noqa: E402,F401 - moved out of loop.py
    CAMPOS_TAREA,
    EstadoTarea,
    ejecutar_tarea,
)
from .loop_entorno import (  # noqa: E402,F401 - moved out of loop.py
    DEPENDENCIAS,
    _ciclo_pr,
    _destino_integracion,
    _excluir_enlace,
    _siguiente_en_grupo,
    preparar_aislamiento,
    preparar_copia,
)

# Used by the modules split out of loop.py through dedalo._motor (`_m.<name>`).
from .loop_git import diff_para_revisor  # noqa: E402,F401
from .loop_plan_vivo import (  # noqa: E402,F401 - moved out of loop.py
    _TAREA_PENDIENTE,
    PAUSA_FASE,
    PROPUESTAS,
    TAREAS_NUEVAS,
    _bloques_pendientes,
    _consumir_pausa,
    _pausa_de_fase,
    _pausa_pendiente,
    _pausas_antes_de_tarea,
    _verificacion_manual,
    apartar_propuestas,
    guardar_propuestas,
    incorporar_tareas_nuevas,
    leer_propuestas,
)

if __name__ == "__main__":
    sys.exit(main())
