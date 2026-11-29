"""Project map (mapeo.txt): modules, tests, HTTP routes and CLI commands.

Pure Python so it works on every OS and for every stack the gate templates
know about; the old `mapear.sh` only understood Django, Node and Rust and
needed `_env.sh`, which template installs do not ship. A project that
customized its own `mapear.sh` keeps using it (see `generar`).
"""

import filecmp
import os
import re
import subprocess
import time

from . import plantillas, rutas

# Directories never worth mapping (dependencies, builds, caches, tooling).
IGNORADOS = frozenset({
    ".git", ".dedalo", ".venv", "venv", "node_modules", "__pycache__",
    "target", "dist", "build", ".pytest_cache", ".ruff_cache", ".mypy_cache",
    ".tox", ".idea", ".vscode", "vendor", ".gradle", ".dart_tool",
})
# Build outputs only at the project root: `src/bin/` holds Rust binaries.
IGNORADOS_RAIZ = frozenset({"bin", "obj", "env"})

EXT_CODIGO = {
    ".py": "python", ".js": "node", ".mjs": "node", ".cjs": "node",
    ".ts": "node", ".tsx": "node", ".jsx": "node", ".vue": "node",
    ".rs": "rust", ".go": "go", ".java": "java", ".kt": "kotlin",
    ".cs": "csharp", ".c": "cpp", ".cc": "cpp", ".cpp": "cpp", ".h": "cpp",
    ".hpp": "cpp", ".sh": "shell", ".rb": "ruby", ".php": "php",
    ".swift": "swift", ".dart": "dart", ".html": "web", ".css": "web",
}

# Per-section caps: the map must stay cheap to read for the agent.
MAX_MODULOS = 300
MAX_TESTS = 120
MAX_RUTAS = 120
TAM_MAX_FICHERO = 512 * 1024

_ES_TEST = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.[a-z]+$"
    r"|\.(test|spec)\.[a-z]+$|Tests?\.(java|kt|cs)$")

_TESTS = {
    "python": re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)", re.M),
    "node": re.compile(r"""\b(?:it|test)\s*\(\s*['"`]([^'"`]+)""", re.M),
    "go": re.compile(r"^func\s+(Test\w+)\s*\(", re.M),
    "rust": re.compile(r"#\[(?:tokio::)?test\]\s*(?:async\s+)?fn\s+(\w+)", re.M),
}

_METODO = r"(get|post|put|patch|delete|route|api_route|websocket)"
_RUTAS = (
    # Django: path("x/", view) / re_path(...)
    ("django", re.compile(r"""\b(?:re_)?path\(\s*r?['"]([^'"]*)['"]""")),
    # Flask / FastAPI / Starlette decorators
    ("python", re.compile(
        r"""@\w+\.""" + _METODO + r"""\(\s*['"]([^'"]+)['"]""", re.I)),
    # Express / Koa / Fastify style routers
    ("node", re.compile(
        r"""\b(?:app|router|server|fastify)\.(get|post|put|patch|delete|all|use)"""
        r"""\(\s*['"`](/[^'"`]*)['"`]""")),
    # Rust: actix attributes and axum .route()
    ("rust", re.compile(r"""#\[(get|post|put|patch|delete)\(\s*"([^"]+)\"""")),
    ("rust", re.compile(r"""\.route\(\s*"([^"]+)\"""")),
    # Go: net/http and gin/echo/chi
    ("go", re.compile(
        r"""\b(?:HandleFunc|Handle|GET|POST|PUT|PATCH|DELETE|Get|Post|Put|Delete)"""
        r"""\(\s*"(/[^"]*)\"""")),
)

_CLI = (
    ("argparse", re.compile(r"""\.add_parser\(\s*['"]([\w:-]+)['"]""")),
    ("click/typer", re.compile(r"""@\w+\.command\(\s*(?:name\s*=\s*)?['"]([\w:-]+)['"]""")),
    ("click/typer", re.compile(r"""@\w+\.command\(\s*\)\s*\n\s*def\s+(\w+)""")),
)


def _listar(proyecto):
    """Project files relative to its root, honoring .gitignore when possible."""
    try:
        r = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=proyecto, capture_output=True, text=True, timeout=20)
        if r.returncode == 0:
            return sorted(f for f in r.stdout.splitlines()
                          if f and not _ignorado(f.split("/")[:-1]))
    except (OSError, subprocess.TimeoutExpired):
        pass
    ficheros = []
    for raiz, dirs, nombres in os.walk(proyecto):
        rel = os.path.relpath(raiz, proyecto)
        dirs[:] = sorted(d for d in dirs if d not in IGNORADOS
                         and not (rel == "." and d in IGNORADOS_RAIZ))
        for n in sorted(nombres):
            ficheros.append(n if rel == "." else f"{rel}/{n}".replace(os.sep, "/"))
    return ficheros


def _ignorado(partes):
    """Is a file under an ignored directory? `partes` = its parent dirs."""
    return bool(set(partes) & IGNORADOS) or (
        bool(partes) and partes[0] in IGNORADOS_RAIZ)


