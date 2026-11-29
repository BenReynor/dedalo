"""PR mode (optional, GUI only because it pushes): when a task is done its
branch is pushed, a pull request is opened with `gh` and, if the repo has
CI, Dédalo waits for it before marking the task done. A red CI goes back to
the agent as feedback for the next attempt. The first gate still runs on
the PC of whoever did the task."""

import json
import subprocess
import time
from collections.abc import Callable
from typing import Any

Ejecutar = Callable[..., tuple[int, str, str]]


def _ejecutar(cmd: list[str], cwd: str, timeout: int = 120) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def abrir(repo: str, rama: str, base: str, titulo: str, cuerpo: str,
          ejecutar: Ejecutar = _ejecutar) -> tuple[Any, str]:
    """Pushes `rama` and opens (or reuses) its pull request; (number, url|error)."""
    rc, _o, err = ejecutar(["git", "push", "-q", "-u", "origin", f"{rama}:{rama}", "--force-with-lease"],
                           repo)
    if rc != 0:
        return None, f"push falló: {err.strip()[:300]}"
    rc, out, _e = ejecutar(["gh", "pr", "view", rama, "--json", "number,url"], repo)
    if rc == 0:
        datos = json.loads(out or "{}")
        return datos.get("number"), datos.get("url", "")
    rc, out, err = ejecutar(["gh", "pr", "create", "--base", base, "--head", rama,
                             "--title", titulo[:120], "--body", cuerpo[:4000]], repo)
    if rc != 0:
        return None, f"gh pr create falló: {err.strip()[:300]}"
    url = out.strip().splitlines()[-1] if out.strip() else ""
    numero = url.rstrip("/").rsplit("/", 1)[-1]
    return (int(numero) if numero.isdigit() else rama), url


def esperar_ci(repo: str, numero: Any, limite_s: int = 1800, ejecutar: Ejecutar = _ejecutar,
               dormir: Callable[[float], None] = time.sleep,
               ahora: Callable[[], float] = time.monotonic, sin_checks_s: float = 60,
               cada_s: float = 20) -> tuple[str, str]:
    """("verde"|"rojo"|"agotado"|"sin_ci", detail) of the PR's checks."""
    inicio = ahora()
    while True:
        rc, out, err = ejecutar(["gh", "pr", "checks", str(numero), "--json",
                                 "name,state,bucket,link"], repo)
        checks = []
        if out.strip():
            try:
                checks = json.loads(out)
            except ValueError:
                checks = []
        if checks:
            rojos = [c for c in checks if c.get("bucket") in ("fail", "cancel")]
            pendientes = [c for c in checks if c.get("bucket") == "pending"]
            if rojos:
                return "rojo", "; ".join(f"{c.get('name')}: {c.get('state')} {c.get('link', '')}"
                                         for c in rojos)[:800]
            if not pendientes:
                return "verde", f"{len(checks)} checks en verde"
        elif ahora() - inicio >= sin_checks_s:
            return "sin_ci", "el repo no tiene CI para este pull request"
        if ahora() - inicio >= limite_s:
            return "agotado", f"el CI no terminó en {limite_s // 60} min"
        dormir(cada_s)
