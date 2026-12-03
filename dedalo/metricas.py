"""Metrics: parsing of progreso.log + metrics.jsonl → time series for charts.

Extracts from each iteration: task, state, duration, cost, gate, reviewer.
Adds real metrics (tokens, latency, real cost) from metrics.jsonl.
"""

import json
import os
import re
from datetime import datetime
from typing import Any

from . import rutas

# Timestamp format in log: [YYYY-MM-DD HH:MM:SS]
TIMESTAMP_RE = r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]"

# Real script format: [TS] == Iteración N: TAREA (rama dedalo/.../tN) ==
# The branch may be dedalo/FECHA/tN (legacy) or dedalo/tareas/FECHA/tN.
# And the script appends " | criterio: <texto>" when the plan.md task brings it
# (required by the template). That suffix is optional here: without it, the
# regex required ") ==" right after the branch, did NOT match any normal
# iteration and the panel lost the total, the done count and the cost.
# The run's base branch includes the start time:
# dedalo/2026-10-20_00-57-47/t1 (Python engine) or dedalo/tareas/<date>/tN
# (bash engine); the date-only form is tolerated too.
_FECHA_RAMA = r"\d{4}-\d{2}-\d{2}(?:_\d{2}-\d{2}-\d{2})?"
LINEA_ITER_NUEVO = re.compile(
    TIMESTAMP_RE
    + r" == Iteración (\d+): (.+?) \(rama dedalo/(?:tareas/)?"
    + _FECHA_RAMA + r"/t(\d+)\)"
    + r"(?: \| criterio:.*?)? =="
)
# Tolerated alternative format: [TS] [N/MAX] TAREA -> dedalo/.../tN
LINEA_ITER_LEGACY = re.compile(
    TIMESTAMP_RE + r" \[(\d+)/(\d+)\] (.+?) -> dedalo/(?:tareas/)?"
    + _FECHA_RAMA + r"/t(\d+)"
)
# Iteration closing lines after the timestamp (commit / completada / BLOQUEADA)
LINEA_ESTADO = re.compile(TIMESTAMP_RE + r"\s*(?:✔|✗)?\s*(.+)")
LINEA_COSTE = re.compile(
    TIMESTAMP_RE + r" (?:Costo estimado acumulado:|💰 Costo estimado acumulado:)\s*([\d.,]+)\s*USD"
)
# Exact cost per iteration (log identical to the script's COSTO_ITER_ACTUAL variable)
LINEA_COSTE_ITER = re.compile(
    TIMESTAMP_RE + r" Costo iteración (\d+):\s*([\d.,]+)\s*USD"
)
LINEA_FIN = re.compile(
    TIMESTAMP_RE + r" == DEDALO FINALIZADO"
)


def _diff_seg(fecha_ini: str, fecha_fin: str) -> int:
    """Seconds between two timestamps `YYYY-MM-DD HH:MM:SS` (0 if they do not parse)."""
    try:
        fmt = "%Y-%m-%d %H:%M:%S"
        a = datetime.strptime(fecha_ini, fmt)
        b = datetime.strptime(fecha_fin, fmt)
        return max(0, int((b - a).total_seconds()))
    except (ValueError, TypeError):
        return 0


def _inicio_iteracion(linea: str):
    """Returns (date, number, task) if the line opens an iteration, else None."""
    m = LINEA_ITER_NUEVO.search(linea)
    if m:
        return m.group(1), int(m.group(2)), m.group(3).strip()
    m = LINEA_ITER_LEGACY.search(linea)
    if m:
        return m.group(1), int(m.group(5)), m.group(4).strip()
    return None


# Parse cache by (size, mtime_ns): the panel refreshes every 5 s and used to
# reparse the whole log on every tick (linear cost with log size).
# The cached dict is shared: callers must treat it as read-only.
_CACHE_LOG: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}