def _leer(proyecto, rel):
    ruta = os.path.join(proyecto, rel)
    try:
        if os.path.getsize(ruta) > TAM_MAX_FICHERO:
            return ""
        with open(ruta, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _recortar(lineas, maximo, que):
    if len(lineas) <= maximo:
        return lineas
    return lineas[:maximo] + [f"  … ({len(lineas) - maximo} {que} más)"]


def _analizar(proyecto, f, es_test):
    """Tests, HTTP routes and CLI commands of one file."""
    texto = _leer(proyecto, f)
    datos = {"tests": [], "rutas": [], "comandos": []}
    if es_test:
        patron = _TESTS.get(EXT_CODIGO[os.path.splitext(f)[1].lower()])
        datos["tests"] = patron.findall(texto) if patron and texto else []
        return datos
    if not texto:
        return datos
    for _stack, patron in _RUTAS:
        for m in patron.finditer(texto):
            grupos = [g for g in m.groups() if g]
            ruta = grupos[-1]
            metodo = grupos[0].upper() if len(grupos) > 1 else ""
            datos["rutas"].append(f"  {metodo + ' ' if metodo else ''}{ruta}  ({f})")
    for _lib, patron in _CLI:
        for m in patron.finditer(texto):
            datos["comandos"].append(f"  {m.group(1)}  ({f})")
    return datos


def construir(proyecto, cache=None, cambiados=None):
    """Returns the mapeo.txt text for `proyecto`.

    Incremental (parallel mode): with a `cache` dict from a previous call and
    the list of `cambiados` files, only those files are read again; the text
    is the same as a full build. Without `cambiados` every file is read.
    """
    ficheros = _listar(proyecto)
    codigo = [f for f in ficheros
              if os.path.splitext(f)[1].lower() in EXT_CODIGO]
    tests = [f for f in codigo if _ES_TEST.search(f)]
    modulos = [f for f in codigo if f not in set(tests)]
    stacks = plantillas.plantillas_de(proyecto) or plantillas.detectar_stacks(proyecto)
    cache = cache if cache is not None else {}
    releer = None if cambiados is None else set(cambiados)
    analisis = {}
    for f in codigo:
        if releer is not None and f not in releer and f in cache:
            analisis[f] = cache[f]
        else:
            analisis[f] = cache[f] = _analizar(proyecto, f, f in set(tests))
    for viejo in set(cache) - set(codigo):
        del cache[viejo]

    out = [f"# Project map — {proyecto}",
           f"# Generated by Dédalo on {time.strftime('%Y-%m-%d %H:%M')}.",
           "# Rule: when you change code, update/run its test BEFORE "
           "considering it done.",
           f"# Stacks: {', '.join(stacks) or '(none detected)'}",
           ""]

    out.append(f"## Modules ({len(modulos)})")
    out += _recortar([f"  {m}" for m in modulos] or ["  (none)"],
                     MAX_MODULOS, "ficheros")

    out += ["", f"## Tests ({len(tests)} files)"]
    lineas = []
    for t in tests:
        nombres = analisis[t]["tests"]
        lineas.append(f"  {t}: {len(nombres)} tests")
        lineas += [f"    - {n}" for n in nombres[:40]]
    out += _recortar(lineas or ["  (none)"], MAX_TESTS * 4, "líneas")

    rutas_http, comandos = [], []
    for f in codigo:
        if f in tests:
            continue
        rutas_http += analisis[f]["rutas"]
        comandos += analisis[f]["comandos"]

    out += ["", "## HTTP routes"]
    out += _recortar(sorted(set(rutas_http)), MAX_RUTAS, "rutas") or [
        "  (none detected: no Django/Flask/FastAPI/Express/actix/axum/Go "
        "router found)"]
    out += ["", "## CLI commands"]
    out += _recortar(sorted(set(comandos)), MAX_RUTAS, "comandos") or [
        "  (none detected)"]
    return "\n".join(out) + "\n"


def actualizar(proyecto, cache, cambiados, destino=None):
    """Incremental mapeo.txt after an integration: only `cambiados` are read
    again (a customized mapear.sh still runs whole). Returns the path."""
    if _mapear_sh_personalizado(proyecto):
        return generar(proyecto, destino)
    destino = destino or rutas.mapeo(proyecto)
    texto = construir(proyecto, cache, cambiados)
    os.makedirs(os.path.dirname(destino) or ".", exist_ok=True)
    with open(destino, "w", encoding="utf-8") as f:
        f.write(texto)
    return destino


def _mapear_sh_personalizado(proyecto):
    """Path of the project's mapear.sh if the user changed it, else None."""
    propio = rutas.mapear_sh(proyecto)
    base = os.path.join(plantillas.PLANTILLA_DIR, "mapear.sh")
    if not os.path.isfile(propio) or not os.path.isfile(base):
        return None
    return None if filecmp.cmp(propio, base, shallow=False) else propio


def generar(proyecto, destino=None, env=None):
    """Writes mapeo.txt and returns its path, or None if nothing was written.

    A customized `mapear.sh` (different from the bundled one) still wins: the
    user's script is what they want the agent to read.
    """
    destino = destino or rutas.mapeo(proyecto)
    texto = ""
    propio = _mapear_sh_personalizado(proyecto)
    if propio:
        antes = os.path.getmtime(destino) if os.path.exists(destino) else None
        try:
            r = subprocess.run(["bash", propio], cwd=proyecto, env=env,
                               capture_output=True, text=True, timeout=120)
            texto = r.stdout
        except (OSError, subprocess.TimeoutExpired):
            texto = ""
        # Older custom scripts write the file themselves instead of printing.
        if (not texto.strip() and os.path.exists(destino)
                and os.path.getmtime(destino) != antes):
            return destino
    if not texto.strip():
        texto = construir(proyecto)
    os.makedirs(os.path.dirname(destino) or ".", exist_ok=True)
    with open(destino, "w", encoding="utf-8") as f:
        f.write(texto)
    return destino
