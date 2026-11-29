"""Portability lint for the shell templates.

The templates are copied into other users' projects, which may be on
macOS or Windows (WSL/Git Bash). GNU-only constructs fail there silently or
with confusing errors, so they are forbidden here.

This file does not replace testing on the real machine: it only prevents
reintroducing constructs we already know are incompatible.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

# This module analyzes .sh with `bash -n`, `locale`, +x permissions and symlinks:
# on Windows it makes no sense (there it is skipped entirely). Template
# portability is verified on Linux (the CI macOS job was dropped).
pytestmark = pytest.mark.skipif(
    os.name == "nt", reason="lint de plantillas shell: sólo POSIX")

RAIZ = Path(__file__).resolve().parent.parent
SH_DIRS = [RAIZ / "dedalo", RAIZ]
_IGNORAR = {".git", ".mypy_cache", ".pytest_cache", ".ruff_cache",
            "venv", ".venv", "__pycache__", "node_modules",
            # `pip install .` / `pip wheel` leave build/lib/ with a copy of
            # the templates: without this, a local build duplicated the 12 .sh
            # and the portability suite reported 48 extra tests.
            "build", "dist", "dedalo.egg-info",
            # build_linux.sh unpacks copies of the previous build's .sh into
            # packaging/out/: they analyze the old file and fail (no
            # .sh in the repo lives under a directory named `out`).
            "out"}

# (regex, reason, functions where the use is legitimate)
PROHIBIDOS: list[tuple[str, str, tuple[str, ...]]] = [
    # GNU %N does not exist in BSD's date: it returns the literal "%3N" and breaks
    # the duration arithmetic. It is only allowed inside ahora_ms(), which
    # detects the non-numeric output and degrades to perl/seconds.
    (r"date \+%s%3N", "date %3N es GNU; usa ahora_ms()", ("ahora_ms",)),
    (r"head\s+-n\s+-\d", "head -n negativo no existe en BSD", ()),
    (r"\bseq\s+\d", "seq no existe en BSD/macOS; usa while", ()),
    (r"find .*?-printf", "find -printf es sólo GNU", ()),
    (r"sed .*\\s", r"sed POSIX no reconoce \s; usa [[:space:]]", ()),
    (r"\$\{[A-Za-z_][A-Za-z_0-9]*\^\^?\}", "expansión ^ es bash 4+; usa tr", ()),
    (r"\$\{[A-Za-z_][A-Za-z_0-9]*,[^}]*\}", "expansión {a,b} es bash 4+", ()),
    (r"readarray|mapfile", "readarray/mapfile son bash 4+", ()),
    # Resolved for macOS: they move to PROHIBIDOS so they do not come back.
    (r"\btimeout\s+[0-9]",
     "`timeout` no existe en macOS (BSD); usa _timeout()", ()),
    (r"sed -i \"0,/",
     "`sed 0,/re/` es extensión GNU; usa marcar_plan()", ()),
    (r"readlink -f",
     "`readlink -f` es GNU; resuelve symlinks con el bucle while -L", ()),
]


def _bloques_permitidos(lineas: list[str]) -> set[int]:
    """Line numbers that are inside a function with an exception."""
    permitidos: set[int] = set()
    abierta = ""
    for n, linea in enumerate(lineas, 1):
        if not abierta:
            m = re.match(r"^([a-z_][a-z_0-9]*)\s*\(\)\s*\{", linea)
            if m and m.group(1) in {
                f for _, _, fs in PROHIBIDOS for f in fs
            }:
                abierta = m.group(1)
            continue
        permitidos.add(n)
        if linea.strip() == "}":
            abierta = ""
    return permitidos


def _scripts() -> list[Path]:
    """All the .sh in the repo: templates, gate_checks and launchers."""
    out: set[Path] = set()
    for base in SH_DIRS:
        for p in base.rglob("*.sh"):
            if not any(parte in _IGNORAR for parte in p.parts):
                out.add(p.resolve())
    return sorted(out)


def test_hay_plantillas_que_analizar():
    assert len(_scripts()) >= 8


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_sin_crlf(path: Path):
    """With CRLF the shebang `#!/usr/bin/env bash` breaks (`bash\\r`)."""
    crudo = path.read_bytes()
    assert b"\r\n" not in crudo, f"{path.name} tiene finales de línea CRLF"


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_sin_construcciones_gnu(path: Path):
    """Fails if a GNU-only/BSD-broken construct appears."""
    lineas = path.read_text(encoding="utf-8").splitlines()
    permitidos = _bloques_permitidos(lineas)
    offenders = []
    for n, linea in enumerate(lineas, 1):
        if linea.lstrip().startswith("#") or n in permitidos:
            continue
        for patron, motivo, _ in PROHIBIDOS:
            if re.search(patron, linea):
                offenders.append(f"{path.name}:{n}  {motivo}\n    {linea.strip()}")
    assert not offenders, "Construcciones no portables:\n" + "\n".join(offenders)


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_sintaxis_bash(path: Path):
    r = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, f"{path.name}: {r.stderr.strip()}"


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_ejecutable(path: Path):
    """The templates launched with `bash x.sh` do not need it, but the ones
    that go in the destination project's PATH do."""
    if path.name in {"_env.sh", "98_criterio.sh"}:
        pytest.skip("se sourcean/ejecutan con bash explícito")
    assert path.stat().st_mode & 0o111, f"{path.name} no tiene permiso +x"