def invalidar_cache_metricas(ruta_log: str | None = None) -> None:
    """Invalidates the parse cache (everything, or only `ruta_log`)."""
    if ruta_log is None:
        _CACHE_LOG.clear()
    else:
        _CACHE_LOG.pop(ruta_log, None)


def parsear_log(ruta_log: str) -> dict[str, Any]:
    """Parses progreso.log and returns time series and table.

    Result cached by (size, mtime): if the file has not changed since the
    last call, returns the already-parsed dict without re-reading it. The returned
    dict is shared with the cache: treat it as read-only.
    """
    try:
        st = os.stat(ruta_log)
        clave = (st.st_size, st.st_mtime_ns)
    except OSError:
        return _vacío()
    guardado = _CACHE_LOG.get(ruta_log)
    if guardado is not None and guardado[0] == clave:
        return guardado[1]
    datos = _parsear_log(ruta_log)
    _CACHE_LOG[ruta_log] = (clave, datos)
    return datos


def _parsear_log(ruta_log: str) -> dict[str, Any]:
    """Parses progreso.log from scratch (no cache). See `parsear_log`.

    Returns:
        {
            "iteraciones": [...],           # list of dicts per iteration
            "series": {
                "tareas_hora": [(timestamp, accumulated)],
                "coste_acum": [(timestamp, cost)],
                "gate": [(timestamp, ok, fail)],
                "revisor": [(timestamp, pass_, fail)],
            },
            "resumen": {
                "total": int,
                "hechas": int,
                "bloqueadas": int,
                "pendientes": int,
                "coste_total": float,
                "duracion_min": float,
            }
        }
    """
    if not os.path.isfile(ruta_log):
        return _vacío()

    with open(ruta_log, encoding="utf-8", errors="replace") as f:
        lineas = f.readlines()

    iteraciones = []
    iter_actual = None
    ultima_completada = None  # To assign cost after completing
    coste_acum = 0.0
    coste_por_iter: dict[int, float] = {}  # Exact cost per iteration (new format)
    gate_ok = gate_fail = 0
    rev_pass = rev_fail = 0
    inicio_ts = ""
    fin_ts = ""
    # Whether the run had any reviewer (dual or manual). None = unknown: older
    # logs do not say, and for them a commit keeps implying "pass".
    hay_revisor = None

    for linea in lineas:
        linea = linea.rstrip("\n")

        if "DEDALO INICIADO" in linea:
            dual = re.search(r"\bdual=(\d)", linea)
            manual = re.search(r"\bmanual=(\d)", linea)
            if dual or manual:
                hay_revisor = (dual and dual.group(1) == "1") or bool(
                    manual and manual.group(1) == "1")

        m = LINEA_FIN.search(linea)
        if m:
            fin_ts = m.group(1)
            continue

        # Start of iteration
        m = _inicio_iteracion(linea)
        if m:
            if not inicio_ts:
                inicio_ts = m[0]
            if iter_actual:
                iteraciones.append(iter_actual)
            fecha, num, tarea = m
            iter_actual = {
                "timestamp": fecha,
                "iter": num,
                "tarea": tarea,
                "estado": "en_progreso",
                "duracion_s": 0,
                "coste_usd": 0.0,
                "gate": "pendiente",
                "revisor": "pendiente",
            }
            continue

        # Final task state (commit or blocked)
        m = LINEA_ESTADO.search(linea)
        if m and iter_actual:
            fecha, resto = m.groups()
            bajo = resto.lower()
            es_cierre = ("commit" in bajo or "completada" in bajo
                         or "bloqueada" in bajo)
            if es_cierre:
                if "commit" in bajo or "completada" in bajo:
                    iter_actual["estado"] = "hecha"
                    iter_actual["gate"] = "ok"
                    if iter_actual["revisor"] == "pendiente":
                        # No verdict seen: only a run with a reviewer implies one.
                        iter_actual["revisor"] = ("n/a" if hay_revisor is False
                                                  else "pass")
                elif "bloqueada" in bajo:
                    iter_actual["estado"] = "bloqueada"
                iter_actual["duracion_s"] = _diff_seg(iter_actual["timestamp"], fecha)
                iteraciones.append(iter_actual)
                ultima_completada = iter_actual  # Save to assign cost later
                iter_actual = None
                continue

        # Exact cost per iteration (assign to its open iteration)
        m = LINEA_COSTE_ITER.search(linea)
        if m:
            num = int(m.group(2))
            costo = float(m.group(3).replace(",", "."))
            coste_por_iter[num] = costo
            if iter_actual and iter_actual["iter"] == num:
                iter_actual["coste_usd"] = costo
                # Kept on the iteration itself: every run restarts at iter 1,
                # so a dict keyed by number mixes the costs of different runs.
                iter_actual["coste_iter"] = costo
            elif ultima_completada and ultima_completada["iter"] == num:
                # The cost line comes after the commit closed the iteration.
                ultima_completada["coste_usd"] = costo
                ultima_completada["coste_iter"] = costo
            continue

        # Accumulated cost - assign to the last completed one (legacy format only,
        # when there is no exact per-iteration cost to override it)
        m = LINEA_COSTE.search(linea)
        if m:
            coste_acum = float(m.group(2).replace(",", "."))
            if not coste_por_iter:
                if ultima_completada:
                    ultima_completada["coste_usd"] = coste_acum
                elif iter_actual:
                    iter_actual["coste_usd"] = coste_acum
            continue

        mayus = linea.upper()
        # Gate
        if "GATE OK" in mayus or "✅" in linea:
            gate_ok += 1
            if iter_actual:
                iter_actual["gate"] = "ok"
        elif "GATE" in mayus and ("FAIL" in mayus or "FALL" in mayus):
            gate_fail += 1
            if iter_actual:
                iter_actual["gate"] = "fail"

        # Revisor
        if ("VERDICT: PASS" in linea or "REVISOR PASS" in linea
                or "REVISIÓN MANUAL: APROBADO" in linea):
            rev_pass += 1
            if iter_actual:
                iter_actual["revisor"] = "pass"
        elif "VERDICT: FAIL" in linea or "REVISOR FAIL" in linea:
            rev_fail += 1
            if iter_actual:
                iter_actual["revisor"] = "fail"

    # Last iteration if it was left open
    if iter_actual:
        iteraciones.append(iter_actual)

    hechas = sum(1 for it in iteraciones if it["estado"] == "hecha")
    bloqueadas = sum(1 for it in iteraciones if it["estado"] == "bloqueada")
    total = len(iteraciones)

    # Enrich with real metrics (tokens, latency, real cost, model) from metrics.jsonl
    iteraciones = _enriquecer_con_metricas_reales(iteraciones, os.path.dirname(ruta_log))

    # Time series. The cost curve uses the same basis as the total: the real
    # cost of each iteration when metrics.jsonl has it, else its logged cost;
    # an iteration without any cost (aborted) keeps the running total instead
    # of dropping the curve to 0.
    tareas_hora, coste_series, gate_series, rev_series = [], [], [], []
    hechas_acum = 0
    coste_acumulado = 0.0
    hay_real = any(it.get("costo_real_usd", 0.0) > 0 for it in iteraciones)
    for it in iteraciones:
        ts = it["timestamp"]
        if it["estado"] == "hecha":
            hechas_acum += 1
        tareas_hora.append((ts, hechas_acum))
        if hay_real:
            coste_acumulado += it.get("costo_real_usd", 0.0)
        elif coste_por_iter:
            coste_acumulado += it.get("coste_iter", 0.0)
        else:  # legacy log: the value logged is already accumulated
            coste_acumulado = max(coste_acumulado, it.get("coste_usd", 0.0))
        coste_series.append((ts, round(coste_acumulado, 2)))
        gate_val = 1 if it.get("gate") == "ok" else (0 if it.get("gate") == "fail" else None)
        rev_val = 1 if it.get("revisor") == "pass" else (0 if it.get("revisor") == "fail" else None)
        gate_series.append((ts, gate_val))
        rev_series.append((ts, rev_val))

    coste_total = round(coste_acumulado, 2) if iteraciones else (coste_acum or 0.0)

    return {
        "iteraciones": iteraciones,
        "series": {
            "tareas_hora": tareas_hora,
            "coste_acum": coste_series,
            "gate": gate_series,
            "revisor": rev_series,
        },
        "resumen": {
            "total": total,
            "hechas": hechas,
            "bloqueadas": bloqueadas,
            "pendientes": max(0, total - hechas - bloqueadas),
            "coste_total": coste_total,
            "duracion_min": (round(_diff_seg(inicio_ts, fin_ts) / 60.0, 1)
                             if inicio_ts and fin_ts else 0.0),
        },
    }


