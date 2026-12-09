#!/usr/bin/env python3
"""Git operations of the native loop (port of the git sections of
dedalo.sh: snapshot, iteracion_sin_trabajo, commit/merge, revert,
diff_para_revisor, registrar_leccion and preparar_ramas).

No PySide dependencies. Git commands are run with run_con_timeout
(defensive cap; the local tree should not hang). All paths
are passed as separate arguments (never quoted), same as the bash fix
for diffs with spaces.
"""

import os
import re
import shutil
import subprocess
import time
from collections import Counter

from .loop_proceso import run_con_timeout

# Pattern of caches/derived files that NEVER enter the diff nor the commits
# (same list as the grep -vE of snapshot() in the script).
_CACHES = re.compile(
    r"(^|/)(__pycache__|\.pytest_cache|\.mypy_cache|node_modules|\.venv|venv)/"
    r"|\.pyc$|\.pyo$"
    # Temporary files Vite/Vitest leave next to their config when a build is cut short.
    r"|(^|/)vite(st)?\.config\.[cm]?[jt]s\.timestamp-[^/]+\.mjs$")

# Control files of the framework itself: loop traceability, not the
# agent's. Comes from the script's CONTROL variable. When used it is anchored
# `^(?P<control>...)$` so that "plan.md" does not swallow "docs/plan.md".
CONTROL = (
    r"plan\.md|lecciones\.md|CONTEXTO\.md|progreso\.log|gate\.sh|dedalo\.sh"
    r"|mapear\.sh|mapeo\.txt|endpoints\.txt|metrics\.jsonl|incidencias\.jsonl"
    r"|estado_loop\.json|gate_ultimo\.log|verificacion_pendiente\.json"
    r"|gate_checks(/.*)?|\.dedalo(/.*)?|\.dedalo_review(/.*)?")


