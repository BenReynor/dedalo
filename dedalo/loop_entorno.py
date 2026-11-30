"""Where and how a run works: the loop's own working copy, the isolated mode, PR mode and group work."""

import os
import shutil
import sys

from ._motor import motor as _m


def _ciclo_pr(cfg, st, tarea, rama_tarea, iteracion):
    """PR mode: push the task branch, open its pull request and wait for CI.
    A red CI is fed back to the agent for another attempt (the gate runs
    here first, as always). True when green (or the repo has no CI)."""
    from . import modo_pr
    for intento in range(1, max(1, cfg.max_reintentos) + 1):
        numero, url = modo_pr.abrir(cfg.proyecto, rama_tarea, cfg.pr_base,
                                    f"dedalo: {tarea[:100]}",
                                    f"Tarea de plan.md: {tarea}\n\nCriterio: {st.criterio}")
        if numero is None:
            cfg.ultimo_pr = url
            _m.logx(cfg.log, f"PR: no se pudo abrir: {url}")
            return False
        _m.logx(cfg.log, f"PR abierto para «{tarea}»: {url or numero}; esperando el CI")
        estado, detalle = modo_pr.esperar_ci(cfg.proyecto, numero, cfg.pr_espera_s,
                                             cada_s=cfg.pr_cada_s,
                                             sin_checks_s=min(60, cfg.pr_espera_s))
        cfg.ultimo_pr = f"{estado}: {detalle}"
        _m.logx(cfg.log, f"PR CI {estado}: {detalle}")
        if estado in ("verde", "sin_ci"):
            return True
        if estado == "agotado" or intento >= cfg.max_reintentos:
            return False
        # Red: the reason goes back to the agent; new attempt on the same branch.
        st.pre = (f"El CI del pull request falló: {detalle}. Corrígelo; tu cambio anterior "
                  "ya está commiteado en esta rama. ")
        _m.snapshot(cfg.proyecto, st.before)
        st.hecho = 0
        rc = _m.ejecutar_tarea(cfg, st)
        if rc is not None or st.hecho != 1:
            return False
        _m.snapshot(cfg.proyecto, st.after)
        nuevos, _b = _m.cambios_entre(st.before, st.after)
        if nuevos and _m.commit_tarea(cfg.proyecto, nuevos, "dedalo: arreglo del CI: " + tarea[:30],
                                   tarea) != 0:
            return False
    return False

def _siguiente_en_grupo(cfg, texto):
    """Group work: the next task that is free or already ours, with its
    dependencies done in main; a free one is reserved there first (git pull,
    `responsable:`, commit and push; a rejected push means someone was first)."""
    from . import grupo
    from .lista_tareas import poner_clave
    titulo, nota = grupo.tomar_tarea(cfg.proyecto, texto, cfg.grupo_usuario, cfg.grupo_rama)
    if titulo is None:
        _m.logx(cfg.log, f"GRUPO: {nota}")
        return None
    _m.logx(cfg.log, f"GRUPO: «{titulo}» para {cfg.grupo_usuario} ({nota})")
    lineas = texto.split("\n")
    linea = next((i + 1 for i, li in enumerate(lineas) if li.startswith("- [ ] ")
                  and li[6:].strip() == titulo), None)
    if linea is not None:
        with open(cfg.plan_md, "w", encoding="utf-8") as f:
            f.write(poner_clave(texto, linea, "responsable", cfg.grupo_usuario))
    return titulo

