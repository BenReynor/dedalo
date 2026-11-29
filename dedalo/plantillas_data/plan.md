# PLAN

Reglas:
- Cada tarea = 1 línea de QUÉ + 1 línea de CRITERIO (archivos + tests). Nada subjetivo.
- DONE = commit en la rama de la tarea + gate verde (gate.sh) + el test falla sin el cambio.
- El loop procesa las tareas en orden de dependencia.
- Esto es la PLANTILLA: reemplaza la tarea de ejemplo por tus tareas reales conservando el formato.
- Opcional (plan avanzado), sangrado bajo cada tarea como `criterio:`: `id:`, `depende: id1, id2`,
  `agente: claude|codex|opencode`, `modelo:`, `peso: ligero|normal|pesado`, `revisor:`,
  `modelo_revisor:`, `gate: python, i18n` (solo esos checks) y `gate+: comando` (uno extra).
- En la cabecera de una fase: `## FASE 2 — Nombre | depende: FASE 1 | pausa`.
- Comprueba el plan con `python -m dedalo.plan check plan.md` (ids, dependencias, ciclos).

## Tareas (en orden de dependencia)

- [ ] #1 REEMPLÁZAME: en una frase, qué construirá o arreglará el agente.
      criterio: test en tests/test_x.py → test_nombre en verde y falla sin el cambio; gate.sh OK.