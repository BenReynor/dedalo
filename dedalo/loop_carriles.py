"""Coordinator of the parallel mode (lanes): launches ready tasks in their own copies and integrates them one by one."""


import json
import os
import time

from ._motor import motor as _m

COMPARTIDOS_CARRIL = ("plan.md", "lecciones.md", "CONTEXTO.md", "mapeo.txt")

REHACER_CONFLICTO = 2

def _claves_en_carril(lane, tarea):
    """Per-task agent/model/reviewer/gate for a lane (same rules as in a row)."""
    claves = _m.claves_tarea(lane.plan_md, tarea)
    if claves:
        lane.agente_tarea, lane.modelo_tarea = _m.agente_para(
            claves, (lane.agente_tarea, lane.modelo_tarea), _m.pesos_del_proyecto(lane.environ))
        if claves.get("revisor") and claves["revisor"] != "auto":
            lane.revisor, lane.modelo_revisor = claves["revisor"], ""
        if claves.get("modelo_revisor"):
            lane.modelo_revisor = claves["modelo_revisor"]
    if lane.revision_cruzada and lane.revisor and not (claves.get("revisor")
                                                       or claves.get("modelo_revisor")):
        revisor, _nota = _m.loop_agentes.revisor_cruzado(
            lane, lane.agente_tarea, lane.modelo_tarea, lane.revisor, lane.modelo_revisor)
        if revisor != lane.revisor:
            lane.revisor, lane.modelo_revisor = revisor, ""
    lane.gate_sel, lane.gate_extra = _m.gate_de_tarea(lane.plan_md, tarea, claves)
    lane.gate_parcial = bool(lane.gate_sel or lane.gate_extra)

def _correr_carril(lane, st, terminadas, tarea):
    """Thread body of a lane: the same executor as in a row, on its copy."""
    rc = None
    try:
        from .ejecutor import ejecutar
        res = ejecutar(lane, st)
        rc = res.rc
        _m.logx(lane.log, f"CARRIL resultado «{tarea}»: {res.estado}"
                       + (f" ({res.motivo[:120]})" if res.motivo else ""))
    except Exception as e:  # noqa: BLE001 - a lane must always report back
        _m.logx(lane.log, f"CARRIL: error en «{tarea}»: {type(e).__name__}: {e}")
        st.hecho = 0
    finally:
        try:
            _m.snapshot(lane.proyecto, st.after)
        except OSError:
            pass
        terminadas.put((tarea, rc))

def _tareas_nuevas_del_carril(cfg, plan_carril_antes, lane):
    """Tasks the agent added to its copy of plan.md go to the coordinator's
    queue (only the coordinator writes plan.md)."""
    previas = {t for t, _i, _f in _m._bloques_pendientes(plan_carril_antes)}
    texto = _m._leer(lane.plan_md)
    lineas = texto.split("\n")
    nuevas = ["\n".join(lineas[i:f]) for t, i, f in _m._bloques_pendientes(texto) if t not in previas]
    if nuevas:
        cola = _m.rutas.estado(cfg.proyecto, _m.TAREAS_NUEVAS)
        os.makedirs(os.path.dirname(cola), exist_ok=True)
        with open(cola, "a", encoding="utf-8") as f:
            f.write("\n".join(nuevas) + "\n")
    return len(nuevas)

