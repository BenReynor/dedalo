#!/usr/bin/env python3
"""Portable gate orchestrator (port of gate.sh).

Runs the checks in `gate_checks/` in numeric order by prefix and returns
0=OK, 1=FAIL, with the SAME output contract as gate.sh (`[GATE] ✓/✗`, and
the final `[GATE] ✅ TODO OK`).

Prefix selection rule:
  · If `NN_*.sh` exists and bash is available -> it is run with bash (the usual
    gate behavior; so a custom .sh check still wins).
  · If there is no bash (Windows without Git Bash) -> `NN_*.py`, the port, runs.

The loop (loop.py) invokes this with the same project directory as before:

    python -m dedalo.gate      # installed / editable
    python -m dedalo.gate --solo 07     # a single check (number or name)
    <exe> --dedalo-gate            # frozen binary (PyInstaller)
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import time

from . import gate_env, rutas


def _proteger_salidas():
    """Protects stdout/stderr against encodings that do not support emojis."""
    for nombre in ("stdout", "stderr"):
        try:
            st = getattr(sys, nombre, None)
            if st is None:
                setattr(sys, nombre, open(os.devnull, "w", encoding="utf-8", errors="replace"))
            elif hasattr(st, "reconfigure"):
                try:
                    st.reconfigure(encoding="utf-8", errors="replace")
                except (OSError, ValueError):
                    pass
        except Exception:
            pass


_PREFIJO = re.compile(r"^(\d+)_")


def argv_gate(frozen=None):
    """Command (argv list) to run the gate as a subprocess.

    In the source code: `python -m dedalo.gate`. In the PyInstaller
    binary `-m` does not resolve the module (it is packaged in the exe), so
    the entrypoint interprets `--dedalo-gate`.
    """
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        return [sys.executable, "--dedalo-gate"]
    return [sys.executable, "-m", "dedalo.gate"]


def _grupos(proyecto):
    """Groups gate_checks by prefix. None if the directory does not exist."""
    dir_checks = rutas.gate_checks(proyecto)
    if not os.path.isdir(dir_checks):
        return None
    grupos = {}
    for nombre in sorted(os.listdir(dir_checks)):
        ruta = os.path.join(dir_checks, nombre)
        if nombre in ("_env.sh", "_env.py") or not os.path.isfile(ruta):
            continue
        base, ext = os.path.splitext(nombre)
        if ext not in (".sh", ".py") or not _PREFIJO.match(nombre):
            continue
        grupos.setdefault((int(_PREFIJO.match(nombre).group(1)), base), {})[ext] = ruta
    return grupos


def _cargar_py(ruta):
    """Loads a .py check without writing __pycache__ into the project."""
    try:
        with open(ruta, encoding="utf-8") as f:
            codigo = f.read()
    except OSError:
        return None
    espacios = {"__name__": "gate_check_" + os.path.basename(ruta), "__file__": ruta}
    exec(compile(codigo, ruta, "exec"), espacios)
    return espacios.get("run")


def _correr_py(check, entorno):
    funcion = _cargar_py(check)
    if funcion is None:
        print(f"[GATE] ⚠ {os.path.basename(check)}: sin función run(), se omite")
        return 0
    try:
        resultado = funcion(entorno)
    except SystemExit as e:
        return int(e.code or 0)
    except Exception as e:  # noqa: BLE001
        print(f"[GATE] ✗ {os.path.basename(check)}: {e}")
        return 1
    if resultado is None:
        return 0
    if isinstance(resultado, bool):
        return 0 if resultado else 1
    return int(resultado)


def _correr_sh(proyecto, check, bash):
    """Runs a .sh check with bash, sourcing _env.sh first (like gate.sh)."""
    env_sh = os.path.join(rutas.gate_checks(proyecto), "_env.sh")
    partes = []
    if os.path.isfile(env_sh):
        partes.append(f"source {shlex.quote(env_sh)}")
    else:
        partes.append(f"PROYECTO={shlex.quote(proyecto)}")
        partes.append('fail() { echo "[GATE] ✗ $1"; exit 1; }')
        partes.append('ok()   { echo "[GATE] ✓ $1"; }')
    partes.append(f"source {shlex.quote(check)}")
    guion = "\n".join(partes)
    try:
        p = subprocess.run(
            [bash, "-c", guion], cwd=proyecto, capture_output=True, text=True)
    except OSError:
        return 127
    # Re-emit through Python's stdout/stderr to preserve the log ORDER:
    # if the subprocess wrote directly to the fd, its output could jump ahead
    # of the Python buffer (and of the final "[GATE] ✅ TODO OK").
    sys.stdout.write(p.stdout or "")
    if p.stderr:
        sys.stderr.write(p.stderr)
    sys.stdout.flush()
    return p.returncode


def _lenguaje_de(nombre):
    """Stack a check belongs to, taken from its `<check>_<plantilla>.py` suffix.

    Templates install their checks suffixed with their name so several stacks
    can coexist (`03_test_go.py`, `03_test_rust.py`). This lets a failure be
    attributed to a language instead of looking like an anonymous gate error.
    Checks without a known suffix (project's own) are reported as `custom`.
    """
    base = os.path.splitext(nombre)[0]
    if base == "98_criterio":
        return "criterio"
    try:
        from . import plantillas
        for plantilla in plantillas.disponibles():
            if base.endswith("_" + plantilla):
                return plantilla
    except Exception:  # noqa: BLE001 - attribution must never break the gate
        pass
    return "custom"


def _filtrar(grupos, solo):
    """Checks whose number or name matches `solo` (e.g. "07", "7", "reglas");
    a comma-separated list selects the union («rust, i18n»)."""
    elegidos = {}
    for nombre in (solo or "").split(","):
        nombre = nombre.strip()
        if not nombre:
            continue
        for (num, base), grupo in grupos.items():
            if (nombre.isdigit() and int(nombre) == num) or nombre == base or (
                    not nombre.isdigit() and nombre in base):
                elegidos[(num, base)] = grupo
    return elegidos if (solo or "").strip() else grupos


def nombres_sin_check(proyecto, seleccion):
    """Names of a «gate:» selection that match no check of the project."""
    grupos = _grupos(proyecto) or {}
    return [n.strip() for n in (seleccion or "").split(",")
            if n.strip() and not _filtrar(grupos, n.strip())]


def _correr_extra(proyecto, comando):
    """«gate+:» extra command of a task or phase; rc 0 = OK."""
    import shlex
    try:
        p = subprocess.run(shlex.split(comando), cwd=proyecto, capture_output=True,
                           text=True, timeout=1800)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        print(f"[GATE] ✗ gate+: {comando} ({e})")
        return 1
    salida = (p.stdout + p.stderr).strip()
    if salida:
        print("\n".join(salida.splitlines()[-40:]))
    print(f"[GATE] {'✓' if p.returncode == 0 else '✗'} gate+: {comando}"
          + ("" if p.returncode == 0 else f" (rc={p.returncode})"))
    return p.returncode


def correr(proyecto, bash=None, solo=""):
    """Runs the project gate. Returns 0=OK, 1=FAIL.

    Every check runs even if an earlier one fails: with several stacks enabled
    one broken language must not hide the state of the rest. Failures are
    summarized per language at the end.
    """
    _proteger_salidas()
    if bash is None:
        bash = shutil.which("bash")
    grupos = _grupos(proyecto)
    if grupos is None:
        print(f"[GATE] ⚠ No existe {rutas.gate_checks(proyecto)} — "
              "se asume OK")
        return 0
    if not grupos:
        print("[GATE] ⚠ Sin checks — se asume OK")
        return 0
    seleccion = os.environ.get("DEDALO_GATE_SELECCION", "").strip()
    if seleccion and not solo:
        # A task's or phase's «gate:»: those checks, plus the judge.
        elegidos = _filtrar(grupos, seleccion)
        elegidos.update({k: v for k, v in grupos.items() if k[1] == "98_criterio"})
        print("[GATE] ℹ checks de esta tarea: "
              + ", ".join(b for _n, b in sorted(elegidos)))
        grupos = elegidos
    if solo:
        disponibles = ", ".join(b for _n, b in sorted(grupos))
        grupos = _filtrar(grupos, solo)
        if not grupos:
            print(f"[GATE] ✗ ningún check coincide con '{solo}'. "
                  f"Disponibles: {disponibles}")
            return 2
    entorno = None
    fallos = []
    pasados = []
    del_agente = os.environ.get("DEDALO_GATE_AGENTE") == "1"
    for clave in sorted(grupos):
        grupo = grupos[clave]
        if del_agente and clave[1] == "98_criterio":
            # The agent's gate runs inside its sandbox: a judge there cannot
            # start or cannot read, and its "no verdict" misled the agent.
            print("[GATE] ⚠ 98_criterio omitido: el juez se ejecuta después, "
                  "fuera del sandbox")
            continue
        # The judge (98_criterio) is read-only: tell it what already ran so it
        # does not reject a criterio over "tsc/cargo test pass" it cannot run.
        os.environ["GATE_CHECKS_OK"] = ", ".join(pasados)
        os.environ["GATE_CHECKS_FALLO"] = ", ".join(c for _l, c, _r in fallos)
        usado = grupo.get(".sh") or grupo.get(".py")
        t0 = time.monotonic()
        if ".sh" in grupo and bash:
            usado = grupo[".sh"]
            rc = _correr_sh(proyecto, usado, bash)
        elif ".py" in grupo:
            if entorno is None:
                entorno = gate_env.detectar(proyecto)
            usado = grupo[".py"]
            rc = _correr_py(usado, entorno)
        else:
            print(f"[GATE] ⚠ {os.path.basename(usado)}: no hay bash ni .py, "
                  "se omite")
            rc = 0
        print(f"[GATE] ⏱ {os.path.basename(usado)}: {time.monotonic() - t0:.1f} s")
        if rc != 0:
            fallos.append((_lenguaje_de(os.path.basename(usado)),
                           os.path.basename(usado), rc))
        else:
            pasados.append(os.path.basename(usado))
    extra = os.environ.get("DEDALO_GATE_EXTRA", "").strip()
    if extra and not solo:
        rc = _correr_extra(proyecto, extra)
        if rc != 0:
            fallos.append(("custom", "gate+", rc))
    if not solo and not del_agente:
        # Hidden scenarios: only counts, never names or output (agents read this).
        from . import escenarios
        from .grafo import slug
        tarea = os.environ.get("DEDALO_TAREA_ACTUAL", "")
        tarea_id = os.environ.get("DEDALO_TAREA_ID") or (slug(tarea) if tarea else "")
        elegidos = escenarios.aplicables(proyecto, tarea, tarea_id,
                                         os.environ.get("DEDALO_FASE_ACTUAL", ""),
                                         final=os.environ.get("DEDALO_GATE_FINAL") == "1")
        pasados_esc, fallidos_esc = escenarios.correr(proyecto, escenarios=elegidos)
        total = pasados_esc + fallidos_esc
        if total:
            if fallidos_esc:
                print(f"[GATE] ✗ escenarios ocultos: {fallidos_esc} de {total} fallaron "
                      "(son pruebas de aceptación que no puedes ver: revisa que la tarea "
                      "cumple de verdad el criterio y el comportamiento esperado)")
                fallos.append(("escenarios", "escenarios ocultos", 1))
            else:
                print(f"[GATE] ✓ escenarios ocultos: {total}/{total}")
    if fallos:
        print()
        for lenguaje, check, _rc in fallos:
            print(f"[GATE] ✗ {lenguaje}: {check} falló")
        print(f"[GATE] ❌ {len(fallos)} check(s) fallaron")
        return fallos[0][2] if fallos[0][2] > 0 else 1
    print()
    print("[GATE] ✅ TODO OK")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        sys.dont_write_bytecode = True
    except Exception:
        pass
    proyecto = os.getcwd()
    solo = ""
    i = 0
    while i < len(argv):
        if argv[i] in ("--proyecto", "-p") and i + 1 < len(argv):
            proyecto = argv[i + 1]
            i += 2
        elif argv[i] == "--solo" and i + 1 < len(argv):
            solo = argv[i + 1]
            i += 2
        elif not argv[i].startswith("-"):
            proyecto = argv[i]
            i += 1
        else:
            i += 1
    return correr(proyecto, solo=solo)


if __name__ == "__main__":
    sys.exit(main())