# ---------------------------------------------------------------------------
# Known pending items: they block Windows and are NOT yet resolved.
# If they disappear, remove them from here (the lint above prevents them from coming back).
# macOS is already resolved: `timeout` and `sed 0,/` have portable alternatives
# (_timeout and marcar_plan) and are now in PROHIBIDOS, not here.
# ---------------------------------------------------------------------------
PENDIENTES_MACOS: set[str] = set()
PENDIENTES_WINDOWS = {
    # The loop, the gate and the default project map are already Python (they
    # do not need bash). Bash remains only for a user-customized mapear.sh and
    # the optional bash engine (dedalo.sh): without Git Bash those paths fail.
    "bash": "mapear.sh personalizado/dedalo.sh siguen siendo bash: requieren WSL2 o Git Bash",
    # "QProcess(\"bash\")" is no longer there: the GUI launches the gate as
    # `python -m dedalo.gate` (or the --dedalo-gate binary).
    # "os.pathsep" is no longer there: app.py joins the PATH with os.pathsep (it was fixed
    # along with the CLI search with .exe/.cmd suffix in modelos.py).
}


def test_pendientes_documentados_no_ocultan_nada_nuevo():
    """Guardrail: the pending allowlist must exist and be explicit,
    so that what still blocks macOS/Windows stays visible."""
    assert PENDIENTES_MACOS == set(), (
        "macOS quedó resuelto: timeout/sed ya no deben estar en pendientes")
    assert set(PENDIENTES_WINDOWS) == {"bash"}, (
        "actualiza PENDIENTES_WINDOWS (y su comentario) al arreglar o "
        "añadir un bloqueo de Windows")
    # Resolved: they are now PROHIBIDOS so they are not reintroduced.
    prohibidos = " | ".join(p for p, _, _ in PROHIBIDOS)
    assert "timeout" in prohibidos
    assert r"sed -i \"0,/" in prohibidos
    assert "readlink -f" in prohibidos


def test_gitattributes_fuerza_lf_para_sh():
    """Without this, a `git clone` on Windows with autocrlf breaks all the .sh."""
    ga = RAIZ / ".gitattributes"
    assert ga.is_file(), "falta .gitattributes"
    texto = ga.read_text(encoding="utf-8")
    assert re.search(r"^\*\.sh\s+text\s+eol=lf$", texto, re.M), (
        ".gitattributes debe fijar `*.sh text eol=lf`")


# ---------------------------------------------------------------------------
# Formats that must not depend on the user's locale
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Portable helpers: _timeout and marcar_plan (base macOS does not ship GNU)
# ---------------------------------------------------------------------------


def test_auto_localizacion_sin_readlink_f(tmp_path):
    """The self-location block of lanzar.sh/acceso.sh must yield the project's
    real path also with absolute, relative and chained symlinks
    (readlink -f does not exist on macOS)."""
    texto = (RAIZ / "lanzar.sh").read_text(encoding="utf-8")
    ini = texto.index('ORIGEN="${BASH_SOURCE')
    fin = texto.index('PROYECTO="$(dirname "$ORIGEN")"', ini)
    fin += len('PROYECTO="$(dirname "$ORIGEN")"')
    bloque = texto[ini:fin]
    assert "readlink -f" not in bloque

    proy = tmp_path / "proy"
    proy.mkdir()
    script = proy / "lanzar.sh"
    script.write_text("set -euo pipefail\n" + bloque
                      + '\necho "P=$PROYECTO"\n', encoding="utf-8")
    enlace = tmp_path / "directo.sh"
    enlace.symlink_to(script)
    relativo = tmp_path / "rel.sh"
    relativo.symlink_to(Path("proy") / "lanzar.sh")

    for entrada in (script, enlace, relativo):
        r = subprocess.run(["bash", str(entrada)], capture_output=True,
                           text=True, cwd=tmp_path)
        assert r.returncode == 0, (entrada, r.stderr)
        assert f"P={proy}" in r.stdout, (entrada, r.stdout)


def test_gui_une_el_path_con_pathsep():
    """Regression: app.py joined the PATH with a hardcoded ":", which corrupts
    the loop's PATH on Windows (separator ';'). It is no longer in
    PENDIENTES_WINDOWS, so this test prevents it from coming back."""
    app = (RAIZ / "dedalo" / "app.py").read_text(encoding="utf-8")
    assert 'env["PATH"] = ":"' not in app, "usa os.pathsep para unir el PATH"
    # The join moved to loop_launch.construir_entorno, shared by the GUI and
    # the MCP server; it is still the place where the PATH is assembled.
    launch = (RAIZ / "dedalo" / "loop_launch.py").read_text(encoding="utf-8")
    assert "os.pathsep" in launch, "usa os.pathsep para unir el PATH"