def _registrar_cambios(cfg, informe):
    ruta = _m.rutas.estado(cfg.proyecto, "registro_cambios.jsonl")
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "a", encoding="utf-8") as f:
        f.write(json.dumps({**informe, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")},
                           ensure_ascii=False) + "\n")

def _bloquear_carril(cfg, lane, d, tarea, motivo_txt):
    fecha_run = d["rama_run"].split("/")[1]
    conservada = _m._conservar_bloqueada(lane, fecha_run, d["iteracion"], tarea)
    _m._marcar(cfg, "B", tarea)
    _m._notificar(cfg, "bloqueada", tarea=tarea)
    _m.logx(cfg.log, f"tarea BLOQUEADA [carril {d['slot']}]: {tarea}"
                  + (f" (trabajo en {conservada})" if conservada else ""))
    _m._incidencia(cfg, "bloqueada", motivo_txt, tarea=tarea, iteracion=d["iteracion"],
                rama=d["rama_tarea"])
    _m.registrar_leccion(cfg.lecciones, f"Tarea bloqueada: {tarea}",
                      "No se completó en su carril.", motivo_txt,
                      "Reformular la tarea, dividirla o revisar el criterio.")

def _explicar_fuera_de_zona(lane, tarea, zona, archivos, iteracion):
    """Asks the task's agent, once and briefly, why it touched files outside
    its zone; the answer goes into the change log ("" if it gives none)."""
    salida = lane.tmp("fuera_zona")
    prompt = (f"Has terminado la tarea «{tarea}», cuya zona es «{zona}». Tocaste estos "
              "archivos fuera de esa zona:\n" + "\n".join(f"- {a}" for a in archivos[:20])
              + "\nNo cambies nada. Responde solo con una línea por archivo: "
                "«ruta: por qué hacía falta».")
    try:
        _m.run_agente(lane, lane.agente_tarea, salida, lane.modelo_tarea, prompt, tarea,
                   iteracion, rol="revisor")
        texto = _m._leer(salida).strip()
    except OSError:
        texto = ""
    finally:
        for f in (salida, salida + ".err"):
            try:
                os.unlink(f)
            except OSError:
                pass
    return texto[-1500:]

def _integrar_carril(cfg, d, tarea, estado):
    """Coordinator side of a finished lane: commit in its copy, integrate in
    the run branch (queue), mark plan.md, lessons, map and change report.
    Returns "hecha", "bloqueada", "rehacer" or "esperar" (it overlaps files
    another lane in progress is changing)."""
    from . import carriles
    lane, st, rama_run, rama_tarea = d["lane"], d["st"], d["rama_run"], d["rama_tarea"]
    if st.hecho != 1:
        motivo = (lane.ultimo_motivo or {}).get("motivo") or "no pasó el gate o el revisor"
        _bloquear_carril(cfg, lane, d, tarea, str(motivo))
        return "bloqueada"
    if not d.get("commiteada"):
        _tareas_nuevas_del_carril(cfg, d["plan_antes"], lane)
        nuevos, _b = _m.cambios_entre(st.before, st.after)
        nuevos = [n for n in nuevos if os.path.basename(n) not in COMPARTIDOS_CARRIL
                  and not n.startswith(".dedalo/")]
        if nuevos and _m.commit_tarea(lane.proyecto, nuevos, "dedalo: " + tarea[:40], tarea) != 0:
            _bloquear_carril(cfg, lane, d, tarea, "el commit falló en el carril: "
                             + (_m.loop_git.ULTIMO_ERROR["git"] or "sin detalle"))
            return "bloqueada"
        d["commiteada"] = True
    mios = carriles.archivos_cambiados(lane.proyecto, rama_run)
    otros = {t: carriles.archivos_cambiados(x["copia"], rama_run)
             for t, x in estado["en_curso"].items()}
    solape = carriles.solapes(mios, otros)
    if solape:
        for otra, archivos in solape.items():
            _m.logx(cfg.log, f"SOLAPE: «{tarea}» toca archivos que está cambiando «{otra}»: "
                          f"{', '.join(archivos[:6])}; se integra cuando «{otra}» termine")
        d["espera_a"] = set(solape)
        return "esperar"
    zona = carriles.zona_de(_m._leer(cfg.plan_md), tarea)
    informe = carriles.informe(cfg.proyecto, rama_run, rama_tarea, tarea, zona)
    if _m.run_git(cfg.proyecto, "merge", "-q", "--no-ff", rama_tarea,
               "-m", f"dedalo: integrar {tarea[:60]}")[0] != 0:
        _m.run_git(cfg.proyecto, "merge", "--abort")
        veces = estado["rehechas"].get(tarea, 0) + 1
        estado["rehechas"][tarea] = veces
        if veces <= REHACER_CONFLICTO:
            estado["contexto"][tarea] = ("Tu intento anterior chocó al integrarse con el "
                                         "trabajo de otra tarea. Lo que hiciste: "
                                         + informe["explicacion"][:600] + ". Rehazlo sobre "
                                         "el código actual. ")
            _m.logx(cfg.log, f"CONFLICTO al integrar «{tarea}»: se rehace sobre la rama "
                          f"actualizada ({veces}/{REHACER_CONFLICTO})")
            return "rehacer"
        _m._marcar(cfg, "B", tarea)
        _m.logx(cfg.log, f"tarea BLOQUEADA: «{tarea}» chocó {veces} veces al integrarse")
        _m._incidencia(cfg, "conflicto", "conflicto de integración repetido", tarea=tarea,
                    iteracion=d["iteracion"], rama=rama_tarea)
        _m.registrar_leccion(cfg.lecciones, f"Conflicto repetido: {tarea}",
                          f"Chocó {veces} veces al integrarse con otras tareas.",
                          "Toca los mismos archivos que tareas que corren a la vez.",
                          "Dale una `zona:` o una dependencia con la otra tarea.")
        return "bloqueada"
    _m.logx(cfg.log, f"integrada [carril {d['slot']}] {rama_tarea} -> {rama_run}")
    if informe["fuera_de_zona"]:
        _m.logx(cfg.log, f"FUERA DE ZONA «{zona}» en «{tarea}»: "
                      + ", ".join(informe["fuera_de_zona"][:8]))
        informe["explicacion_fuera_de_zona"] = _explicar_fuera_de_zona(
            lane, tarea, zona, informe["fuera_de_zona"], d["iteracion"])
    _registrar_cambios(cfg, informe)
    try:  # incremental: only the files this task touched are read again
        _m.mapeo.actualizar(cfg.proyecto, estado["cache_mapa"],
                         [a["ruta"] for a in informe["archivos"]], cfg.mapa)
    except OSError:
        pass
    _m._marcar(cfg, "x", tarea)
    if st.fallos_gate:
        _m.registrar_leccion(cfg.lecciones, f"Corregida en reintento: {tarea}",
                          "; ".join(st.fallos_gate)[:300], "el gate falló en un intento",
                          "Correr el gate antes de terminar.")
    return "hecha"

def _bucle_paralelo(cfg, rama_run, usa_codex, dir_gate):
    """Experimental: up to cfg.max_agentes ready tasks at once, each in its
    own copy (carril) and thread; the coordinator integrates one by one.
    Returns None when done, or the exit code that stopped the run."""
    from . import carriles
    fecha_run = rama_run.split("/")[1]
    original = _m.rutas.carpeta_real(cfg.proyecto)
    base = carriles.dir_carriles(original, fecha_run)
    previo = {k: os.environ.get(k) for k in ("DEDALO_CARRILES", "DEDALO_CARPETA_USUARIO")}
    os.environ["DEDALO_CARRILES"] = os.path.dirname(base)
    os.environ["DEDALO_CARPETA_USUARIO"] = original
    try:
        return _bucle_paralelo_dentro(cfg, rama_run, usa_codex, dir_gate, base, original)
    finally:
        for clave, valor in previo.items():  # never leak into a later run
            if valor is None:
                os.environ.pop(clave, None)
            else:
                os.environ[clave] = valor

def _bucle_paralelo_dentro(cfg, rama_run, usa_codex, dir_gate, base, original):
    import copy
    import queue
    import threading

    from . import carriles
    fecha_run = rama_run.split("/")[1]
    aviso, sugeridos = carriles.aviso_memoria(cfg.max_agentes, carriles.memoria_libre_mb())
    if aviso:
        _m.logx(cfg.log, f"AVISO DE MEMORIA: {aviso} (sigue con {cfg.max_agentes})")
        _m.mensaje(cfg, f"[dedalo] ⚠ memoria: {aviso}")
    _m.logx(cfg.log, f"MODO PARALELO (experimental): hasta {cfg.max_agentes} carriles")
    rel_plan = os.path.relpath(cfg.plan_md, cfg.proyecto)
    terminadas = queue.Queue()
    estado = {"en_curso": {}, "rehechas": {}, "contexto": {}, "esperan": {}, "cache_mapa": {}}
    try:
        _m.mapeo.construir(cfg.proyecto, estado["cache_mapa"])  # warm the incremental map
    except OSError:
        pass
    libres = list(range(1, cfg.max_agentes + 1))
    iteracion, costo_total, rc_abortar = 0, "0.00", None
    while True:
        puede = (rc_abortar is None and not _m.hora_limite(cfg.hasta)
                 and not (cfg.max_costo > 0 and float(costo_total) >= cfg.max_costo))
        if puede and libres and iteracion < cfg.max_iter:
            _m.checkout(cfg.proyecto, rama_run)
            if not estado["en_curso"] and not estado["esperan"]:
                if _m._pausas_antes_de_tarea(cfg, iteracion):
                    break
            elif _m._pausa_pendiente(cfg.plan_md) is not None or _m._pausa_de_fase(
                    cfg.plan_md, cfg.pausa_por_fase and _m.rutas.es_nuevo(cfg.proyecto),
                    _m._leer(_m.rutas.estado(cfg.proyecto, _m.PAUSA_FASE)).strip()) is not None:
                puede = False  # a pause is due: let the running lanes finish first
            if puede and _m.incorporar_tareas_nuevas(cfg):
                _m._commit_memoria(cfg, "tareas añadidas", iteracion)
            ocupadas = set(estado["en_curso"]) | set(estado["esperan"])
            for tarea in (carriles.listas(_m._leer(cfg.plan_md), ocupadas, len(libres))
                          if puede else []):
                if iteracion >= cfg.max_iter:
                    break
                iteracion += 1
                slot = libres.pop(0)
                rama_tarea = f"dedalo/tareas/{fecha_run}/t{iteracion}"
                try:
                    copia = carriles.crear_copia(cfg.proyecto, base, f"t{iteracion}",
                                                 rama_tarea, rama_run)
                except OSError as e:
                    _m.logx(cfg.log, f"CARRIL: no se pudo crear la copia: {e}")
                    libres.append(slot)
                    rc_abortar = 1
                    break
                for dep in _m.DEPENDENCIAS:
                    origen, destino = os.path.join(original, dep), os.path.join(copia, dep)
                    if os.path.isdir(origen) and not os.path.lexists(destino):
                        try:
                            os.symlink(origen, destino, target_is_directory=True)
                            _m._excluir_enlace(copia, dep)
                        except OSError:
                            pass
                lane = copy.copy(cfg)
                lane.proyecto = copia
                lane.plan_md = os.path.join(copia, rel_plan)
                lane.environ = carriles.entorno_carril(cfg.environ, slot, copia,
                                                       cfg.compilacion, original)
                lane.vivo = _m.estado_loop.NULO
                lane.rama_tarea, lane.tarea_actual = rama_tarea, tarea
                lane.ultimo_motivo, lane.verificar_al_reanudar = None, False
                if hasattr(cfg, "_por_defecto"):
                    (lane.agente_tarea, lane.modelo_tarea, lane.revisor,
                     lane.modelo_revisor) = cfg._por_defecto
                _claves_en_carril(lane, tarea)
                criterio = _m.criterio_tarea(cfg.plan_md, tarea) or ""
                lane.criterio_actual = criterio
                lane.ultimo_riesgo = ""
                otros = {estado["en_curso"][t]["iteracion"]: carriles.archivos_cambiados(
                    x["copia"], rama_run) for t, x in estado["en_curso"].items()}
                ocupados = sorted({r for v in otros.values() for r in v})
                zonas = sorted({carriles.zona_de(_m._leer(cfg.plan_md), t)
                                for t in estado["en_curso"]} - {""})
                lane.contexto_carriles = (
                    "OTRAS TAREAS EN CURSO a la vez (comprueba que este diff NO toca sus "
                    "archivos ni sus zonas; si los toca, RECHAZA y pide justificarlo o "
                    "deshacerlo):\n" + "\n".join(f"- {r}" for r in ocupados[:60])
                    + (f"\nZonas ocupadas: {', '.join(zonas)}" if zonas else "") + "\n\n"
                    if ocupados or zonas else "")
                os.makedirs(os.path.join(copia, ".dedalo"), exist_ok=True)
                lane.mapa = os.path.join(copia, ".dedalo", "mapeo_carril.txt")
                with open(lane.mapa, "w", encoding="utf-8") as f:
                    f.write(carriles.mapa_en_obras(
                        _m._leer(cfg.mapa), {f"t{k}": v for k, v in otros.items() if v}))
                _m.logx(cfg.log, f"== Iteración {iteracion}: {tarea} (rama {rama_tarea}) "
                              f"[carril {slot}]" + (f" | criterio: {criterio}" if criterio else ""))
                before, after, out = cfg.tmp("before"), cfg.tmp("after"), cfg.tmp("out")
                _m.snapshot(copia, before)
                pre = estado["contexto"].pop(tarea, "")
                pista = _m.tomar_pista(cfg.proyecto, tarea)
                if pista:
                    _m.logx(cfg.log, f"PISTA del usuario para esta tarea: {pista[:200]}")
                    pre += f"PISTA DEL USUARIO (tenla en cuenta antes que nada): {pista} "
                st = _m.EstadoTarea(
                    after=after, before=before, checks_gate=[], costo_iter="0.00",
                    criterio=criterio, detalle_gate="", dir_gate=dir_gate, fallos_agente=0,
                    fallos_gate=[], gate_out=None, gate_salida="", hecho=0,
                    ignoradas_antes=_m.loop_git.ignoradas_presentes(copia), iteracion=iteracion,
                    out=out, pre=pre, rama_run=rama_run, rama_tarea=rama_tarea,
                    resultado_revision="no_ejecutado", tarea=tarea, usa_codex=usa_codex,
                    verificacion_restaurada=False)
                estado["en_curso"][tarea] = {
                    "slot": slot, "copia": copia, "lane": lane, "st": st,
                    "iteracion": iteracion, "rama_run": rama_run, "rama_tarea": rama_tarea,
                    "plan_antes": _m._leer(lane.plan_md)}
                threading.Thread(target=_correr_carril, args=(lane, st, terminadas, tarea),
                                 daemon=True).start()
            if estado["en_curso"]:
                _m.logx(cfg.log, f"CARRILES ACTIVOS: {len(estado['en_curso'])}")
        if not estado["en_curso"] and not estado["esperan"]:
            break
        if not estado["en_curso"]:
            # Only waiting ones left (their blockers finished): integrate them.
            listos = list(estado["esperan"])
        else:
            tarea, rc_lane = terminadas.get()
            d = estado["en_curso"].pop(tarea)
            libres.append(d["slot"])
            libres.sort()
            costo_total = _m.suma_coste(costo_total, d["st"].costo_iter)
            if rc_lane is not None and rc_abortar is None:
                rc_abortar = rc_lane
                _m.logx(cfg.log, f"CARRIL [{d['slot']}] paró el run (rc={rc_lane}): no se lanzan "
                              "más tareas; las que corren terminan")
            if rc_lane is not None:
                if d["st"].hecho != 1:
                    _bloquear_carril(cfg, d["lane"], d, tarea, f"el carril paró (rc={rc_lane})")
                carriles.borrar_copia(cfg.proyecto, d["copia"])
                _m.borrar_rama(cfg.proyecto, d["rama_tarea"], fuerza=True)
                _m._commit_memoria(cfg, tarea, d["iteracion"])
                continue
            estado["esperan"][tarea] = d
            listos = [t for t, x in estado["esperan"].items()
                      if not (x.get("espera_a", set()) & set(estado["en_curso"]))]
        _m.checkout(cfg.proyecto, rama_run)
        for tarea in listos:
            d = estado["esperan"].pop(tarea)
            d.pop("espera_a", None)
            resultado = _integrar_carril(cfg, d, tarea, estado)
            if resultado == "esperar":
                estado["esperan"][tarea] = d
                continue
            carriles.borrar_copia(cfg.proyecto, d["copia"])
            _m.borrar_rama(cfg.proyecto, d["rama_tarea"], fuerza=True)  # merged, redone or kept
            _m._commit_memoria(cfg, tarea, d["iteracion"])
            for f in (d["st"].before, d["st"].after, d["st"].out):
                try:
                    os.unlink(f)
                except OSError:
                    pass
        if not estado["en_curso"] and estado["esperan"] and all(
                not (x.get("espera_a", set()) & set(estado["en_curso"]))
                for x in estado["esperan"].values()):
            continue
    _m.logx(cfg.log, f"Costo estimado acumulado (carriles): {costo_total} USD")
    _m.checkout(cfg.proyecto, rama_run)
    _m._mapear(cfg)  # full map at the end of the run
    return rc_abortar
