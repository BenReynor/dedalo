"""Dédalo without a screen: `dedalo run`, `dedalo estado`, `dedalo gate`.

Same engine and the same launch preparation as the GUI and the MCP, in the
foreground of a terminal, a server or a CI job. The exit code is the
engine's (0 = finished), so a CI step fails when the run fails.

    dedalo run <proyecto|ruta> [--agente claude] [--revisor codex]
               [--iteraciones N] [--hasta HH:MM|""] [--confiar-gate] [--max-agentes N]
    dedalo estado <proyecto|ruta>
    dedalo gate <proyecto|ruta> [--confiar-gate]
"""

import argparse
import json
import os
import subprocess
import sys

from . import configuracion as cfg
from . import consentimiento, proyectos, rutas


def resolver(destino):
    """(name, path, launch config) of a registered project or a folder."""
    registro = proyectos.cargar()
    if destino in registro:
        ruta = registro[destino]["ruta"]
        nombre = destino
    else:
        ruta = os.path.abspath(destino)
        nombre = next((n for n, d in registro.items()
                       if os.path.realpath(d.get("ruta", "")) == os.path.realpath(ruta)),
                      os.path.basename(ruta))
    if not os.path.isfile(rutas.proyecto_archivo(ruta, "plan.md")):
        raise SystemExit(f"dedalo: {ruta} no tiene plan.md")
    lanz = dict(cfg.LAUNCH_DEFECTO)
    if nombre in registro:
        lanz.update(proyectos.leer_config_proyecto(nombre).get("lanzamiento") or {})
    return nombre, ruta, lanz


def _consentimiento(ruta, confiar):
    if consentimiento.concedido(ruta):
        return True
    if confiar:
        consentimiento.confiar(ruta)
        return True
    print("dedalo: el gate de este proyecto no tiene tu consentimiento (ejecuta código del "
          "repo). Revísalo y relanza con --confiar-gate.", file=sys.stderr)
    return False


def run(args):
    from . import loop_launch
    nombre, ruta, conf = resolver(args.proyecto)
    for clave, valor in (("agente_cli", args.agente), ("revisor_cli", args.revisor),
                         ("iteraciones", args.iteraciones), ("hasta", args.hasta),
                         ("max_agentes", args.max_agentes)):
        if valor is not None:
            conf[clave] = valor
    if not _consentimiento(ruta, args.confiar_gate):
        return 2
    plan = loop_launch.preparar(conf, {}, nombre=nombre, origen="cli")
    if not plan["detectados"]:
        print("dedalo: no hay ningún agente CLI con sesión (claude, codex u opencode)",
              file=sys.stderr)
        return 2
    print(f"dedalo: {nombre} con {plan['agente_tarea']} "
          f"(revisor {plan['agente_revisor'] or 'ninguno'}) en {ruta}", flush=True)
    proc = subprocess.run([plan["programa"], *plan["argv"]], cwd=ruta, env=plan["env"])
    return proc.returncode


def estado(args):
    from .plan import Plan
    nombre, ruta, _conf = resolver(args.proyecto)
    p = Plan(rutas.proyecto_archivo(ruta, "plan.md"))
    p.cargar()
    cuenta = {}
    for t in p.tareas:
        cuenta[t["estado"]] = cuenta.get(t["estado"], 0) + 1
    try:
        with open(rutas.log(ruta), encoding="utf-8", errors="replace") as f:
            cola = f.read().splitlines()[-5:]
    except OSError:
        cola = []
    salida = {"proyecto": nombre, "ruta": ruta, "tareas": cuenta, "ultimas_lineas": cola}
    print(json.dumps(salida, ensure_ascii=False, indent=2))
    return 0


def gate(args):
    from .gate import argv_gate
    from .loop import con_venv_del_proyecto
    _nombre, ruta, _conf = resolver(args.proyecto)
    if not _consentimiento(ruta, args.confiar_gate):
        return 2
    # Same as the loop: the checks call pytest/ruff/python by name, so the
    # project's .venv must come first or they miss its dependencies.
    env = dict(con_venv_del_proyecto(os.environ, ruta))
    env.setdefault("PYTHONPATH", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return subprocess.run(argv_gate(), cwd=ruta, env=env).returncode


def main(argv=None):
    p = argparse.ArgumentParser(prog="dedalo", description="Dédalo sin pantalla")
    sub = p.add_subparsers(dest="orden", required=True)
    r = sub.add_parser("run", help="lanza el loop en primer plano")
    r.add_argument("proyecto")
    r.add_argument("--agente", choices=("auto", "claude", "codex", "opencode"))
    r.add_argument("--revisor", choices=("auto", "claude", "codex", "opencode"))
    r.add_argument("--iteraciones", type=int)
    r.add_argument("--hasta", help='HH:MM, o "" sin hora límite')
    r.add_argument("--max-agentes", type=int, dest="max_agentes")
    r.add_argument("--confiar-gate", action="store_true", dest="confiar_gate")
    e = sub.add_parser("estado", help="tareas y últimas líneas del log")
    e.add_argument("proyecto")
    g = sub.add_parser("gate", help="corre el gate del proyecto")
    g.add_argument("proyecto")
    g.add_argument("--confiar-gate", action="store_true", dest="confiar_gate")
    args = p.parse_args(argv)
    return {"run": run, "estado": estado, "gate": gate}[args.orden](args)


if __name__ == "__main__":
    sys.exit(main())
