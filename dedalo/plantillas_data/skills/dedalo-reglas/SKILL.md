---
name: dedalo-reglas
description: Decide where a project rule belongs in Dédalo. Use when adding conventions, constraints or checks to a Dédalo project.
---

# Where rules go in Dédalo

- Anything a program can check goes into a gate check (`gate_checks/NN_x.py`):
  formatting, tests, translations, forbidden imports. Agents and judges then
  see it fail with a clear line.
- `CONTEXTO.md` is short: what the project is, its stack and the few rules
  no check can verify. Every agent reads it on every task, so long texts cost
  tokens on every iteration.
- `lecciones.md` is written by the loop; prune it, do not grow it by hand.
- A rule for one task belongs in that task's `criterio:`.
