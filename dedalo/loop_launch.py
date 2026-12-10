#!/usr/bin/env python3
"""Loop launch preparation (shared by the GUI and the MCP).

Extracts from app.py the building of the engine's COMMAND and ENVIRONMENT so
that the Qt panel and the MCP server (`dedalo.mcp_server`) launch the same
process with the same configuration. No PySide dependencies: the MCP
server imports this module without dragging in Qt.

The environment contract is that of dedalo.sh / loop.Config: same variables
MAX_ITER, AGENTE_TAREA, AGENTES_PREFERIDOS, MODELO_*, REVISION_DUAL,
MAX_COSTO, COSTO_POR_ITER, REVISION_MANUAL and CLI_<AGENTE>.

For security, the engine environment is not the caller's full environment: only
an allowlist of names crosses over (`filtrar_entorno`), so unrelated secrets
exported in the user's shell never reach the engine, the gate or the agents.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time

from . import configuracion as cfg
from . import modelos
from .codex_cli import flags_codex, modelo_codex
from .loop_agentes import flags_claude, modelo_claude

# Environment variable for each agent CLI (dedalo.sh supports them).
MAPA_CLI = {
    "opencode": "CLI_OPENCODE",
    "codex": "CLI_CODEX",
    "claude": "CLI_CLAUDE",
}

# Environment ALLOWLIST: only these variables (and the names/dedalo keys added
# below) cross from the GUI/MCP into the engine and, from there, into the gate
# and the agent CLIs. Everything else the user may have exported in their shell
# (arbitrary secrets: AWS_*, DATABASE_URL, tokens for unrelated services…) is
# dropped, so a prompt-injected agent cannot exfiltrate it via `env`.
VARS_ENTORNO = frozenset({
    # Process / session basics.
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "PWD", "TMPDIR", "TEMP", "TMP",
    "LANG", "LANGUAGE", "TERM", "COLORTERM", "HOSTNAME", "TZ", "PYTHONPATH",
    # XDG and display: keyring (secret-service), notify-send and the agent TUI.
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
    "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "DISPLAY", "WAYLAND_DISPLAY",
    "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS",
    # Command of the optional e2e gate check (template «e2e»).
    "E2E_CMD",
    # Proxies and TLS.
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
    "http_proxy", "https_proxy", "no_proxy", "all_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "CURL_CA_BUNDLE",
    "REQUESTS_CA_BUNDLE", "GIT_SSL_CAINFO",
    # Git / SSH (push and auth).
    "GIT_SSH", "GIT_SSH_COMMAND", "GIT_ASKPASS", "SSH_AUTH_SOCK",
    "SSH_AGENT_PID", "GITHUB_TOKEN", "GH_TOKEN", "GH_HOST",
    "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
    # Engine overrides that are not secrets.
    "MODELO_JUEZ", "TIMEOUT_JUEZ", "ESPERA_JUEZ", "CRITERIO", "SKIP_RUFF",
    "RETOMAR", "BASELINE", "PAUSAR_SI_CRECE", "COMANDOS_EXTRA", "REINTENTAR_BLOQUEADAS",
    "REANUDAR_TRAS_CUOTA",
    # Build parallelism (not secrets): the user's own limit must reach the gate.
    "CARGO_BUILD_JOBS", "MAKEFLAGS", "CMAKE_BUILD_PARALLEL_LEVEL",
    # Opt-in agent API keys (the agents normally keep their own session).
    "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY",
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY",
    "DEEPSEEK_API_KEY", "GROQ_API_KEY", "MISTRAL_API_KEY", "XAI_API_KEY",
    "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_ENDPOINT", "OLLAMA_HOST",
})

# Prefixes always allowed: the engine contract (DEDALO_*), the agent paths
# (CLI_*), the locale (LC_*) and the agent CLIs' own settings.
PREFIJOS_ENTORNO = ("DEDALO_", "CLI_", "LC_", "OPENCODE_", "CODEX_", "CLAUDE_")


def filtrar_entorno(environ):
    """Keeps only the allowlisted variables of `environ` (see `VARS_ENTORNO`).

    `DEDALO_ENTORNO_EXTRA` (space- or comma-separated names) adds more names
    for advanced setups, without touching the code.
    """
    extra = set()
    for trozo in environ.get("DEDALO_ENTORNO_EXTRA", "").replace(",", " ").split():
        extra.add(trozo)
    return {
        clave: valor
        for clave, valor in environ.items()
        if clave in VARS_ENTORNO or clave in extra
        or clave.startswith(PREFIJOS_ENTORNO)
    }


def raiz_codigo():
    """Repo root of the GUI: `dedalo` is a subdirectory of it."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _modelo_para(agente, seleccion):
    """MODELO_* value for an agent, or "" when the CLI cannot use it.

    opencode takes any full provider/model; claude only its own models
    (aliases, `anthropic/...`, `claude-*`); Codex accepts OpenAI identifiers.
    """
    seleccion = (seleccion or "").strip()
    if agente == "opencode":
        return seleccion if "/" in seleccion else ""
    if agente == "claude":
        return seleccion if modelo_claude(seleccion) else ""
    if agente == "codex":
        return modelo_codex(seleccion)
    return ""


