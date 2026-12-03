"""Lightweight UI internationalization (English source + Spanish catalog).

The GUI strings are written in English. `t()` returns the active language's
version of a string: in English mode it returns the source unchanged, in
Spanish mode it looks the string up in the `_ES` catalog and falls back to
the English source when there is no entry. This keeps the code readable and
avoids any build step or external tooling.

Only the GUI is translated. Engine/CLI/MCP output is intentionally left in
Spanish: it is asserted by the test suite and is not shown to end users.

The active language is module state. `main()` sets it at startup from
`DEDALO_IDIOMA` (useful for tests) or the persisted setting, and the GUI
selector updates it at runtime.
"""

IDIOMA_BASE = "en"
IDIOMAS = ("en", "es")
NOMBRES_IDIOMA = {"en": "English", "es": "Español"}

_idioma = IDIOMA_BASE


def idioma() -> str:
    """Returns the active language code ("en" or "es")."""
    return _idioma


def set_idioma(codigo: str) -> str:
    """Sets the active language; invalid codes fall back to the base language."""
    global _idioma
    _idioma = codigo if codigo in IDIOMAS else IDIOMA_BASE
    return _idioma


def t(texto: str, **kwargs) -> str:
    """Translates `texto` (English source) to the active language.

    Extra keyword arguments are applied with `str.format` so callers can use
    placeholders: `t("Saved {ruta}", ruta=ruta)`. If formatting fails, the
    untranslated template is returned.
    """
    salida = _ES.get(texto, texto) if _idioma == "es" else texto
    if kwargs:
        try:
            return salida.format(**kwargs)
        except (KeyError, IndexError):
            return salida
    return salida


