"""Gate (e2e): end-to-end tests that use the app like a person would.

E2E_CMD (in the gate environment) chooses the command; without it, a web
project with a Playwright config runs `npx playwright test`. Nothing to run
is a warning, never a failure.
"""
import os
import shlex
import shutil
import subprocess

HERRAMIENTA = "[e2e]"
CONFIGS = ("playwright.config.ts", "playwright.config.js", "playwright.config.mjs")


def partir(cmd):
    """Command words. On Windows backslashes are path separators, not escapes:
    split without POSIX rules and drop the quotes around each word."""
    if os.name != "nt":
        return shlex.split(cmd)
    palabras = []
    for w in shlex.split(cmd, posix=False):
        if len(w) >= 2 and w[0] == w[-1] and w[0] in "'\"":
            w = w[1:-1]
        palabras.append(w)
    return palabras


def run(env):
    cmd = os.environ.get("E2E_CMD", "").strip()
    if not cmd and any(os.path.isfile(os.path.join(env.proyecto, c)) for c in CONFIGS):
        if not shutil.which("npx"):
            env.aviso(f"{HERRAMIENTA} hay Playwright pero no npx, se omite")
            return 0
        cmd = "npx playwright test"
    if not cmd:
        env.aviso(f"{HERRAMIENTA} sin E2E_CMD ni configuración de Playwright, se omite")
        return 0
    try:
        p = subprocess.run(partir(cmd), cwd=env.proyecto, capture_output=True,
                           text=True, timeout=1800)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        env.fail(f"{HERRAMIENTA} {cmd}: {e}")
        return 1
    if p.returncode != 0:
        env.fail(f"{HERRAMIENTA} {cmd} falló (rc={p.returncode})")
        print("\n".join((p.stdout + p.stderr).splitlines()[-60:]))
        return 1
    env.ok(f"{HERRAMIENTA} {cmd} OK")
    return 0