def entorno_juez(env, modelo="", proyecto=""):
    """Makes a claude judge read-only in the gate's environment.

    `98_criterio.py` passes CLAUDE_FLAGS to `claude -p`; the user's value is
    meant for the task agent (it may grant edits), so the gate always gets the
    read-only judge flags instead. Done here rather than in the check itself so
    installed checks, and therefore the user's gate consent, stay unchanged.
    """
    env["CLAUDE_FLAGS"] = " ".join(flags_claude("juez", modelo=modelo))
    juez = env.get("AGENTE_JUEZ") or "auto"
    if juez == "auto":
        juez = env.get("AGENTE_TAREA")
    if juez == "codex":
        # Installed checks split CODEX_FLAGS on whitespace. These generated
        # flags have no paths, prompts or arbitrary user options containing spaces.
        flags = flags_codex(env.get("CLI_CODEX", "codex"), env, proyecto,
                            "juez", modelo)
        if any(any(c.isspace() for c in flag) for flag in flags):
            raise ValueError("El juez instalado no admite nombres MCP con espacios")
        env["CODEX_FLAGS"] = " ".join(flags)
    return env


def juez_del_proyecto(env, conf, proyecto):
    """Use the project's CLI/model for gates launched from the GUI or MCP."""
    agente = conf.get("agente_cli", "auto")
    if agente in MAPA_CLI:
        env.setdefault("AGENTE_JUEZ", agente)
        ruta = modelos.ruta_binario(agente)
        if ruta:
            env[MAPA_CLI[agente]] = ruta
    elegido = env.get("AGENTE_JUEZ", agente)
    modelo = (_modelo_para(elegido, env.get("MODELO_JUEZ", ""))
              or conf.get("agente", ""))
    return entorno_juez(env, modelo, proyecto)


def entorno_python(env, frozen=False):
    """Point PYTHONPATH at THIS framework checkout, replacing inherited entries.

    The engine and the gate start with cwd=<project>, where the `dedalo`
    package is not importable, so they need the framework root on the path.
    The inherited value is discarded on purpose: if the parent exported an old
    checkout (another copy of `dedalo`), it would be imported instead of the
    installed package and the engine would run stale code.
    """
    if frozen:
        env.pop("PYTHONPATH", None)
    else:
        env["PYTHONPATH"] = raiz_codigo()
    return env


def argv_motor(frozen, args):
    """Command (program, argv) that launches the loop engine.

    In the source code: `python -m dedalo.loop [args]`. In the
    PyInstaller binary `-m` does not resolve the module (it is packaged in the
    exe): the entrypoint interprets `--dedalo-loop` and calls
    `loop.main(argv[1:])`.
    """
    if frozen:
        return sys.executable, ["--dedalo-loop"] + list(args)
    return sys.executable, ["-m", "dedalo.loop"] + list(args)


def args_cli(conf):
    """Engine command-line arguments from the config."""
    args = []
    if conf.get("hasta"):
        args += ["--hasta", conf["hasta"]]
    if conf.get("padre"):
        args += ["--padre", conf["padre"]]
    if conf.get("trabajo"):
        args += ["--trabajo", conf["trabajo"]]
    if conf.get("push"):
        args.append("--push")
    return args