def _leer_metrics_jsonl(ruta_proyecto: str, tipo: str = "") -> list[dict]:
    """Reads metrics.jsonl: agent calls by default, or the lines of `tipo`
    (e.g. "revision") when given."""
    ruta = rutas.metrics(ruta_proyecto)
    if not os.path.isfile(ruta):
        return []
    out = []
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            for linea in f:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    dato = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if isinstance(dato, dict) and dato.get("tipo", "") == tipo:
                    out.append(dato)
    except (OSError, json.JSONDecodeError):
        pass
    return out


def _enriquecer_con_metricas_reales(iteraciones: list[dict], ruta_proyecto: str) -> list[dict]:
    """Adds tokens, latency, real cost and model to each iteration from metrics.jsonl."""
    metricas = _leer_metrics_jsonl(ruta_proyecto)
    if not metricas:
        return iteraciones
    # Group metrics by iteration
    by_iter: dict[int, list[dict]] = {}
    for m in metricas:
        it = m.get("iter")
        if isinstance(it, int):
            by_iter.setdefault(it, []).append(m)
    for it in iteraciones:
        num = it.get("iter")
        if not isinstance(num, int):
            continue
        metricas_it = by_iter.get(num, [])
        if not metricas_it:
            continue
        # Sum tokens and real cost of all the calls in that iteration
        tokens_in = sum(m.get("tokens_in", 0) for m in metricas_it)
        tokens_out = sum(m.get("tokens_out", 0) for m in metricas_it)
        costo_real = sum(m.get("costo_usd", 0.0) for m in metricas_it)
        dur_ms = sum(m.get("dur_ms", 0) for m in metricas_it)
        modelos = sorted({m.get("modelo", "") for m in metricas_it if m.get("modelo")})
        agentes = sorted({m.get("agente", "") for m in metricas_it if m.get("agente")})
        it["tokens_in"] = tokens_in
        it["tokens_out"] = tokens_out
        it["tokens_total"] = tokens_in + tokens_out
        it["costo_real_usd"] = round(costo_real, 6)
        it["duracion_ms"] = dur_ms
        it["duracion_s"] = round(dur_ms / 1000, 1)
        it["modelos"] = ", ".join(modelos) if modelos else ""
        it["agentes"] = ", ".join(agentes) if agentes else ""
        # Prefer real cost if it exists
        if costo_real > 0:
            it["costo_usd_real"] = round(costo_real, 4)
    return iteraciones


