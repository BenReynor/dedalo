# Dédalo 3.0.0

**English** · [Español](#español)

## Compatibility promise

Every `plan.md` that works with 2.x works with 3.0 unchanged: tasks without
the new keys run in file order, exactly as before. Projects with the old root
layout are still migrated to `.dedalo/` on load. New behaviour that changes
how a run works is opt-in, except where noted.

## What's new

**Plans**
- Plan as a graph: `id:` and `depende:` (tasks and whole phases), run by
  levels; `python -m dedalo.plan check`, MCP `validar_plan`, `ensayo` (dry run
  with cost estimate) and the **Task tree** view.
- Per-task `agente:`, `modelo:`, `peso:`, `revisor:`, `modelo_revisor:`,
  `gate:` and `gate+:`; phase headers with `| depende:`, `| pausa`, `| gate:`.
- Phase pauses with a manual checklist, and `continuar_fase` to go on.

**Agents and runs**
- Fallback chain when an agent runs out of quota, and growing quota waits.
- Cross review: the reviewer comes from another company than the agent.
- Proportional reviewer and judge, with an optional strict reviewer; review
  screenshots for UI tasks.
- **The loop works in its own copy** (on for new projects): your folder
  stays free while it runs.
- **Isolated mode** (opt-in): agents and gate in bubblewrap or Podman/Docker,
  only the repo copy mounted, network closed except the model provider and
  an allow-list.
- Agents never see secrets from the environment; protected paths
  (`.github/workflows/`, Dédalo's scripts, your list) are restored; hidden
  instructions in the repo raise the review risk and stop for your approval.
- Tasks proposed by agents can wait for your approval (`tareas_propuestas`).
- Human hints for the next attempt (`pista_tarea`) and undoing a run.

**Interface**
- Settings section; four **game themes** with their own fonts, shapes and
  icons; optional **game mode** (game words, achievements, an Adventure home).
- Task list with agent and weight per task; Task tree; per-iteration detail;
  F1 opens the new user manual (English and Spanish).
- Remote control from Telegram (off by default, closed list of orders).

**MCP** (34 tools)
- `resumen_proyecto`, `grafo`, `ensayo`, `validar_plan`, `tareas_en_curso`,
  `continuar_fase`, `tareas_propuestas`, `pista_tarea`, `agregar_tareas`,
  `configurar_lanzamiento`, `esperar_evento`, `integrar_run`, `deshacer_run`,
  `limpiar`, `instalar_skills`; `estado_loop` reports baseline, quota wait,
  phase pause and isolation. Short answers by default. Options that lower
  safety are GUI-only.
- `añadir_tareas` is now published as `agregar_tareas` (MCP names must be ASCII).

## Removed

The thermal shutdown, voice alerts, the context navigator, task cards
(«fichas») and the `dedalo.sh` bash engine. The Python engine does all of it.

## Not in 3.0

Parallel agents (several tasks at once, `zona:`) and group work on GitHub come
after 3.0. Windows is still experimental until it is tested on a real PC.

---

## Español

## Garantía de compatibilidad

Todo `plan.md` que funciona con 2.x funciona con 3.0 sin cambios: las tareas
sin las claves nuevas corren en el orden del archivo, igual que antes. Los
proyectos con la estructura antigua en la raíz se siguen migrando a `.dedalo/`
al cargarlos. Lo nuevo que cambia cómo corre un run es opcional, salvo donde
se indica.

## Novedades

**Planes**
- El plan como grafo: `id:` y `depende:` (tareas y fases enteras), por pisos;
  `python -m dedalo.plan check`, MCP `validar_plan`, `ensayo` (ensayo con coste
  estimado) y la vista **Árbol de tareas**.
- Por tarea: `agente:`, `modelo:`, `peso:`, `revisor:`, `modelo_revisor:`,
  `gate:` y `gate+:`; cabeceras de fase con `| depende:`, `| pausa`, `| gate:`.
- Pausas de fase con lista de verificación manual, y `continuar_fase` para seguir.

**Agentes y runs**
- Cadena de respaldo cuando un agente se queda sin cuota, y esperas de cuota crecientes.
- Revisión cruzada: el revisor es de otra empresa que el agente.
- Revisor y juez proporcionados, con revisor estricto opcional; capturas para
  revisar tareas de interfaz.
- **El loop trabaja en su propia copia** (activado en proyectos nuevos): tu
  carpeta queda libre mientras corre.
- **Modo aislado** (opcional): agentes y gate en bubblewrap o Podman/Docker,
  solo con la copia del repo, y la red cerrada salvo el proveedor del modelo y
  una lista permitida.
- Los agentes nunca ven secretos del entorno; las rutas protegidas
  (`.github/workflows/`, los scripts de Dédalo, tu lista) se restauran; las
  instrucciones escondidas en el repo suben el riesgo de la revisión y paran
  hasta que apruebes.
- Las tareas que proponen los agentes pueden esperar tu aprobación (`tareas_propuestas`).
- Pistas para el siguiente intento (`pista_tarea`) y deshacer un run.

**Interfaz**
- Sección Ajustes; cuatro **temas de videojuego** con sus fuentes, formas e
  iconos; **modo juego** opcional (palabras de juego, logros, pantalla Aventura).
- Lista de tareas con agente y peso por tarea; Árbol de tareas; detalle por
  iteración; F1 abre el manual nuevo (inglés y español).
- Control remoto desde Telegram (apagado por defecto, lista cerrada de órdenes).

**MCP** (34 herramientas)
- `resumen_proyecto`, `grafo`, `ensayo`, `validar_plan`, `tareas_en_curso`,
  `continuar_fase`, `tareas_propuestas`, `pista_tarea`, `agregar_tareas`,
  `configurar_lanzamiento`, `esperar_evento`, `integrar_run`, `deshacer_run`,
  `limpiar`, `instalar_skills`; `estado_loop` informa del baseline, la espera de
  cuota, la pausa de fase y el aislamiento. Respuestas cortas por defecto. Las
  opciones que bajan la seguridad quedan solo en la GUI.
- `añadir_tareas` se publica ahora como `agregar_tareas` (los nombres MCP deben ser ASCII).

## Retirado

El apagado térmico, los avisos por voz, el navegador de contexto, las fichas
de tarea y el motor bash `dedalo.sh`. El motor en Python lo hace todo.

## Fuera de la 3.0

Los agentes en paralelo (varias tareas a la vez, `zona:`) y el trabajo en grupo
sobre GitHub llegan después de la 3.0. Windows sigue siendo experimental hasta
probarlo en un PC real.
