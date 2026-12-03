---
name: dedalo-piloto
description: Pilot a running Dédalo loop spending few tokens. Use when you launch, watch or resume a Dédalo loop through its MCP tools.
---

# Piloting a Dédalo loop with few tokens

- Start with `resumen_proyecto` (a few lines), not with the log.
- Launch with `iniciar_loop`; it already returns the baseline result.
- Wait with `esperar_evento` (one call, long timeout) instead of polling
  `estado_loop` or reading `cola_log` in a loop.
- Read `cola_log` only after an event, with few lines (20–40).
- On `bloqueo`: `leer_incidencias` for that task; fix or leave a `pista_tarea`.
- On `cuota`: with `reanudar_tras_cuota` it waits and resumes alone, with
  `respaldo` the next agent goes on; with neither the loop stops (relaunch, or
  set them with `configurar_lanzamiento`).
- To change one task (weight, model, gate, dependencies, criterion) use
  `editar_tarea`; `grafo` tells which agent/model will run each task.
- To add work while it runs use `agregar_tareas`, never edit plan.md by hand.
- Tell the user only what needs a decision.