def _vacío() -> dict[str, Any]:
    return {
        "iteraciones": [],
        "series": {
            "tareas_hora": [],
            "coste_acum": [],
            "gate": [],
            "revisor": [],
        },
        "resumen": {
            "total": 0,
            "hechas": 0,
            "bloqueadas": 0,
            "pendientes": 0,
            "coste_total": 0.0,
            "duracion_min": 0.0,
        },
    }


def coste_acumulado(ruta_proyecto: str, plan_md: str = "", ruta_log: str = "") -> dict[str, Any]:
    """Cost and tokens of ALL runs of a project, total and per plan phase.

    metrics.jsonl keeps one line per agent call across runs; the run summary
    only knew the current run. With subscription CLIs (no token counts) the
    cost is «no disponible» instead of a made-up number. The last quota wait
    of progreso.log gives the reset time when the CLI reported one.
    """
    lineas = _leer_metrics_jsonl(ruta_proyecto)
    fase_de = {}
    if plan_md and os.path.isfile(plan_md):
        fase = ""
        with open(plan_md, encoding="utf-8", errors="replace") as f:
            for linea in f:
                if linea.startswith("## "):
                    fase = linea[3:].split("|")[0].strip()
                m = re.match(r"- \[[ xXB]\] (.+)", linea)
                if m:
                    fase_de[m.group(1).strip()] = fase
    total = {"costo_usd": 0.0, "tokens_in": 0, "tokens_out": 0, "llamadas": 0}
    por_fase: dict[str, dict[str, Any]] = {}
    for it in lineas:
        tarea = str(it.get("tarea") or "")
        fase = fase_de.get(tarea) or next(
            (f for t, f in fase_de.items() if tarea and t.startswith(tarea[:40])), "") or "(sin fase)"
        for dest in (total, por_fase.setdefault(fase, {"costo_usd": 0.0, "tokens_in": 0,
                                                       "tokens_out": 0, "llamadas": 0})):
            dest["costo_usd"] += float(it.get("costo_usd") or 0)
            dest["tokens_in"] += int(it.get("tokens_in") or 0)
            dest["tokens_out"] += int(it.get("tokens_out") or 0)
            dest["llamadas"] += 1
    def _forma(d):
        con_tokens = d["tokens_in"] or d["tokens_out"]
        return {**d, "costo_usd": round(d["costo_usd"], 4) if con_tokens else "no disponible",
                "estimado": not con_tokens}
    reseteo = ""
    if ruta_log and os.path.isfile(ruta_log):
        with open(ruta_log, encoding="utf-8", errors="replace") as f:
            for m in re.finditer(r"ESPERANDO CUOTA: se reanuda a las (\d{1,2}:\d{2})", f.read()):
                reseteo = m.group(1)
    return {"total": _forma(total), "por_fase": {k: _forma(v) for k, v in por_fase.items()},
            "reseteo_cuota": reseteo}