def resolver_agentes(conf, detectados):
    """(agente_tarea, agente_revisor) resolving "auto" with what was detected.

    A selector in "auto" is not the agent's name: it is resolved here with the
    same preference list dedalo.sh uses, so that the log and the
    launch reason match what actually runs.
    """
    auto = detectados[0] if detectados else ""
    tarea = auto if conf.get("agente_cli", cfg.AGENTE_DEFECTO) == "auto" \
        else conf["agente_cli"]
    revisor = auto if conf.get("revisor_cli", cfg.AGENTE_DEFECTO) == "auto" \
        else conf["revisor_cli"]
    return tarea, revisor


def construir_entorno(conf, nav, detectados, environ, frozen=None):
    """Environment (dict) for the engine process.

    `environ` is the base environment (the QProcess one in the GUI, os.environ
    in the MCP); it is passed through `filtrar_entorno`, so only the allowlisted
    variables reach the engine and the agents. `nav` = {"activo": bool,
    "modelo": str}. `detectados` is the list of operational agents
    (modelos.agentes_operativos()).
    """
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    env = filtrar_entorno(environ)

    # The CLI agent is passed explicitly. If it is not in the PATH (e.g. GUI
    # opened without ~/.opencode/bin) its absolute path is resolved to CLI_<AGENTE>
    # (which dedalo.sh already supports) and its dir is added to the subprocess PATH.
    dirs_extra = set()
    for clave, var in MAPA_CLI.items():
        binario = modelos.ruta_binario(clave)
        if binario:
            env[var] = binario
            dirs_extra.add(os.path.dirname(binario))
    if dirs_extra:
        # os.pathsep: with a fixed ":" the loop's PATH got corrupted on Windows
        # (which separates with ";").
        env["PATH"] = os.pathsep.join(sorted(dirs_extra)) + (
            os.pathsep + env["PATH"] if env.get("PATH") else "")

    agente_tarea, agente_revisor = resolver_agentes(conf, detectados)
    env["MAX_ITER"] = str(conf.get("iteraciones", cfg.LAUNCH_DEFECTO["iteraciones"]))
    env["AGENTE_TAREA"] = agente_tarea
    env["AGENTE_REVISOR"] = agente_revisor
    # AGENTES_PREFERIDOS only with usable agents: if the reviewer is in
    # "auto", dedalo.sh looks for another one in this list, and it must not fall back
    # on a CLI installed but without a session (it would abort the loop).
    env["AGENTES_PREFERIDOS"] = " ".join(detectados)
    # The judge follows the task agent unless explicitly chosen.
    env["AGENTE_JUEZ"] = agente_tarea
    modelo_tarea = _modelo_para(agente_tarea, conf.get("agente", ""))
    modelo_revisor = _modelo_para(agente_revisor, conf.get("revisor", ""))
    env["MODELO_TAREA"] = modelo_tarea
    env["MODELO_REVISOR"] = modelo_revisor
    env["REVISION_DUAL"] = "1" if conf.get("dual", True) else "0"
    env["MAX_COSTO"] = str(conf.get("costo_max", 0))
    env["COSTO_POR_ITER"] = str(
        conf.get("costo_iter", cfg.LAUNCH_DEFECTO["costo_iter"]))
    env["REVISION_MANUAL"] = "1" if conf.get("revision_manual", False) else "0"
    # Judge model chosen apart from the task model (only if it suits the judge CLI).
    modelo_juez = _modelo_para(agente_tarea, conf.get("modelo_juez", ""))
    if modelo_juez:
        env["MODELO_JUEZ"] = modelo_juez
    # Codex: reasoning effort per role and network for the task agent.
    for rol in ("tarea", "revisor", "juez"):
        nivel = str(conf.get("razonamiento_" + rol, "") or "").strip().lower()
        if nivel:
            env["CODEX_RAZONAMIENTO_" + rol.upper()] = nivel
    if conf.get("reanudar_tras_cuota"):
        env["REANUDAR_TRAS_CUOTA"] = "1"
    extra = conf.get("comandos_extra")
    if extra:
        env["COMANDOS_EXTRA"] = " ".join(extra) if isinstance(extra, list) else str(extra)
    if conf.get("trabajo_aislado"):
        env["TRABAJO_AISLADO"] = "1"
    if conf.get("protegidos"):
        env["PROTEGIDOS"] = ",".join(conf["protegidos"]) if isinstance(
            conf["protegidos"], list) else str(conf["protegidos"])
    if conf.get("revision_cruzada"):
        env["REVISION_CRUZADA"] = "1"
    if conf.get("pesos"):
        env["PESOS"] = json.dumps(conf["pesos"], ensure_ascii=False)
    if conf.get("respaldo"):
        env["CADENA_RESPALDO"] = json.dumps(conf["respaldo"], ensure_ascii=False)
    if conf.get("capturas_cmd"):
        env["CAPTURAS_CMD"] = str(conf["capturas_cmd"])
    if conf.get("revisor_estricto"):
        env["REVISOR_ESTRICTO"] = "1"
    if conf.get("pausa_por_fase"):
        env["PAUSA_POR_FASE"] = "1"
    try:
        agentes = int(conf.get("max_agentes") or 1)
    except (TypeError, ValueError):
        agentes = 1
    if agentes > 1:
        env["MAX_AGENTES"] = str(min(agentes, 8))
        if conf.get("compilacion") in ("compartida", "propia"):
            env["COMPILACION_CARRILES"] = conf["compilacion"]
    if conf.get("modelo_escalado"):
        env["MODELO_ESCALADO"] = str(conf["modelo_escalado"])
    if conf.get("modo_pr"):
        env["MODO_PR"] = "1"
        if conf.get("pr_base"):
            env["PR_BASE"] = str(conf["pr_base"])
    if conf.get("grupo_usuario"):
        env["GRUPO_USUARIO"] = str(conf["grupo_usuario"])
        if conf.get("grupo_rama"):
            env["GRUPO_RAMA"] = str(conf["grupo_rama"])
    if conf.get("aislar"):
        env["AISLAR"] = "1"
        for clave, variable in (("aislar_herramienta", "AISLAR_HERRAMIENTA"),
                                ("aislar_imagen", "AISLAR_IMAGEN")):
            if conf.get(clave):
                env[variable] = str(conf[clave])
        if isinstance(conf.get("red_permitida"), list):
            env["AISLAR_RED"] = ",".join(str(h) for h in conf["red_permitida"])
        if conf.get("aislar_o_seguir"):
            env["AISLAR_O_SEGUIR"] = "1"
    if conf.get("propuestas_con_aprobacion"):
        env["PROPUESTAS_CON_APROBACION"] = "1"
    if conf.get("pausar_si_crece"):
        env["PAUSAR_SI_CRECE"] = "1"
    if conf.get("sin_sandbox_codex"):
        env["CODEX_SIN_SANDBOX"] = "1"
    if "red_agente" in conf:
        env["CODEX_RED_TAREA"] = "1" if conf.get("red_agente") else "0"
    trabajos = trabajos_compilacion(memoria_total_gb(), os.cpu_count() or 1)
    if trabajos and "CARGO_BUILD_JOBS" not in env:
        # On a PC with little RAM, cargo's default (one job per core) with the
        # agent and the editor open got the loop killed for memory (ARGUS, 6.5 GB).
        env["CARGO_BUILD_JOBS"] = str(trabajos)
    return env


