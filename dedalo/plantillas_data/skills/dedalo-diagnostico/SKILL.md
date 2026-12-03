---
name: dedalo-diagnostico
description: Diagnose a failed or stopped Dédalo loop. Use when a loop aborted, a task was blocked or the baseline failed.
---

# Diagnosing Dédalo, in this order

1. `resumen_proyecto`: is it stopped, waiting for quota, paused?
2. Baseline failed: `estado_loop` → `baseline.checks` and `baseline.salida`.
   Run one check with `correr_gate` or `.dedalo/estado/gate --solo <n>`.
3. Task blocked: `leer_incidencias` (last 5): gate_fail, revisor_fail,
   sin_red, gate_residuo_ignorado. The full agent text is in
   `.dedalo/estado/iter_<run>_<n>.md`.
4. Reviewer rejected an edge case the criterion never asked for: tighten the
   criterion or leave a `pista_tarea`, then turn `[B]` back into `[ ]`.
5. A hard task keeps failing with the normal model: `editar_tarea` with
   `peso: pesado` or a stronger `modelo`, or `modelo_escalado` in
   `configurar_lanzamiento`.
6. Stopped on quota without waiting: `reanudar_tras_cuota` or `respaldo` were
   off; relaunch, or turn them on with `configurar_lanzamiento`.
7. Killed (no end line): out of memory or a closed session; relaunch, work is
   kept in a stash or `dedalo/bloqueadas/*`.
8. Work done but not in the main branch: `estado_proyecto.run_sin_integrar` →
   `integrar_run`.
