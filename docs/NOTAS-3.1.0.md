# Dédalo 3.1.0

**English** · [Español](#español)

Every `plan.md` that works with 3.0 works with 3.1 unchanged. The new options
are off by default.

## What's new

**See and edit the plan**
- **Live task graph** (Map): tasks are nodes and `depende:` curved arrows, so
  branches that meet in one task show. The task in progress pulses and its
  arrow flows; each column says its phase or step and how many are done.
  Hover a task for its phase, state, what it needs and unlocks, its weight,
  the agent and model that will run it (and the retry model) and its
  criterion; click to highlight its chain; zoom −/+ and Fit.
- **Task editor**: double-click a node of the graph or a Plan card to change
  a task's state, weight, agent/model, reviewer, gate checks and extra
  command, dependencies (cycles are not offered), zone and criterion, with a
  button that adds «Lo no especificado NO es motivo de rechazo».
- Plan cards show the weight and the start of the criterion; empty columns
  say so.

**Runs**
- **Model escalation** (`modelo_escalado`): when a task's first attempt fails,
  its retries use a stronger model.
- **Quota wait and fallback agent in Run**: «Wait for the quota and go on
  alone» (`reanudar_tras_cuota`) and «If it runs out, go on with: [agent]»
  (`respaldo`), per project.
- `dedalo run`, `dedalo estado` and `dedalo gate`: Dédalo without a screen.
- **Hidden test scenarios** (`.dedalo/escenarios/`): the agents never see
  them; the gate only says how many failed.
- **Changes by delta** against `ESPEC.md` (Plan → «Δ Changes…», MCP
  `cambios`) for projects that already exist.

**MCP**
- New tool `editar_tarea` (38 tools): the task editor for agents; never marks
  a task done, refuses cycles and the task the loop is working on.
- `grafo` says what each task unlocks and which agent and model will run it
  (`usara`).
- `guia`: the step-by-step guide, also in the GUI.

**Interface**
- Sidebar grouped into Work, Memory, Analysis and System; every section with
  an icon. «Remove project» moved to a «⋯» menu.
- Compact launch form; Metrics with aligned numbers, «9 min 42 s» durations
  and the real cumulative cost; Incidents newest first, coloured by kind,
  with a filter, search and the full reason below; Git with one «Revert
  selected commit…» action and a right-click menu; a readable Guide that
  covers all of the above. Expert mode hides the advanced launch options.

## Fixes

- The judge no longer reads the prompt's own example verdict, echoed by
  `codex exec`, as a rejection.
- The project's virtualenv always goes first in PATH (the gate ran a system
  `pytest` without the project's dependencies).
- The cumulative cost curve no longer drops to 0 and matches the total.
- Opening a project no longer replaces its launch models with the model
  picked last in another project.
- The task graph and editor read the project's launch options.

---

# Español

Todo `plan.md` que funciona con la 3.0 funciona igual con la 3.1. Las
opciones nuevas vienen apagadas.

## Novedades

**Ver y editar el plan**
- **Grafo de tareas en vivo** (Mapa): cada tarea es un nodo y cada `depende:`
  una flecha curva, así se ven las ramas que se juntan. La tarea en curso
  late y su flecha fluye; cada columna dice su fase o paso y cuántas lleva
  hechas. Al pasar el cursor: fase, estado, qué necesita y qué desbloquea,
  peso, agente y modelo que la hará (y el de los reintentos) y criterio; un
  clic resalta su cadena; zoom −/+ y Ajustar.
- **Editor de tarea**: doble clic en un nodo del grafo o en una tarjeta del
  Plan para cambiar estado, peso, agente/modelo, revisor, checks del gate y
  comando extra, dependencias (no ofrece las que harían un ciclo), zona y
  criterio, con un botón que añade «Lo no especificado NO es motivo de
  rechazo».
- Las tarjetas del Plan muestran el peso y el principio del criterio; las
  columnas vacías lo dicen.

**Ejecución**
- **Escalado de modelo** (`modelo_escalado`): si el primer intento de una
  tarea falla, sus reintentos usan un modelo más fuerte.
- **Espera de cuota y agente de respaldo en Ejecutar**: «Esperar la cuota y
  seguir solo» (`reanudar_tras_cuota`) y «Si se acaba, seguir con: [agente]»
  (`respaldo`), por proyecto.
- `dedalo run`, `dedalo estado` y `dedalo gate`: Dédalo sin pantalla.
- **Escenarios ocultos** (`.dedalo/escenarios/`): los agentes nunca los ven;
  el gate solo dice cuántos fallaron.
- **Cambios por delta** contra `ESPEC.md` (Plan → «Δ Cambios…», MCP
  `cambios`) para proyectos que ya existen.

**MCP**
- Herramienta nueva `editar_tarea` (38 herramientas): el editor de tareas
  para agentes; nunca marca una tarea como hecha, rechaza ciclos y la tarea
  que el loop está haciendo.
- `grafo` dice qué desbloquea cada tarea y qué agente y modelo la hará
  (`usara`).
- `guia`: la guía paso a paso, también en la GUI.

**Interfaz**
- Barra lateral agrupada en Trabajo, Memoria, Análisis y Sistema, con icono
  en cada sección. «Quitar proyecto» pasa a un menú «⋯».
- Formulario de lanzamiento compacto; Métricas con números alineados,
  duraciones «9 min 42 s» y el coste acumulado real; Incidencias con lo más
  nuevo arriba, color por tipo, filtro, buscador y el motivo completo debajo;
  Git con una sola acción «Revertir el commit seleccionado…» y menú de clic
  derecho; una Guía legible que explica todo lo anterior. El modo experto
  oculta las opciones avanzadas de lanzamiento.

## Arreglos

- El juez ya no toma como rechazo el ejemplo de veredicto del propio prompt
  que repite `codex exec`.
- El entorno virtual del proyecto va siempre primero en el PATH (el gate
  usaba un `pytest` del sistema sin las dependencias del proyecto).
- La curva de coste acumulado ya no cae a 0 y cuadra con el total.
- Abrir un proyecto ya no cambia sus modelos de lanzamiento por el último
  elegido en otro proyecto.
- El grafo y el editor de tareas leen la configuración del proyecto.
