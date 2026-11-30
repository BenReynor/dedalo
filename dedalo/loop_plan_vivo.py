"""The plan while a run is going: tasks queued over the MCP, tasks agents propose, phase pauses and [PARAR] stops."""

import json
import os
import re
import time

from ._motor import motor as _m

TAREAS_NUEVAS = "tareas_nuevas.md"

PROPUESTAS = "propuestas.json"

_TAREA_PENDIENTE = re.compile(r"^- \[ \] (.+)$")

def _bloques_pendientes(texto):
    """[(title, block lines)] of the pending tasks of a plan, with their keys."""
    lineas = texto.split("\n")
    bloques, i = [], 0
    while i < len(lineas):
        m = _TAREA_PENDIENTE.match(lineas[i])
        if not m:
            i += 1
            continue
        fin = i + 1
        while fin < len(lineas) and lineas[fin].strip() and re.match(r"[ \t]", lineas[fin]):
            fin += 1
        bloques.append((m.group(1).strip(), i, fin))
        i = fin
    return bloques

def leer_propuestas(proyecto):
    try:
        with open(_m.rutas.estado(proyecto, PROPUESTAS), encoding="utf-8") as f:
            return list(json.load(f))
    except (OSError, ValueError):
        return []

def guardar_propuestas(proyecto, propuestas):
    ruta = _m.rutas.estado(proyecto, PROPUESTAS)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(propuestas, f, ensure_ascii=False, indent=2)
    os.replace(ruta + ".tmp", ruta)

def apartar_propuestas(cfg, plan_antes, tarea):
    """Moves the pending tasks the agent ADDED to plan.md during its task into
    the proposals queue (propuestas.json); returns how many. Tasks that were
    already there, edits to them and done/blocked marks are left alone."""
    previas = {titulo for titulo, _i, _f in _bloques_pendientes(plan_antes)}
    texto = _m._leer(cfg.plan_md)
    lineas = texto.split("\n")
    nuevas = [(t, i, f) for t, i, f in _bloques_pendientes(texto) if t not in previas]
    if not nuevas:
        return 0
    propuestas = leer_propuestas(cfg.proyecto)
    siguiente = 1 + max([p.get("n", 0) for p in propuestas] or [0])
    for titulo, i, fin in nuevas:
        propuestas.append({"n": siguiente, "titulo": titulo, "bloque": "\n".join(lineas[i:fin]),
                           "propuesta_por": tarea, "fecha": time.strftime("%Y-%m-%d %H:%M")})
        siguiente += 1
    for _titulo, i, fin in reversed(nuevas):
        del lineas[i:fin]
    with open(cfg.plan_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas))
    guardar_propuestas(cfg.proyecto, propuestas)
    return len(nuevas)

def incorporar_tareas_nuevas(cfg):
    """Appends the queued tasks (MCP `agregar_tareas`) to plan.md.

    Editing plan.md while a loop runs means editing the task branch it has
    checked out: on ARGUS (2026-11-28) tasks were added that way by hand. The
    queue lives in the project's state (untracked) and is drained here, at the
    top of every iteration, on the branch the loop is on. Returns the number of
    tasks added.
    """
    ruta = _m.rutas.estado(cfg.proyecto, TAREAS_NUEVAS)
    try:
        with open(ruta, encoding="utf-8") as f:
            texto = f.read().strip("\n")
    except OSError:
        return 0
    n = sum(1 for li in texto.splitlines() if li.startswith("- [ ] "))
    if n:
        with open(cfg.plan_md, encoding="utf-8") as f:
            plan = f.read()
        with open(cfg.plan_md, "w", encoding="utf-8") as f:
            f.write(plan.rstrip("\n") + "\n" + texto + "\n")
    try:
        os.unlink(ruta)
    except OSError:
        pass
    if n:
        _m.logx(cfg.log, f"TAREAS AÑADIDAS al plan: {n}")
    return n

def _pausa_pendiente(plan_md):
    """Text of a `- [PARAR] …` line found before the next pending task.

    Lets a plan say "stop here" (end of a phase): the loop stops before
    starting the next task and turns the line into `- [PARADO]` so the next
    launch goes on.
    """
    for linea in _m._leer(plan_md).splitlines():
        if linea.startswith("- [ ] "):
            return None
        if linea.upper().startswith("- [PARAR]"):
            return linea[len("- [PARAR]"):].strip() or "pausa del plan"
    return None

PAUSA_FASE = "pausa_fase.txt"

def _pausa_de_fase(plan_md, siempre=False, ya=""):
    """(phase, manual checks) when the next pending task opens a new phase and
    the phase just finished asks for a pause (`| pausa` in its `## ` header, or
    `siempre` = the project option «stop after each phase»); else None.

    `ya` is the phase already paused at (state file), so a relaunch goes on.
    """
    lineas = _m._leer(plan_md).splitlines()
    fase, previa, hubo_tarea = "", "", False
    for linea in lineas:
        if linea.startswith("## "):
            if hubo_tarea:
                previa = fase
            fase, hubo_tarea = linea, False
            continue
        if linea.startswith("- [ ] "):
            if hubo_tarea or not previa or previa == ya:
                return None
            if not (siempre or re.search(r"\|\s*pausa\b", previa, re.I)):
                return None
            return previa, _verificacion_manual(lineas, previa)
        if re.match(r"- \[[xXB]\] ", linea):
            hubo_tarea = True
    return None