def memoria_total_gb(leer=None):
    """Total RAM in GB (Linux /proc/meminfo, macOS sysctl), or None if unknown."""
    try:
        if leer is not None:
            texto = leer()
        elif sys.platform.startswith("linux"):
            with open("/proc/meminfo", encoding="ascii", errors="replace") as f:
                texto = f.read()
        elif sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True,
                                 text=True, timeout=5).stdout.strip()
            return int(out) / 1024 ** 3 if out.isdigit() else None
        else:
            return None
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"^MemTotal:\s+(\d+)\s+kB", texto or "", re.M)
    return int(m.group(1)) / 1024 ** 2 if m else None


def trabajos_compilacion(ram_gb, cpus):
    """Parallel compile jobs for the RAM (about 3 GB each), or 0 to leave the default.

    Only lowers the default: with enough RAM for one job per core it returns 0.
    """
    if not ram_gb or cpus < 2:
        return 0
    trabajos = max(1, int(ram_gb // 3))
    return trabajos if trabajos < cpus else 0


def preparar(conf, nav=None, environ=None, frozen=None, nombre="", origen=""):
    """Full engine launch plan.

    Returns a dict with:
      · detectados: usable CLI agents (empty ⇒ the caller aborts)
      · agente_tarea / agente_revisor / modelo_tarea / modelo_revisor
      · env: environment (dict) already with PATH, CLI_* and PYTHONPATH (if not frozen)
      · programa / argv: command to run

    `nombre` (registry key) and `origen` ("gui"/"mcp") are exported to the
    engine as `DEDALO_PROYECTO_NOMBRE`/`DEDALO_ORIGEN`: with them the engine
    registers itself in the shared loop registry (`loops_estado`) under the
    same name the panel uses, so both sides see the same running state.
    """
    if environ is None:
        environ = dict(os.environ)
    else:
        environ = dict(environ)
    nav = nav or {}
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))

    detectados = modelos.agentes_operativos()
    env = construir_entorno(conf, nav, detectados, environ, frozen)
    if nombre:
        env["DEDALO_PROYECTO_NOMBRE"] = str(nombre)
    if origen:
        env["DEDALO_ORIGEN"] = str(origen)
    entorno_python(env, frozen)
    agente_tarea, agente_revisor = resolver_agentes(conf, detectados)
    programa, argv = argv_motor(frozen, args_cli(conf))
    modelo_tarea = _modelo_para(agente_tarea, conf.get("agente", ""))
    modelo_revisor = _modelo_para(agente_revisor, conf.get("revisor", ""))
    return {
        "detectados": detectados,
        "agente_tarea": agente_tarea,
        "agente_revisor": agente_revisor,
        "modelo_tarea": modelo_tarea,
        "modelo_revisor": modelo_revisor,
        "env": env,
        "programa": programa,
        "argv": argv,
    }