def preparar_aislamiento(cfg):
    """Starts the isolated mode when asked (cfg.aislamiento); None to go on,
    or the exit code when it is asked but impossible and the user did not
    accept going on without it."""
    if not getattr(cfg, "aislar", False):
        return None
    from . import aislamiento
    herramienta = aislamiento.detectar(preferida=cfg.aislar_herramienta)
    motivo = "" if herramienta else "no hay bubblewrap, Podman ni Docker instalados"
    if herramienta in ("podman", "docker") and not cfg.aislar_imagen:
        motivo = (f"{herramienta} necesita una imagen con los agentes instalados "
                  "(opción aislar_imagen)")
        herramienta = ""
    if not herramienta:
        if cfg.aislar_o_seguir:
            _m.logx(cfg.log, f"AISLAMIENTO NO DISPONIBLE ({motivo}): sigue SIN aislar, como pediste")
            _m.mensaje(cfg, f"[dedalo] ⚠ sin aislar: {motivo}")
            return None
        _m.logx(cfg.log, f"ABORTADO: aislamiento pedido pero no disponible: {motivo}. Instala "
                      "bubblewrap (Linux) o configura una imagen, o acepta seguir sin aislar")
        _m._incidencia(cfg, "aislamiento_no_disponible", motivo)
        _m.mensaje(cfg, f"[dedalo] ✗ aislamiento no disponible: {motivo}")
        return 1
    original = _m.rutas.carpeta_real(cfg.proyecto)
    agentes = sorted({a for a in (cfg.agente_tarea, cfg.agente_revisor,
                                  cfg.environ.get("AGENTE_JUEZ", "")) if a})
    binarios = [shutil.which(_m.cli_agente(a, cfg)) or "" for a in agentes] + [sys.executable]
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    directorios = [raiz, _m.rutas.dir_scripts(cfg.proyecto),
                   *(os.path.join(original, d) for d in DEPENDENCIAS)]
    cfg.aislamiento = aislamiento.Aislamiento(
        herramienta, original, cfg.proyecto, agentes, cfg.aislar_red, cfg.aislar_imagen,
        registrar=lambda texto: _m.logx(cfg.log, texto), binarios=binarios,
        directorios=directorios)
    cfg.aislamiento.iniciar()
    _m.logx(cfg.log, f"AISLADO: agentes y gate en {herramienta}; red cerrada salvo "
                  f"{len(cfg.aislamiento.lista)} hosts permitidos")
    return None

# Untracked dependency folders the copy borrows from the user's folder.
DEPENDENCIAS = ("node_modules", ".venv", "venv", "target", "src-tauri/target")

def preparar_copia(original, base, correr_git=None):
    """Path of the loop's own git worktree (`rutas.dir_copia`) on `base`,
    created or reused, with the user's dependency folders linked in; or ""
    when it cannot be used (then the loop works in the user's folder).

    With it, the user can open, test and edit their folder while the loop
    runs; branches and results are the same.
    """
    correr_git = correr_git or (lambda *a: _m.run_git(original, *a))
    copia = _m.rutas.dir_copia(original)
    if os.path.isdir(os.path.join(copia, ".git")) or os.path.isfile(os.path.join(copia, ".git")):
        rc, sucio, _ = _m.run_git(copia, "status", "--porcelain")
        if rc != 0 or sucio.strip():
            return ""
        if _m.run_git(copia, "checkout", "-q", "--detach", base)[0] != 0:
            return ""
    else:
        os.makedirs(os.path.dirname(copia), exist_ok=True)
        correr_git("worktree", "prune")
        if correr_git("worktree", "add", "-q", "--detach", copia, base)[0] != 0:
            return ""
    for dep in DEPENDENCIAS:
        origen, destino = os.path.join(original, dep), os.path.join(copia, dep)
        if os.path.isdir(origen) and not os.path.lexists(destino):
            try:
                os.symlink(origen, destino, target_is_directory=True)
            except OSError:
                continue
            _excluir_enlace(copia, dep)
    return copia

def _excluir_enlace(copia, dep):
    """Keeps a borrowed dependency link out of git.

    `.gitignore` rules like `node_modules/` only match directories and git
    sees a symlink as a file, so the link would show up untracked, could end
    up in a task commit and would make the copy look dirty on the next run.
    A slash-less `/<dep>` line in the shared info/exclude matches the link
    (and the user's real folder, already ignored there).
    """
    if _m.run_git(copia, "check-ignore", "-q", dep)[0] == 0:
        return
    rc, comun, _ = _m.run_git(copia, "rev-parse", "--git-common-dir")
    if rc != 0:
        return
    comun = comun.strip()
    if not os.path.isabs(comun):
        comun = os.path.join(copia, comun)
    exclude = os.path.join(comun, "info", "exclude")
    os.makedirs(os.path.dirname(exclude), exist_ok=True)
    try:
        with open(exclude, encoding="utf-8") as f:
            actual = f.read()
    except OSError:
        actual = ""
    linea = "/" + dep
    if linea not in actual.splitlines():
        with open(exclude, "a", encoding="utf-8") as f:
            f.write(("" if not actual or actual.endswith("\n") else "\n")
                    + f"# dedalo: dependency borrowed by the working copy\n{linea}\n")

def _destino_integracion(cfg):
    """Where to integrate the run: the user's folder when the work branch is
    checked out there (git does not allow it in two worktrees), else the copy."""
    original = _m.rutas.carpeta_real(cfg.proyecto)
    if original == cfg.proyecto:
        return cfg.proyecto
    _rc, actual, _ = _m.run_git(original, "rev-parse", "--abbrev-ref", "HEAD")
    return original if actual.strip() == cfg.rama_trabajo else cfg.proyecto
