---
name: dedalo-plan
description: Write or extend a Dédalo plan.md. Use when creating tasks, criteria, dependencies or weights for a Dédalo project.
---

# Writing a Dédalo plan

- One task = one change a reviewer can judge in one diff (hours, not days).
- `criterio:` says what must be true when it is done, checkable from the repo
  or the gate. End it with «Lo no especificado NO es motivo de rechazo».
- Name tests in the criterion («tests de X con Y simulado»).
- `depende: id` only when a task really needs another; otherwise file order.
- `peso: ligero|normal|pesado` instead of a model; `agente:`/`modelo:` only if
  that task needs a specific one.
- `gate: <checks>` for a slow project when a task only touches one area.
- A phase header `| pausa` stops for manual testing; list what to test under
  `### Verificación manual`.
- Validate with `validar_plan` before launching.