def en_scope_propio(programa, argv, nombre, env=None):
    """Wraps the engine command in its own systemd user scope, when possible.

    `start_new_session` protects from SIGHUP but not from the client's cgroup
    being killed: closing the Claude Code session that launched a loop took it
    down with no chance to save its work. `systemd-run --scope` execs the
    command in the same process, so the pid the caller keeps stays valid.
    Without systemd (or without a user manager) the command is left as is.
    """
    systemd_run = shutil.which("systemd-run") if sys.platform.startswith("linux") else None
    if not systemd_run:
        return programa, list(argv)
    # systemd >= 254 expands `$` in the command unless told not to.
    for extra in (["--expand-environment=no"], []):
        base = [systemd_run, "--user", "--scope", "--quiet", "--collect", *extra]
        try:
            prueba = subprocess.run(base + ["true"], env=env, capture_output=True,
                                    timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return programa, list(argv)
        if prueba.returncode == 0:
            break
    else:
        return programa, list(argv)
    unidad = re.sub(r"[^A-Za-z0-9_-]", "-", str(nombre or "loop"))
    return systemd_run, [*base[1:], f"--unit=dedalo-{unidad}-{os.getpid()}-{int(time.time())}",
                         programa, *argv]


def config_de_proyecto(nombre):
    """Merged launch config (defaults + what was saved) of a project.

    The MCP server uses it to launch with the same settings the user
    left in the GUI (`proyectos[nombre]["config"]["lanzamiento"]`). Returns
    `(conf, nav)`, where nav replicates the GUI's `navegador_config()`.
    """
    from . import proyectos as proy

    local = proy.leer_config_proyecto(nombre)
    lanz = dict(cfg.LAUNCH_DEFECTO)
    lanz.update(local.get("lanzamiento") or {})
    lanz.setdefault("agente", "")
    lanz.setdefault("revisor", "")
    lanz.setdefault("agente_cli", cfg.AGENTE_DEFECTO)
    lanz.setdefault("revisor_cli", cfg.AGENTE_DEFECTO)
    lanz.setdefault("revision_manual", False)
    nav = {"activo": bool(lanz.get("nav")), "modelo": lanz.get("nav_modelo") or ""}
    return lanz, nav