# Spanish catalog: English source -> Spanish translation.
_ES: dict[str, str] = {
    "\n## {fecha} — Brief lesson title\n- Symptom: what failed.\n- Cause: why it failed.\n- Prevention: what to do to avoid repeating it.\n":
        "\n## {fecha} — Título breve de la lección\n- Síntoma: qué falló.\n- Causa: por qué falló.\n- Prevención: qué hacer para no repetirlo.\n",
    "\n[GUI] ⏸ Manual review required for: {tarea}":
        "\n[GUI] ⏸ Revisión manual requerida para: {tarea}",
    "  (none)": "  (ninguno)",
    " · phase: {fase}": " · fase: {fase}",
    "# Lessons learned — project memory\n\n": "# Lecciones aprendidas — memoria del proyecto\n\n",
    "[auto] New project(s) detected: {lista}":
        "[auto] Proyecto(s) nuevo(s) detectado(s): {lista}",
    "[mcp] A loop started by an external agent is running (pid {pid}); following it.":
        "[mcp] Un bucle lanzado por un agente externo está en marcha "
        "(pid {pid}); siguiéndolo.",
    "A loop is already running for this project (started by {origen}). "
    "Stop it before launching another.":
        "Ya hay un bucle corriendo para este proyecto (lanzado por {origen}). "
        "Deténlo antes de lanzar otro.",
    "stopping the external loop (pid {pid})…":
        "deteniendo el bucle externo (pid {pid})…",
    "# PLAN\n\n- [ ] your first task — criterion: ...\n":
        "# PLAN\n\n- [ ] tu primera tarea — criterio: ...\n",
    "(could not read the diff)": "(no se pudo leer el diff)",
    "(mapeo.txt does not exist — press Regenerate)":
        "(mapeo.txt no existe — pulsa Regenerar)",
    "--push at the end": "--push al final",
    "> loop (python engine)  (no usable agents: install or log into opencode, codex or claude)":
        "> loop (motor python)  (sin agentes usables: instala o inicia sesión en opencode, codex o claude)",
    "API URL (e.g. https://graph.facebook.com/v18.0/123456789)":
        "API URL (ej. https://graph.facebook.com/v18.0/123456789)",
    "API URL:": "API URL:",
    "Access Token (permissions: whatsapp_business_messaging)":
        "Access Token (permisos: whatsapp_business_messaging)",
    "Access Token:": "Access Token:",
    "Accumulated cost (USD)": "Coste acumulado (USD)",
    "Action": "Acción",
    "Adds Dédalo's block to the project's .gitignore and stops tracking the framework files (they stay on disk)":
        "Añade el bloque de Dédalo al .gitignore del proyecto y deja de rastrear los ficheros del framework (siguen en disco)",
    "Add…": "Añadir…",
    "No pending tasks": "No hay tareas pendientes",
    "Nothing done yet": "Aún no hay tareas hechas",
    "No blocked tasks": "No hay tareas bloqueadas",
    "All kinds": "Todos los tipos",
    "Gate / judge rejected": "Rechazos del gate o del juez",
    "Blocked tasks": "Tareas bloqueadas",
    "Stops (quota, baseline…)": "Paradas (cuota, baseline…)",
    "Other": "Otras",
    "Search task or reason…": "Buscar tarea o motivo…",
    "Select an incident to read its full reason.": "Selecciona una incidencia para leer su motivo completo.",
    "judge: {razon}": "juez: {razon}",
    "↩ Revert selected commit…": "↩ Revertir el commit seleccionado…",
    "Copy SHA": "Copiar SHA",
    "↩ Revert this commit…": "↩ Revertir este commit…",
    "Wait for the quota and go on alone": "Esperar la cuota y seguir solo",
    "When the quota runs out, the loop sleeps until the reset time the provider gives and goes on; if it is still out, the waits grow.": "Si se acaba la cuota, el loop duerme hasta la hora de reinicio que da el proveedor y sigue; si sigue agotada, las esperas crecen.",
    "If it runs out, go on with:": "Si se acaba, seguir con:",
    "nobody (stop or wait)": "nadie (parar o esperar)",
    "Fallback agent: when the task agent is out of quota the run goes on at once with this one, which gets the half-done work.": "Agente de respaldo: si el agente de la tarea se queda sin cuota, el run sigue al momento con este, que recibe el trabajo a medias.",
    "model (empty = the agent's)": "modelo (vacío = el del agente)",
    "Pending (the loop does it)": "Pendiente (la hace el loop)",
    "Save": "Guardar",
    "Cancel": "Cancelar",
    "Edit task": "Editar tarea",
    "Title:": "Título:",
    "State:": "Estado:",
    "For a person (the loop skips it)": "Para una persona (el loop no la toca)",
    "— (not set)": "— (sin indicar)",
    "Agent + model:": "Agente + modelo:",
    "Reviewer + model:": "Revisor + modelo:",
    "Gate for this task": "Gate de esta tarea",
    "None ticked = every check. The judge always runs.": "Ninguno marcado = todos los checks. El juez corre siempre.",
    "extra command after the checks, e.g. npm run e2e": "comando extra después de los checks, p. ej. npm run e2e",
    "Extra command:": "Comando extra:",
    "part of the repo, e.g. src/api (parallel mode)": "parte del repo, p. ej. src/api (modo paralelo)",
    "Zone:": "Zona:",
    "Criterion:": "Criterio:",
    "Add «not specified is not a reason to reject»": "Añadir «lo no especificado no es motivo de rechazo»",
    "If the loop is running, the change applies from its next task.": "Si el loop está corriendo, el cambio se aplica desde su siguiente tarea.",
    "the project's ({defecto})": "el del proyecto ({defecto})",
    "model, e.g. openai/gpt-6.2-sol (empty = the agent's)": "modelo, p. ej. openai/gpt-6.2-sol (vacío = el del agente)",
    "The task needs a title.": "La tarea necesita un título.",
    "Not saved: {error}": "No se guardó: {error}",
    "plan.md changed meanwhile (the loop or another editor). Open the task again.": "plan.md cambió mientras tanto (el loop u otro editor). Vuelve a abrir la tarea.",
    "Save or reload plan.md first: it has unsaved changes.": "Guarda o recarga plan.md primero: tiene cambios sin guardar.",
    "double click to edit": "doble clic para editar",
    "Ready to start": "Lista para empezar",
    "In progress": "En curso",
    "For a person": "Para una persona",
    "Waiting for its dependencies": "Esperando a sus dependencias",
    "Phase": "Fase",
    "Needs": "Necesita",
    "Unlocks": "Desbloquea",
    "Will use": "Usará",
    "If it resists": "Si se resiste",
    "line": "línea",
    "Step {n}": "Paso {n}",
    "Fit": "Ajustar",
    "Fit the whole graph": "Ajustar todo el grafo",
    "Zoom in": "Acercar",
    "Zoom out": "Alejar",
    "🕸 Task graph": "🕸 Grafo de tareas",
    "Hover a task to see its phase, what it needs, what it unlocks and which agent and model will run it. Click it to highlight its chain.": "Pasa el cursor por una tarea para ver su fase, qué necesita, qué desbloquea y qué agente y modelo la hará. Haz clic para resaltar su cadena.",
    "e.g. 22:00": "p. ej. 22:00",
    "More project actions": "Más acciones del proyecto",
    "Remove this project from the list…": "Quitar este proyecto de la lista…",
    "Work": "Trabajo",
    "Memory": "Memoria",
    "Analysis": "Análisis",
    "System": "Sistema",
    "Agent + Model (reviewer):": "Agente + Modelo (revisor):",
    "Agent + Model (task):": "Agente + Modelo (tarea):",
    "Applying framework cleanup in git...": "Aplicando limpieza del framework en git...",
    "Author": "Autor",
    "Blocked": "Bloqueadas",
    "Blocked task: {tarea}": "Tarea bloqueada: {tarea}",
    "Bot Token (from @BotFather)": "Bot Token (de @BotFather)",
    "Bot Token:": "Bot Token:",
    "Branch: {rama}": "Rama: {rama}",
    "Branch: —": "Rama: —",
    "Chat ID (numeric, e.g. 123456789)": "Chat ID (numérico, ej. 123456789)",
    "Chat ID:": "Chat ID:",
    "Clear output": "Limpiar salida",
    "Collapse/expand panel": "Colapsar/expandir panel",
    "Configuration saved ✓": "Configuración guardada ✓",
    "Continue": "Continuar",
    "Copy everything to clipboard": "Copiar todo al portapapeles",
    "Corrupted projects registry": "Registro de proyectos corrupto",
    "Cost USD": "Coste USD",
    "Could not read the projects registry:\n{ruta}":
        "No se pudo leer el registro de proyectos:\n{ruta}",
    "Could not revert commit {sha}": "No se pudo revertir el commit {sha}",
    "Could not send. Check the configuration.":
        "No se pudo enviar. Revisa la configuración.",
    "Date": "Fecha",
    "Destination (international format, e.g. 34600123456)":
        "Destino (formato internacional, ej. 34600123456)",
    "Destination (to):": "Destino (to):",
    "Discord Webhook": "Discord Webhook",
    "Done": "Hechas",
    "Dual gate: the reviewer requires VERDICT: PASS before commit":
        "Gate doble: el revisor exige VERDICT: PASS antes del commit",
    "Duration": "Duración",
    "Duration (s)": "Duración (s)",
    "Dédalo running": "Dédalo en marcha",
    "Dédalo — control panel": "Dédalo — panel de control",
    "Enable Discord notifications": "Activar notificaciones Discord",
    "Enable Telegram notifications": "Activar notificaciones Telegram",
    "Enable WhatsApp notifications": "Activar notificaciones WhatsApp",
    "Error": "Error",
    "Error: {msg}": "Error: {msg}",
    "Est. Cost": "Coste est.",
    "Est. Cost (USD)": "Coste est. (USD)",
    "Estimated cost per task (USD):": "Coste estimado por tarea (USD):",
    "Events to notify (per enabled platform)":
        "Eventos a notificar (por plataforma activada)",
    "Explain what the agent must fix (it will be injected into the next attempt):":
        "Explica qué debe corregir el agente (se inyectará en el siguiente intento):",
    "Export metrics CSV": "Exportar métricas CSV",
    "Failures, aborts and blocked tasks with their real reason.":
        "Fallos, abortos y tareas bloqueadas con su motivo real.",
    "Framework out of git": "Framework fuera de git",
    "Full history": "Historial completo",
    "Gate": "Gate",
    "Gate output": "Salida del gate",
    "Gate: OK / FAIL": "Gate: OK / FAIL",
    "Git": "Git",
    "Injected into the agent before every task; it adds an entry automatically when a task gets blocked.":
        "Se inyecta en el agente antes de cada tarea; añade una entrada automáticamente cuando una tarea se bloquea.",
    "Installed: {inst}\nWith session: {ses}\nModels: only for opencode":
        "Instalados: {inst}\nCon sesión: {ses}\nModelos: solo para opencode",
    "Installed: {inst}\nWith session: {ses}\nModels: choose a model supported by the selected CLI":
        "Instalados: {inst}\nCon sesión: {ses}\nModelos: elige uno compatible con el CLI seleccionado",
    "Codex uses OpenAI models available to your account; an empty selection uses your Codex configuration":
        "Codex usa modelos OpenAI disponibles en tu cuenta; sin selección usa tu configuración de Codex",
    "Internet: ?": "Internet: ?",
    "It already had all the Dédalo files.": "Ya tenía todos los ficheros de Dédalo.",
    "It may be truncated or hand-edited. A full copy has been saved to:\n{copia}\n\nIf you quit now, the file stays where it is and you can repair it or restore it by hand. If you prefer to continue, the project list will start empty (your data is still in the copy).":
        "Puede estar truncado o editado a mano. Se ha guardado una copia completa en:\n{copia}\n\nSi sales ahora, el fichero se queda donde está y puedes repararlo o restaurarlo a mano. Si prefieres continuar, la lista de proyectos empezará vacía (tus datos siguen en la copia).",
    "It will run:\n1) Add the Dédalo block to the project's .gitignore\n2) git rm --cached of dedalo.sh, gate.sh, gate_checks/, plan.md,\n   lecciones.md, mapeo.txt, progreso.log, metrics.jsonl, etc.\n\nThe files REMAIN on disk (dedalo needs them); they just stop being in the git repo.\nContinue?":
        "Ejecutará:\n1) Añadir el bloque de Dédalo al .gitignore del proyecto\n2) git rm --cached de .dedalo/, gate.sh, gate_checks/,\n   progreso.log, metrics.jsonl, mapeo.txt, etc.\n\nLos ficheros PERMANECEN en disco (dedalo los necesita); simplemente dejan de estar en el repo git.\n¿Continuar?",
    "Iter": "Iter",
    "Iteration": "Iteración",
    "Language": "Idioma",
    "Language saved; restart to apply it": "Idioma guardado; reinicia para aplicarlo",
    "Language:": "Idioma:",
    "Last 100 iters": "Últimas 100 iter",
    "Last 50 iters": "Últimas 50 iter",
    "Last update: {n} iterations": "Última actualización: {n} iteraciones",
    "Latency": "Latencia",
    "Latency (ms)": "Latencia (ms)",
    "Launch options": "Opciones de lanzamiento",
    "Line {linea}": "Línea {linea}",
    "Logs": "Logs",
    "Loop output (live progress)": "Salida del loop (progreso en vivo)",
    "Loop stopped": "Loop parado",
    "Max budget (USD, 0 = no limit):": "Presupuesto máx. (USD, 0 = sin límite):",
    "Max iterations:": "Máx. iteraciones:",
    "🌳 Task tree": "🌳 Árbol de tareas",
    "No tasks in plan.md yet": "Todavía no hay tareas en plan.md",
    "Tasks": "Tareas",
    "Show:": "Mostrar:",
    "All": "Todas",
    "State": "Estado",
    "Weight": "Peso",
    "Auto (weight)": "Auto (peso)",
    "Remote control from this chat (status, pause, stop, approve)": "Control remoto desde este chat (estado, pausar, detener, aprobar)",
    "Allowed Telegram user ids, comma-separated": "Ids de usuario de Telegram permitidos, separados por comas",
    "Allowed users:": "Usuarios permitidos:",
    "🆕 Dédalo {version} is available: {url}": "🆕 Dédalo {version} ya está disponible: {url}",
    "📄 Open the last iteration's detail": "📄 Abrir el detalle de la última iteración",
    "No iteration detail yet": "Todavía no hay detalle de ninguna iteración",
    "Max iterations (0 = automatic):": "Máx. iteraciones (0 = automático):",
    "Message": "Mensaje",
    "Model": "Modelo",
    "Models refreshed": "Modelos actualizados",
    "Refreshing models…": "Actualizando modelos…",
    "Preparing loop…": "Preparando el loop…",
    "Loop not started": "El loop no se inició",
    "Loop started": "Loop iniciado",
    "claude only runs Anthropic models: anthropic/haiku is the "
    "cheapest, sonnet and opus are stronger":
        "claude solo usa modelos de Anthropic: anthropic/haiku es el más "
        "barato; sonnet y opus son más potentes",
    "> loop not started: preparing the launch failed":
        "> el loop no se inició: falló la preparación del lanzamiento",
    "No CLI agent with a session was detected (opencode, codex or claude)":
        "No se detectó ningún agente CLI con sesión (opencode, codex o claude)",
    "No internet": "Sin internet",
    "No project": "Sin proyecto",
    "No tests yet": "Sin pruebas todavía",
    "Nothing to clean (it was already clean)": "Nada que limpiar (ya estaba limpio)",
    "Parent (base branch):": "Padre (rama base):",
    "Pending": "Pendientes",
    "Pending: {pend}   ·   Done: {hecho}   ·   Blocked: {bloqueada}":
        "Pendientes: {pend}   ·   Hechas: {hecho}   ·   Bloqueadas: {bloqueada}",
    "Phone Number ID": "Phone Number ID",
    "Phone Number ID:": "Phone Number ID:",
    "Plan": "Plan",
    "Project": "Proyecto",
    "Project ready": "Proyecto listo",
    "Gate templates": "Plantillas de gate",
    "Gate templates:": "Plantillas de gate:",
    "Select the stacks this project uses:":
        "Selecciona los lenguajes que usa este proyecto:",
    "None checked = python/backend (default)":
        "Ninguno marcado = python/backend (por defecto)",
    "default (python/backend)": "por defecto (python/backend)",
    "Auto-detect": "Autodetectar",
    "Detect stacks from project files and apply templates":
        "Detecta los lenguajes por los archivos del proyecto y aplica las "
        "plantillas",
    "Edit templates…": "Editar plantillas…",
    "Open checklist to pick templates":
        "Abre la lista para elegir plantillas",
    "Comma-separated list of gate templates (web, python, rust, go, etc.). "
    "History saves last 5 per project.":
        "Lista de plantillas de gate separadas por comas (web, python, rust, "
        "go, etc.). El historial guarda las últimas 5 por proyecto.",
    "Project removed": "Proyecto eliminado",
    "Project to work on (branch):": "Proyecto a trabajar (rama):",
    "Project:": "Proyecto:",
    "Project: {nombre} — {ruta}": "Proyecto: {nombre} — {ruta}",
    "Quit and repair it by hand": "Salir y repararlo a mano",
    "Real Cost": "Coste real",
    "Real Cost (USD)": "Coste real (USD)",
    "Reason": "Motivo",
    "Refresh": "Refrescar",
    "Rejection reason": "Motivo del rechazo",
    "Reload": "Recargar",
    "Remove": "Quitar",
    "Remove project": "Quitar proyecto",
    "Remove the project from the list?\n\nIts dedalo files will also be deleted from disk:\n  · .dedalo/ (scripts, gate_checks and run state)\n  · plan.md, lecciones.md and CONTEXTO.md\n\nThe rest of the project's code is NOT touched.":
        "¿Quitar el proyecto de la lista?\n\nTambién se borrarán de disco sus ficheros de dedalo:\n  · .dedalo/ (scripts, gate_checks y estado)\n  · plan.md, lecciones.md y CONTEXTO.md\n\nEl resto del código del proyecto NO se toca.",
    "Removed from the list and deleted:\n  · {lista}":
        "Quitado de la lista y borrado:\n  · {lista}",
    "Removed from the list.": "Quitado de la lista.",
    "Revert commit": "Revertir commit",
    "Revert commit {sha}?\n\nIt will run: git revert --no-commit {sha_full} && git commit -m 'revert: ...'\nThis creates a new commit that undoes the changes.":
        "¿Revertir el commit {sha}?\n\nEjecutará: git revert --no-commit {sha_full} && git commit -m 'revert: ...'\nEsto crea un commit nuevo que deshace los cambios.",
    "Reverting commit {sha}...": "Revirtiendo commit {sha}...",
    "Review diff manually before each commit (pauses the loop)":
        "Revisar el diff a mano antes de cada commit (pausa el loop)",
    "Reviewer": "Revisor",
    "Reviewer: PASS / FAIL": "Revisor: PASS / FAIL",
    "Run": "Ejecutar",
    "Run gate": "Ejecutar gate",
    "Run the project's gate": "Ejecutar el gate del proyecto",
    "SHA": "SHA",
    "Save lecciones.md": "Guardar lecciones.md",
    "Save plan.md": "Guardar plan.md",
    "Save settings": "Guardar ajustes",
    "See progreso.log": "Ver progreso.log",
    "Select the project root": "Selecciona la raíz del proyecto",
    "Settings saved": "Ajustes guardados",
    "Shut down now": "Apagar ahora",
    "Start from scratch (copy preserved)": "Empezar de cero (copia conservada)",
    "Status": "Estado",
    "Stop the loop before removing a project.":
        "Detén el loop antes de quitar un proyecto.",
    "Stop the loop before switching projects.":
        "Detén el loop antes de cambiar de proyecto.",
    "Task": "Tarea",
    "Task: {tarea}": "Tarea: {tarea}",
    "Tasks completed / iteration": "Tareas completadas / iteración",
    "Test {a}": "Test {a}",
    "The application will shut down in <b>{restante}</b> s.":
        "La aplicación se apagará en <b>{restante}</b> s.",
    "The gate will run code from this repository with your permissions, without a sandbox:\n\n{detalle}\n\nRun it only if you trust this project. Trust and run?":
        "El gate ejecutará código de este repositorio con tus permisos, sin sandbox:\n\n{detalle}\n\nEjecútalo solo si confías en este proyecto. ¿Confiar y ejecutar?",
    "The interface language will change on the next start. Restart Dédalo now?":
        "El idioma de la interfaz cambiará en el próximo arranque. ¿Reiniciar Dédalo ahora?",
    "The project was prepared:\n\n  · {detalles}\n\nPress '▶ Start loop' whenever you want to start.":
        "El proyecto quedó preparado:\n\n  · {detalles}\n\nPulsa '▶ Iniciar loop' cuando quieras empezar.",
    "Theme:": "Tema:",
    "There is no internet connection.\n\nThe opencode AI models cannot respond and the loop will stop on start. Connect to the network and try again.":
        "No hay conexión a internet.\n\nLos modelos IA de opencode no podrán responder y el loop se detendrá al arrancar. Conéctate a la red e inténtalo de nuevo.",
    "This project has no valid path associated (orphan config).\n\nRemove it from the list?":
        "Este proyecto no tiene una ruta válida asociada (config huérfana).\n\n¿Quitarlo de la lista?",
    "Time": "Hora",
    "Tokens In": "Tokens Entrada",
    "Tokens Out": "Tokens Salida",
    "Total": "Total",
    "Type": "Tipo",
    "Undoes the change (creates a new commit)":
        "Deshace el cambio (crea un commit nuevo)",
    "Until (HH:MM, empty = no limit):": "Hasta (HH:MM, vacío = sin límite):",
    "Webhook URL (from Server Settings → Integrations)":
        "Webhook URL (desde Ajustes del servidor → Integraciones)",
    "Webhook URL:": "Webhook URL:",
    "Webhook {plataforma}: {msg}": "Webhook {plataforma}: {msg}",
    "WhatsApp (Meta Cloud API)": "WhatsApp (Meta Cloud API)",
    "[GUI] Rejected: {motivo}": "[GUI] Rechazado: {motivo}",
    "[auto-provision] Templates installed: {lista}":
        "[auto-provision] Plantillas instaladas: {lista}",
    "[auto-update] Templates updated: {lista}":
        "[auto-update] Plantillas actualizadas: {lista}",
    "[fin] error: FailedToStart (could not start the process)":
        "[fin] error: FailedToStart (no se pudo iniciar el proceso)",
    "[fin] exit={code} ({status})": "[fin] exit={code} ({status})",
    "auto (no agents with session)": "auto (sin agentes con sesión)",
    "auto → {agente}": "auto → {agente}",
    "base branch": "rama base",
    "git initialized (branch master) with {n} files":
        "git inicializado (rama master) con {n} ficheros",
    "incidencias.jsonl does not exist yet": "incidencias.jsonl no existe aún",
    "lecciones.md does not exist yet": "lecciones.md no existe aún",
    "lecciones.md saved ({ruta})": "lecciones.md guardado ({ruta})",
    "mapear.sh not found in the project": "mapear.sh no encontrado en el proyecto",
    "mapeo.txt not found": "mapeo.txt no encontrado",
    "mapeo.txt regenerated ({ruta})": "mapeo.txt regenerado ({ruta})",
    "none": "ninguno",
    "plan.md does not exist yet": "plan.md no existe aún",
    "plan.md saved ({ruta})": "plan.md guardado ({ruta})",
    "stopping the loop…": "deteniendo el loop…",
    "the loop is not responding to SIGTERM; forcing with SIGKILL…":
        "el loop no responde a SIGTERM; forzando con SIGKILL…",
    "unknown": "desconocido",
    "work branch": "rama del trabajo",
    "{actual} does not accept --model here: the model configured in its own account is used":
        "{actual} no acepta --model aquí: se usa el modelo configurado en su propia cuenta",
    "{agente} (no login)": "{agente} (sin login)",
    "{agente}: installed but no session started":
        "{agente}: instalado pero sin sesión iniciada",
    "{n} incident(s) · {ruta}": "{n} incidencia(s) · {ruta}",
    "· .gitignore updated: {modificado}": "· .gitignore actualizado: {modificado}",
    "· files out of tracking: {salidos}": "· ficheros fuera de seguimiento: {salidos}",
    "↩ Revert": "↩ Revertir",
    "↻ Refresh models": "↻ Refrescar modelos",
    "⏳ {a}: sending test…": "⏳ {a}: enviando prueba…",
    "⏸ Pending review": "⏸ Revisión pendiente",
    "■ Stop": "■ Detener",
    "▶ Start loop": "▶ Iniciar loop",
    "⚠ Blocked task: {tarea}": "⚠ Tarea bloqueada: {tarea}",
    "⚠ Incidents": "⚠ Incidencias",
    "⚠ Loop incidents": "⚠ Incidencias del loop",
    "⚠ PC too hot": "⚠ PC demasiado caliente",
    "⚠ Task blocked": "⚠ Tarea bloqueada",
    "For a person: {n}": "Para una persona: {n}",
    "👤 For a person · {tarea}": "👤 Para una persona · {tarea}",
    "⚠ git not available: check that it is installed and your identity is configured (git config user.name/user.email)":
        "⚠ git no disponible: comprueba que está instalado y tu identidad configurada (git config user.name/user.email)",
    "✅ Loop finished": "✅ Loop finalizado",
    "📝 Tasks added to the plan during a run": "📝 Tareas añadidas al plan durante un run",
    "✅ Task completed (gate and reviewer passed)":
        "✅ Tarea completada (gate y revisor OK)",
    "✓ .gitignore updated and {salidos} files stopped being tracked (left uncommitted; commit in the project's repo if you want to persist it)":
        "✓ .gitignore actualizado y {salidos} ficheros dejaron de rastrearse (quedan sin commitear; haz commit en el repo del proyecto si quieres persistirlo)",
    "✓ Approve and commit": "✓ Aprobar y commitear",
    "✓ Commit {sha} reverted": "✓ Commit {sha} revertido",
    "✓ Diff approved, continuing loop…": "✓ Diff aprobado, continuando el loop…",
    "✗ Diff rejected: {motivo}…": "✗ Diff rechazado: {motivo}…",
    "✗ Error reverting {sha}": "✗ Error al revertir {sha}",
    "✗ Reject and retry": "✗ Rechazar y reintentar",
    "✗ {a}: incomplete configuration": "✗ {a}: configuración incompleta",
    "＋ New lesson": "＋ Nueva lección",
    "💥 Critical error": "💥 Error crítico",
    "💸 Tokens exhausted": "💸 Tokens agotados",
    "💾 Save settings": "💾 Guardar configuración",
    "📊 Loop Metrics": "📊 Métricas del Loop",
    "📊 Metrics": "📊 Métricas",
    "📋 Copy": "📋 Copiar",
    "📥 Export CSV": "📥 Exportar CSV",
    "🔄 Refresh now": "🔄 Actualizar ahora",
    "🔄 Regenerate map": "🔄 Regenerar mapeo",
    "🔄 reloaded ({ruta})": "🔄 recargado ({ruta})",
    "🔔 Notifications": "🔔 Notificaciones",
    "One message per task that ends green, with its commit.":
        "Un mensaje por cada tarea que termina en verde, con su commit.",
    "Only for loops launched outside the panel (MCP tools or command line).":
        "Solo para loops lanzados fuera del panel (herramientas MCP o línea de comandos).",
    "🔴 Internet: NO CONNECTION — AI models won't respond":
        "🔴 Internet: SIN CONEXIÓN — los modelos IA no responderán",
    "🗑 Clear": "🗑 Limpiar",
    "🗺 Map": "🗺 Mapa",
    "🚀 Loop started": "🚀 Loop iniciado",
    "🚀 Started from MCP / CLI": "🚀 Iniciado por MCP / CLI",
    "🛡 Security": "🛡 Seguridad",
    "Δ Changes by delta": "Δ Cambios por delta",
    "A change describes what it ADDS, MODIFIES and REMOVES from ESPEC.md, and its tasks. Apply puts the tasks in the plan; when they are done the run merges the change into ESPEC.md.": "Un cambio describe lo que AÑADE, MODIFICA y ELIMINA de ESPEC.md, y sus tareas. Aplicar mete las tareas en el plan; cuando se terminan, el run fusiona el cambio en ESPEC.md.",
    "New…": "Nuevo…",
    "Open": "Abrir",
    "Validate": "Validar",
    "Apply to plan": "Aplicar al plan",
    "Archive": "Archivar",
    "New change": "Cambio nuevo",
    "Id (lowercase and hyphens, e.g. login-google):": "Id (minúsculas y guiones, p. ej. login-google):",
    "Valid": "Válido",
    "{n} task(s) added to plan.md": "{n} tarea(s) añadidas a plan.md",
    "Merged into ESPEC.md and archived in {ruta}": "Fusionado en ESPEC.md y archivado en {ruta}",
    "Δ Changes…": "Δ Cambios…",
    "Changes by delta against ESPEC.md, for projects that already exist": "Cambios por delta contra ESPEC.md, para proyectos que ya existen",
    "Acceptance scripts the agents never see; the gate only tells them how many failed. They live in .dedalo/escenarios of your folder.": "Scripts de aceptación que los agentes nunca ven; el gate solo les dice cuántos fallaron. Viven en .dedalo/escenarios de tu carpeta.",
    "🔒 Hidden test scenarios…": "🔒 Escenarios de prueba ocultos…",
    "Whole guide": "Guía completa",
    "📘 Guide": "📘 Guía",
    "More options (parallel agents, isolation, group work, PR mode…) in Settings → Expert mode.": "Más opciones (agentes en paralelo, aislamiento, trabajo en grupo, modo PR…) en Ajustes → Modo experto.",
    "Expert mode": "Modo experto",
    "Show every option (parallel agents, isolation, group work, PR mode, cost per task)": "Mostrar todas las opciones (agentes en paralelo, aislamiento, trabajo en grupo, modo PR, coste por tarea)",
    "PR mode: open a pull request per task and wait for its CI": "Modo PR: abre un pull request por tarea y espera su CI",
    "empty = working alone": "vacío = trabajas solo",
    "Group work: your GitHub user. Dédalo skips tasks with another responsable: and reserves a free one in main (pull, commit, push) before starting it.": "Trabajo en grupo: tu usuario de GitHub. Dédalo salta las tareas con otro responsable: y reserva una libre en main (pull, commit, push) antes de empezarla.",
    "GitHub user (group work):": "Usuario de GitHub (en grupo):",
    "Floor": "Piso",
    "Depends on": "Depende de",
    "Lane": "Carril",
    "Experimental: ready tasks run at once, each in its own copy. 1 = in a row (as always). Plans without depende: always run in a row.": "Experimental: las tareas listas corren a la vez, cada una en su copia. 1 = en fila (como siempre). Los planes sin depende: corren siempre en fila.",
    "Agents at once (experimental):": "Agentes a la vez (experimental):",
    "shared build dir": "carpeta de compilación compartida",
    "build dir per lane": "carpeta de compilación por carril",
    "Builds:": "Compilación:",
    "{n} lanes active": "{n} carriles activos",
    "package registries (default) — comma-separated hosts, *.domain allowed": "registros de paquetes (por defecto) — hosts separados por comas, se admite *.dominio",
    "Hosts the isolated agents and gate may reach besides the model provider. Empty = the default package registries (npm, PyPI, crates.io, Go, GitHub).": "Hosts a los que pueden llegar los agentes y el gate aislados además del proveedor del modelo. Vacío = los registros de paquetes por defecto (npm, PyPI, crates.io, Go, GitHub).",
    "Isolated network:": "Red aislada:",
    "Isolate agents and gate (sandbox, closed network)": "Aislar agentes y gate (sandbox, red cerrada)",
    "bubblewrap on Linux, or Podman/Docker with an image: only the repo copy is mounted, the rest of your home is hidden and the network only reaches the model provider and the package registries.": "bubblewrap en Linux, o Podman/Docker con una imagen: solo se monta la copia del repo, el resto de tu home queda oculto y la red solo llega al proveedor del modelo y a los registros de paquetes.",
    "Isolation not available": "Aislamiento no disponible",
    "Isolation is on but cannot be used: {motivo}.\n\nRun this time WITHOUT isolation?": "El aislamiento está activado pero no se puede usar: {motivo}.\n\n¿Ejecutar esta vez SIN aislar?",
    "🔒 isolated": "🔒 aislado",
    "🏰 Adventure": "🏰 Aventura",
    "Equip: {tarea}": "Equipar: {tarea}",
    "automatic": "automático",
    "Character (agent):": "Personaje (agente):",
    "Weapon (model):": "Arma (modelo):",
    "Weight:": "Peso:",
    "Click a task to equip it (agent, model, weight).": "Pulsa una misión para equiparla (agente, modelo, peso).",
    "Lv. {n}": "Nv. {n}",
    "energy: unknown": "energía: desconocida",
    "recharging until {hora}": "recargando hasta las {hora}",
    "energy %p%": "energía %p%",
    "⚔ now: {tarea}": "⚔ ahora: {tarea}",
    "💤 resting": "💤 descansando",
    "Your character": "Tu personaje",
    "Your party": "Tu grupo",
    "hero (does the task)": "héroe (hace la tarea)",
    "guardian (reviews)": "guardián (revisa)",
    "Achievements: {lista}": "Logros: {lista}",
    "No achievements yet in this project.": "Aún no hay logros en este proyecto.",
    "Achievement unlocked: {logro}": "Logro desbloqueado: {logro}",
    "⚙ Settings": "⚙ Ajustes",
    "Appearance": "Apariencia",
    "🎮 themes change fonts, shapes and icons too.": "Los temas 🎮 cambian también fuentes, formas e iconos.",
    "Game mode": "Modo juego",
    "Game mode (missions, trials, achievements)": "Modo juego (misiones, pruebas, logros)",
    "Only changes what you see: plan.md, the engine and the MCP stay the same.": "Solo cambia lo que ves: plan.md, el motor y el MCP siguen igual.",
    "🟢 Internet: OK": "🟢 Internet: OK",
    "🧠 Lessons": "🧠 Lecciones",
    "🧠 Project memory": "🧠 Memoria del proyecto",
    "📋 Context": "📋 Contexto",
    "📋 Project context": "📋 Contexto del proyecto",
    "Permanent context injected into the agent and reviewer before every task. Write architecture notes, constraints, decision logs, etc.":
        "Contexto permanente inyectado en el agente y el revisor antes de cada tarea. Escribe notas de arquitectura, restricciones, registros de decisiones, etc.",
    "CONTEXTO.md saved ({ruta})": "CONTEXTO.md guardado ({ruta})",
    "CONTEXTO.md does not exist yet": "CONTEXTO.md aún no existe",
    "# Project context — permanent notes\n\n": "# Contexto del proyecto — notas permanentes\n\n",
    "🧪 Test Discord": "🧪 Probar Discord",
    "🧪 Test Telegram": "🧪 Probar Telegram",
    "🧪 Test WhatsApp": "🧪 Probar WhatsApp",
    "🧹 Framework out of git": "🧹 Framework fuera de git",
    # Run cockpit (cabina.py)
    'Agent': 'Agente',
    'Picks the next pending task of plan.md and gathers context.': 'Elige la siguiente tarea pendiente de plan.md y reúne contexto.',
    'The AI agent works on the task in its own branch.': 'El agente de IA trabaja en la tarea en su propia rama.',
    "The project's checks (tests, lint, criterio) must pass.": 'Los checks del proyecto (tests, lint, criterio) deben pasar.',
    'A second model reviews the diff before it is accepted.': 'Un segundo modelo revisa el diff antes de aceptarlo.',
    'The accepted work is committed and merged into the run branch.': 'El trabajo aceptado se commitea y se fusiona en la rama del run.',
    'Click to see its output': 'Haz clic para ver su salida',
    'Checking internet and the baseline gate…': 'Comprobando internet y el gate inicial…',
    'Failed at: {f}': 'Falló en: {f}',
    'Last run': 'Última ejecución',
    'No tasks in plan.md': 'No hay tareas en plan.md',
    'Nothing running': 'Nada en marcha',
    'Now in {titulo} · {h}/{n}': 'Ahora en {titulo} · {h}/{n}',
    'Now: {tarea}': 'Ahora: {tarea}',
    'Open the Run section': 'Abrir la sección Ejecutar',
    'Pending task': 'Tarea pendiente',
    'Plan {hechas}/{total} · {pct}%': 'Plan {hechas}/{total} · {pct}%',
    'Preparing the run': 'Preparando la ejecución',
    'Press ▶ Start loop to work through the pending tasks of plan.md': 'Pulsa ▶ Iniciar loop para trabajar las tareas pendientes de plan.md',
    "Run the project's checks now, without an agent": 'Ejecuta ahora los checks del proyecto, sin agente',
    'Task {i} of {n}': 'Tarea {i} de {n}',
    'The loop is working on this task': 'El loop está trabajando en esta tarea',
    'This run': 'Esta ejecución',
    'attempt {k}/{m}': 'intento {k}/{m}',
    'estimating time left…': 'calculando el tiempo restante…',
    'failed {n}×': 'falló {n}×',
    'running for {d}': 'lleva {d}',
    'see Logs': 'mira Logs',
    'your review': 'tu revisión',
    'your turn': 'te toca',
    '{fase} is running right now; its output appears here when it finishes. Live output: Logs.': '{fase} está en marcha; su salida aparece aquí al terminar. Salida en vivo: Logs.',
    '{fase}: no output yet in this run.': '{fase}: todavía no hay salida en esta ejecución.',
    '{h} h {m:02d} min': '{h} h {m:02d} min',
    '{n} attempt(s)': '{n} intento(s)',
    '{n} blocked': '{n} bloqueadas',
    '{n} pending': '{n} pendientes',
    '{ok} done, {bloq} blocked in {dur}': '{ok} hechas, {bloq} bloqueadas en {dur}',
    '{titulo}: {hechas}/{total} done': '{titulo}: {hechas}/{total} hechas',
    '≈ {eta} left · {media} per task': '≈ faltan {eta} · {media} por tarea',
    '⏸ Waiting for your review': '⏸ Esperando tu revisión',
    '▶ Now · {tarea}': '▶ Ahora · {tarea}',
    '○ Idle': '○ Parado',
    '● Running': '● En marcha',
    '● Starting (baseline gate)…': '● Arrancando (gate inicial)…',
    '✓ Finished': '✓ Terminado',
    '✗ Stopped: {motivo}': '✗ Detenido: {motivo}',
    '✗ The loop stopped unexpectedly': '✗ El loop se detuvo inesperadamente',
    "Checking internet…": "Comprobando internet…",
    "Reading your projects…": "Leyendo tus proyectos…",
    "Loading themes…": "Cargando temas…",
    "Checking agents: {agentes}…": "Comprobando agentes: {agentes}…",
    "Agent {agente} {marca}": "Agente {agente} {marca}",
    "Building the panel…": "Construyendo el panel…",
    "Ready": "Listo",
}