def _verificacion_manual(lineas, cabecera):
    """Bullets under a «Verificación manual» heading inside that phase."""
    dentro = en_lista = False
    puntos = []
    for linea in lineas:
        if linea == cabecera:
            dentro = True
            continue
        if dentro and linea.startswith("## "):
            break
        if dentro and re.match(r"#{3,}\s*verificaci[oó]n manual", linea, re.I):
            en_lista = True
            continue
        if en_lista:
            if linea.startswith("#"):
                break
            if re.match(r"\s*[-*] ", linea):
                puntos.append(linea.strip()[2:].strip())
    return puntos

def _consumir_pausa(plan_md):
    """Turns the first `- [PARAR]` line into `- [PARADO]`."""
    lineas = _m._leer(plan_md).splitlines(keepends=True)
    for i, linea in enumerate(lineas):
        if linea.upper().startswith("- [PARAR]"):
            lineas[i] = "- [PARADO]" + linea[len("- [PARAR]"):]
            with open(plan_md, "w", encoding="utf-8") as f:
                f.write("".join(lineas))
            return True
    return False

def _pausas_antes_de_tarea(cfg, iteracion):
    """Checks done before starting a task: pause asked from the phone,
    lessons archive, queued tasks, end-of-phase pause and `[PARAR]`. True when
    the run must stop here (shared by the loop in a row and the lanes)."""
    pausa_remota = _m.rutas.estado(cfg.proyecto, "pausa_remota")
    if _m.rutas.es_nuevo(cfg.proyecto) and os.path.exists(pausa_remota):
        os.remove(pausa_remota)
        _m.logx(cfg.log, "PAUSA DEL PLAN: pedida desde el móvil; relanza para continuar")
        _m._notificar(cfg, "fin", detalle="pausa pedida desde el móvil")
        return True
    archivadas = _m.archivar_lecciones(cfg)
    if archivadas:
        _m.logx(cfg.log, f"lecciones.md compactado: {archivadas} lecciones antiguas archivadas")
        _m._commit_memoria(cfg, "lecciones archivadas", iteracion)
    if incorporar_tareas_nuevas(cfg):
        _m._commit_memoria(cfg, "tareas añadidas", iteracion)
    nuevo_formato = _m.rutas.es_nuevo(cfg.proyecto)
    ruta_pf = _m.rutas.estado(cfg.proyecto, PAUSA_FASE)
    de_fase = _pausa_de_fase(cfg.plan_md, cfg.pausa_por_fase and nuevo_formato,
                             _m._leer(ruta_pf).strip() if nuevo_formato else "")
    if de_fase is not None:
        fase, puntos = de_fase
        nombre_fase = fase.lstrip("# ").split("|")[0].strip()
        if re.search(r"\|\s*pausa\b", fase, re.I):
            # Header marker: consumed in plan.md itself, like [PARAR].
            texto_plan = _m._leer(cfg.plan_md)
            with open(cfg.plan_md, "w", encoding="utf-8") as f:
                f.write(texto_plan.replace(
                    fase, re.sub(r"(\|\s*)pausa\b", r"\1pausado", fase, flags=re.I), 1))
            _m._commit_memoria(cfg, f"pausa de fase: {nombre_fase}", iteracion)
        else:
            try:
                os.makedirs(os.path.dirname(ruta_pf), exist_ok=True)
                with open(ruta_pf, "w", encoding="utf-8") as f:
                    f.write(fase)
            except OSError:
                pass
        lista = "".join(f"\n  - {p}" for p in puntos)
        _m.logx(cfg.log, f"PAUSA DEL PLAN: fase terminada «{nombre_fase}»; pruébala y "
                      "relanza para seguir" + (f". Verificación manual:{lista}" if lista else ""))
        print(f"[dedalo] ⏸ Fase terminada: {nombre_fase}")
        _m._notificar(cfg, "fin", detalle=f"fase terminada: {nombre_fase}"
                   + (f" — comprobar:{lista}" if lista else ""))
        return True
    pausa = _pausa_pendiente(cfg.plan_md)
    if pausa is not None:
        _consumir_pausa(cfg.plan_md)
        _m._commit_memoria(cfg, f"pausa: {pausa}", iteracion)
        _m.logx(cfg.log, f"PAUSA DEL PLAN: {pausa} (marcada [PARADO]; relanza "
                      "para continuar)")
        print(f"[dedalo] ⏸ Pausa del plan: {pausa}")
        _m._notificar(cfg, "fin", detalle=f"pausa del plan: {pausa}")
        return True
    return False