def resumen_revisor(ruta_proyecto: str) -> dict[str, Any]:
    """How often the reviewer found something, from the «revision» lines."""
    revs = _leer_metrics_jsonl(ruta_proyecto, "revision")
    n = len(revs)
    fallos = sum(1 for r in revs if r.get("revisor") == "fail")
    notas = sum(1 for r in revs if r.get("notas"))
    juez_no = sum(1 for r in revs if r.get("juez") == "no_cumple")
    return {"revisiones": n, "rechazos": fallos, "con_notas": notas,
            "juez_rechazos": juez_no,
            "tasa_hallazgos": round((fallos + notas) / n, 3) if n else None}


def checks_lentos(ruta_proyecto: str, top: int = 5) -> list[dict[str, Any]]:
    """Slowest gate checks on average, from the «tipo: gate» lines."""
    suma: dict[str, list[float]] = {}
    for m in _leer_metrics_jsonl(ruta_proyecto, "gate"):
        for nombre, seg in (m.get("checks") or {}).items():
            suma.setdefault(nombre, []).append(float(seg))
    medias = sorted(((sum(v) / len(v), k, len(v)) for k, v in suma.items()), reverse=True)
    return [{"check": k, "media_s": round(med, 1), "veces": n} for med, k, n in medias[:top]]


def tamano_prompts(ruta_proyecto: str) -> dict[str, Any]:
    """Average approximate tokens of the task prompts and their biggest parts."""
    ps = _leer_metrics_jsonl(ruta_proyecto, "prompt")
    if not ps:
        return {}
    med = lambda k: round(sum(p.get(k, 0) for p in ps) / len(ps))  # noqa: E731
    return {"iteraciones": len(ps), "tokens_medios": med("tokens_aprox"),
            "lecciones_medios": med("lecciones"), "contexto_medios": med("contexto")}