def run_git(proyecto, *args, timeout=60):
    """`git -C <proyecto> <args>`; returns (rc, stdout, stderr)."""
    rc, salida, _t = run_con_timeout(
        ["git", "-C", str(proyecto)] + list(args), timeout,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = salida[0].decode("utf-8", "replace") if salida and salida[0] else ""
    err = salida[1].decode("utf-8", "replace") if salida and salida[1] else ""
    return rc, out, err


def _ok(proyecto, *args):
    return run_git(proyecto, *args)[0] == 0


def snapshot(proyecto, destino):
    """Writes to `destino` the sorted list of changed files, like
    `git status --porcelain`.

    Port of snapshot(): strips the 3-character status prefix, keeps the
    quoted paths git puts (spaces), and filters caches. The CONTROL
    file stripping is done LATER (cambios_entre), just as the
    script separates snapshot() from iteracion_sin_trabajo().
    """
    _, out, _ = run_git(proyecto, "-c", "core.quotepath=false",
                        "status", "--porcelain")
    lineas = []
    for linea in out.splitlines():
        if len(linea) < 4:
            continue
        ruta = linea[3:]
        if _CACHES.search(ruta):
            continue
        lineas.append(ruta)
    with open(destino, "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(lineas)) + ("\n" if lineas else ""))


def _leer(fichero):
    if not os.path.exists(fichero):
        return []
    with open(fichero, encoding="utf-8") as f:
        return [linea for linea in f.read().splitlines() if linea]


def cambios_entre(before_path, after_path, control=CONTROL):
    """Compares two snapshots excluding CONTROL, symmetrically.

    Port of iteracion_sin_trabajo(): returns (nuevos, borrados). A file
    that disappears from the agent's status is also work (it deleted it). The
    result is a multiset (comm -13 / -23), like the script's sort+comm. If both
    are empty there was no work.
    """
    rx = re.compile(r"^(?:" + control + r")$")
    antes = Counter(linea for linea in _leer(before_path) if not rx.match(linea))
    despues = Counter(linea for linea in _leer(after_path) if not rx.match(linea))
    nuevos = list((despues - antes).elements())
    borrados = list((antes - despues).elements())
    return nuevos, borrados


# stderr of the last failed commit_tarea(), for the loop to log it.
ULTIMO_ERROR = {"git": ""}
# New paths the last commit_tarea() skipped because .gitignore covers them.
OMITIDAS_IGNORADAS = []


# Generated or dependency dirs: new ignored files there are expected.
_GENERADOS = ("node_modules/", "target/", "dist/", "build/", ".venv/", "venv/",
              "__pycache__/", ".dedalo/", ".pytest_cache/", ".mypy_cache/",
              ".ruff_cache/", "coverage/", ".next/", ".svelte-kit/", ".turbo/")


def ignoradas_presentes(proyecto):
    """Untracked paths .gitignore covers right now (ignored dirs collapsed)."""
    rc, out, _ = run_git(proyecto, "-c", "core.quotepath=false", "ls-files",
                         "--others", "--ignored", "--exclude-standard", "--directory")
    return set(out.splitlines()) if rc == 0 else set()


def ignoradas_fuente(proyecto, rutas):
    """New paths among `rutas` that .gitignore keeps out of the commit and that
    do not look generated (build output, dependencies, caches).

    A gate that passes thanks to such a file proves nothing: the commit will
    not carry it and the branch can be broken.
    """
    fuera = []
    for a in rutas or []:
        ruta = a.strip().strip('"')
        if not ruta or any(("/" + ruta).find("/" + g) != -1 for g in _GENERADOS):
            continue
        if ruta.endswith((".pyc", ".log", ".tmp")):
            continue
        if (not _ok(proyecto, "ls-files", "--error-unmatch", "--", ruta)
                and os.path.lexists(os.path.join(proyecto, ruta))
                and _ok(proyecto, "check-ignore", "-q", "--", ruta)):
            fuera.append(ruta)
    return fuera


def commit_tarea(proyecto, archivos, subject, cuerpo):
    """`git add -A -- <archivos> && git commit -q -m <subject> -m <cuerpo>`.

    Returns 0 if the commit was created. Paths come from `git status
    --porcelain`: quotes are stripped and a path that neither exists nor is
    tracked is skipped, because a single unmatched pathspec makes `git add`
    stage NOTHING (rc 128) and the task's work was left uncommitted. `-A`
    records deletions too. On failure, git's stderr is in ULTIMO_ERROR["git"].
    With no files it does nothing (same as the bash `[ -n ]` guard).
    """
    ULTIMO_ERROR["git"] = ""
    OMITIDAS_IGNORADAS.clear()
    versionadas, nuevas = [], []
    for a in archivos:
        ruta = a.strip().strip('"')
        if not ruta:
            continue
        if _ok(proyecto, "ls-files", "--error-unmatch", "--", ruta):
            versionadas.append(ruta)
        elif os.path.lexists(os.path.join(proyecto, ruta)):
            # A new path under .gitignore made `git add` fail for the whole
            # commit (POS #160): skip it and let the loop report it.
            if _ok(proyecto, "check-ignore", "-q", "--", ruta):
                OMITIDAS_IGNORADAS.append(ruta)
            else:
                nuevas.append(ruta)
    if not versionadas and not nuevas:
        return 0
    # Tracked paths go through `add -u`: it records changes and deletions
    # even when the path is now in .gitignore, where `add -A` refuses.
    for args, rutas in ((("add", "-u", "--"), versionadas),
                        (("add", "-A", "--"), nuevas)):
        if not rutas:
            continue
        rc, _, err = run_git(proyecto, *args, *rutas)
        if rc != 0:
            ULTIMO_ERROR["git"] = err.strip()
            return rc
    rc, _, err = run_git(proyecto, "commit", "-q", "-m", subject, "-m", cuerpo)
    ULTIMO_ERROR["git"] = err.strip() if rc else ""
    return rc

def merge_ff(proyecto, rama):
    """`git merge -q --ff-only <rama>`; rc 0 if the fast-forward went well."""
    return run_git(proyecto, "merge", "-q", "--ff-only", rama)[0]


def borrar_rama(proyecto, rama, fuerza=False):
    flag = "-D" if fuerza else "-d"
    return run_git(proyecto, "branch", "-q", flag, rama)[0]


def checkout(proyecto, rama, crear=False, desde=None):
    args = ["checkout", "-q", "-b", rama] + ([desde] if desde else []) \
        if crear else ["checkout", "-q", rama]
    return run_git(proyecto, *args)[0]


def rama_existe(proyecto, rama):
    """rev-parse --verify with -q: True if the ref exists (local or origin)."""
    return _ok(proyecto, "rev-parse", "--verify", "-q", rama)


def preparar_ramas(proyecto, rama_base, rama_run, rama_trabajo):
    """Port of lines 964-1017 of dedalo.sh: creates/reuses RAMA_RUN
    from RAMA_BASE and resolves RAMA_TRABAJO (main / existing /
    tracking origin / new from RAMA_RUN).

    Returns (effective_rama_trabajo, messages) to log. If the base
    branch could not be created it returns (None, messages) and the caller aborts.
    """
    mensajes = []
    if rama_existe(proyecto, rama_run):
        checkout(proyecto, rama_run)
        mensajes.append(f"[dedalo] Reusando rama {rama_run}")
    elif checkout(proyecto, rama_run, crear=True, desde=rama_base) != 0:
        mensajes.append(f"[dedalo] ✗ no se pudo crear {rama_run} desde "
                        f"{rama_base} (¿árbol sucio?).")
        return None, mensajes
    else:
        mensajes.append(f"[dedalo] Rama base: {rama_run} (desde {rama_base})")

    if rama_trabajo and rama_trabajo != rama_run:
        if rama_trabajo in ("master", "main"):
            if checkout(proyecto, rama_trabajo) != 0:
                checkout(proyecto, rama_trabajo, crear=True, desde=rama_run)
            mensajes.append("[dedalo] Trabajando en la rama principal "
                            f"{rama_trabajo} (sin rama paralela)")
        elif rama_existe(proyecto, rama_trabajo):
            checkout(proyecto, rama_trabajo)
            mensajes.append("[dedalo] Trabajando en la rama existente "
                            f"{rama_trabajo}")
        elif rama_existe(proyecto, "origin/" + rama_trabajo):
            checkout(proyecto, rama_trabajo, crear=True,
                     desde="origin/" + rama_trabajo)
            mensajes.append("[dedalo] Trabajando en "
                            f"{rama_trabajo} (seguimiento de origin/{rama_trabajo})")
        else:
            checkout(proyecto, rama_trabajo, crear=True, desde=rama_run)
            mensajes.append("[dedalo] Creada la rama de trabajo "
                            f"{rama_trabajo} (desde {rama_run})")
    else:
        rama_trabajo = rama_run
        mensajes.append(f"[dedalo] Rama de trabajo (default): {rama_trabajo}")
    return rama_trabajo, mensajes


def revertir(proyecto, control=CONTROL):
    """Reverts the working tree to the HEAD state (task branch without advancing).

    Port of revertir(): removes new (untracked) files, restores the
    deleted and modified ones from HEAD. The framework CONTROL files
    are not touched. Paths quoted by git (spaces) are normalized.
    """
    rx = re.compile(r"^(?:" + control + r")$")

    def _borrar(ruta):
        ruta_abs = os.path.join(proyecto, ruta)
        if os.path.isdir(ruta_abs) and not os.path.islink(ruta_abs):
            shutil.rmtree(ruta_abs, ignore_errors=True)
        else:
            try:
                os.unlink(ruta_abs)
            except OSError:
                pass

    # --no-renames: an intent-to-add file (git add -N, used for the reviewer's
    # diff) next to a deleted one can be reported as a rename "R old -> new".
    _, out, _ = run_git(proyecto, "status", "--porcelain", "--no-renames")
    for linea in out.splitlines():
        if len(linea) < 4:
            continue
        estado = linea[:2]
        ruta = linea[3:].strip('"')
        if not ruta or rx.match(ruta):
            continue
        if estado == "??":
            _borrar(ruta)
        elif "A" in estado:
            # New file present in the index, including intent-to-add (" A")
            # entries: `git checkout --` does not remove those, which used to
            # leave a discarded task's files behind for the next task.
            run_git(proyecto, "rm", "-q", "--cached", "-r", "--force", "--", ruta)
            _borrar(ruta)
        else:
            run_git(proyecto, "reset", "-q", "--", ruta)
            run_git(proyecto, "checkout", "--", ruta)


def diff_para_revisor(proyecto, control=CONTROL):
    """Diff of the iteration for the reviewer, excluding CONTROL files.

    Port of diff_revision(): marks intent-to-add (git add -N) so new
    files enter the diff, and passes the paths as separate pathspecs
    (never a multiline list in a single argument). Returns
    (stat, diff). With no changes it returns the text "(sin cambios fuera de
    archivos CONTROL)".
    """
    rx = re.compile(r"^(?:" + control + r")$")
    run_git(proyecto, "add", "-N", "-A")
    _, out, _ = run_git(proyecto, "diff", "--name-only")
    archivos = [linea for linea in out.splitlines()
                if linea and not rx.match(linea.strip('"'))]
    if not archivos:
        return "(sin cambios fuera de archivos CONTROL)", ""
    _, stat, _ = run_git(proyecto, "diff", "--stat", "--", *archivos)
    _, diff, _ = run_git(proyecto, "diff", "--", *archivos)
    return stat, ("#----- diff (excluye archivos CONTROL del framework) -----#\n"
                  + diff)


def registrar_leccion(lecciones, titulo, sintoma, causa, prevencion):
    """Adds a lesson to lecciones.md (project memory)."""
    fecha = time.strftime("%Y-%m-%d %H:%M")
    with open(lecciones, "a", encoding="utf-8") as f:
        f.write(f"\n## {fecha} — {titulo}\n"
                f"- Síntoma: {sintoma}\n"
                f"- Causa: {causa}\n"
                f"- Prevención: {prevencion}\n")


def cambios_pendientes(proyecto, control=CONTROL):
    """Uncommitted paths outside the framework's CONTROL files and caches."""
    rx = re.compile(r"^(?:" + control + r")$")
    _, out, _ = run_git(proyecto, "-c", "core.quotepath=false",
                        "status", "--porcelain", "--untracked-files=all")
    rutas = []
    for linea in out.splitlines():
        if len(linea) < 4:
            continue
        ruta = linea[3:].strip('"')
        if " -> " in ruta:  # rename: keep the new path
            ruta = ruta.split(" -> ", 1)[1].strip('"')
        if ruta and not rx.match(ruta) and not _CACHES.search(ruta):
            rutas.append(ruta)
    return rutas


def guardar_parcial(proyecto, mensaje, control=CONTROL):
    """Stashes a half-done task's work (tracked and new files) with a name.

    Returns the stash description ("stash@{0}: …"), "" if there was nothing
    to keep, or None if the stash failed: the caller must then leave the work
    where it is. CONTROL files are left alone.

    Intent-to-add entries are dropped first: the reviewer's diff leaves them
    (`git add -N`) and with them `git stash` refuses to run.
    """
    rutas = cambios_pendientes(proyecto, control)
    if not rutas:
        return ""
    run_git(proyecto, "reset", "-q", "--", *rutas)
    rc, _, err = run_git(proyecto, "stash", "push", "-u", "-q", "-m", mensaje,
                         "--", *rutas)
    if rc != 0:
        ULTIMO_ERROR["git"] = err.strip()
        return None
    _, out, _ = run_git(proyecto, "stash", "list", "-n", "1")
    return out.strip()


_RAMA_RUN = re.compile(r"^dedalo/\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}$")


def ultima_rama_run(proyecto, rama_base):
    """Most recent run branch that continues `rama_base` with unmerged work.

    Run branches are named dedalo/<date>, so name order is time order. A run
    qualifies when `rama_base` is its ancestor and it has commits that the base
    lacks: that is the work of an interrupted run, which a new run must
    continue instead of redoing it from the stale base.
    """
    _, out, _ = run_git(proyecto, "for-each-ref", "--format=%(refname:short)",
                        "refs/heads/dedalo/")
    ramas = sorted((r.strip() for r in out.splitlines()
                    if _RAMA_RUN.match(r.strip())), reverse=True)
    for rama in ramas:
        if not _ok(proyecto, "merge-base", "--is-ancestor", rama_base, rama):
            continue
        _, n, _ = run_git(proyecto, "rev-list", "--count", f"{rama_base}..{rama}")
        if n.strip().isdigit() and int(n.strip()) > 0:
            return rama
        return None  # newest descendant is already merged: nothing pending
    return None


def limpiar_ramas(proyecto, principal, conservar=()):
    """Deletes dedalo/<run> and dedalo/tareas/* branches whose work is fully in
    `principal`; keeps dedalo/bloqueadas/*, the checked-out branch and
    `conservar`. Returns the deleted names (BUGS_CONOCIDOS #3: 120 branches
    piled up in one project).
    """
    if not principal or not _ok(proyecto, "rev-parse", "--verify", "-q", principal):
        return []
    _rc, actual, _ = run_git(proyecto, "rev-parse", "--abbrev-ref", "HEAD")
    _rc, out, _ = run_git(proyecto, "for-each-ref", "--format=%(refname:short)",
                          "refs/heads/dedalo/")
    borradas = []
    for rama in (r.strip() for r in out.splitlines()):
        if (not rama or rama.startswith("dedalo/bloqueadas/") or rama == actual.strip()
                or rama == principal or rama in conservar):
            continue
        if not (_RAMA_RUN.match(rama) or rama.startswith("dedalo/tareas/")):
            continue
        if _ok(proyecto, "merge-base", "--is-ancestor", rama, principal):
            if run_git(proyecto, "branch", "-q", "-D", rama)[0] == 0:
                borradas.append(rama)
    return borradas


def ramas_bloqueadas(proyecto):
    """dedalo/bloqueadas/* branches (kept work of blocked tasks)."""
    _rc, out, _ = run_git(proyecto, "for-each-ref", "--format=%(refname:short)",
                          "refs/heads/dedalo/bloqueadas/")
    return [r.strip() for r in out.splitlines() if r.strip()]

