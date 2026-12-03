# Dédalo MCP Server

`dedalo.mcp_server` exposes Dédalo over the **Model Context Protocol** (stdio,
JSON-RPC). It is the same panel, without the GUI: an MCP client can list
projects, read their memory and logs, run the gate, start and stop the loop,
and answer a pending manual review.

Use it when you want another agent — a "pilot" — to supervise Dédalo, or when
you want to drive a project from an editor that speaks MCP.

- **Transport:** stdio only. No ports are opened.
- **Process:** headless; it does not import PySide6.
- **Source only:** the packaged binary is built `--windowed` (no console), so
  it cannot serve stdio. Run it from a checkout.

---

## Requirements

- Python 3.10+ and a Dédalo checkout.
- The `mcp` extra. `install.sh` already installs it; for a manual install:

```bash
pip install -e ".[mcp]"
```

- At least one agent CLI with a session (`opencode`, `codex` or `claude`) if
  you plan to start loops.

Verify the install:

```bash
.venv/bin/python -c "import mcp; print(mcp.__version__)"
.venv/bin/python -m dedalo.mcp_server   # starts serving; Ctrl+C to exit
```

The server speaks JSON-RPC on stdin/stdout, so running it by hand will look like
it is waiting for input. That is expected.

---

## Client configuration

Always use the **absolute path** to the virtual environment's Python. A bare
`python` may resolve to another interpreter that cannot import `dedalo`.

### opencode

Add this to your `opencode.json` (global or project-level):

```json
{
  "mcp": {
    "dedalo": {
      "type": "local",
      "command": [
        "/absolute/path/to/dedalo/.venv/bin/python",
        "-m",
        "dedalo.mcp_server"
      ],
      "enabled": true
    }
  }
}
```

### Claude Desktop

`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS, or
`%APPDATA%\Claude\claude_desktop_config.json` on Windows:

```json
{
  "mcpServers": {
    "dedalo": {
      "command": "/absolute/path/to/dedalo/.venv/bin/python",
      "args": ["-m", "dedalo.mcp_server"]
    }
  }
}
```

### Codex

Install Dédalo in its virtual environment (`pip install -e ".[mcp]"`), then:

```bash
codex mcp add dedalo -- /absolute/path/to/dedalo/.venv/bin/python -m dedalo.mcp_server
codex mcp list
```

The MCP pilot and the agent executing tasks are separate: registering this
server lets Codex supervise Dédalo. Select `codex` as the task/reviewer CLI in
Dédalo to execute work with `codex exec`. All 38 tools and the project, manual and guide
resources use the same MCP interface as other clients. Manual review rules
still apply: an MCP `APPROVE` is ignored unless explicitly enabled.

See [Codex compatibility](CODEX.md) for role permissions and verification.

### After an upgrade

**Restart the MCP client.** A long-running server keeps the modules it imported
at startup, so code changes (and packages added to `.venv`) are not picked up
until the client starts a new process. The loop engine is spawned fresh for each
run, so engine fixes apply without restarting the client.

---

## Tools

All tools return a JSON string (some return plain text, as noted). Project names
are the names registered in Dédalo, not paths.

### Read

| Tool | Parameters | Returns |
|---|---|---|
| `listar_proyectos` | — | Array of `{nombre, ruta, existe}` for every registered project. |
| `estado_proyecto` | `nombre` | Project path and existence, plan counts (`pendientes`, `hechas`, `bloqueadas`), size of `lecciones.md`/`CONTEXTO.md`, and the current loop state. |
| `leer_fichero` | `nombre`, `fichero` | Raw content of an allowed file; empty string if it does not exist. Unknown names raise `ValueError`. |
| `leer_plan` | `nombre`, `con_claves=false` | Content of `plan.md`; with `con_claves`, a JSON list of its tasks (line, state, text, per-task keys `agente`, `modelo`, `peso`, `revisor`, `modelo_revisor`) plus `errores` for invalid values. |
| `editar_tarea` | `nombre`, `tarea`, `cambios` | Edits one task like the GUI's task editor. `tarea`: title, id or line. `cambios`: any of `titulo`, `estado` (pendiente / manual / bloqueada; never hecha, that only comes from the gate), `peso`, `agente`, `modelo`, `revisor`, `modelo_revisor`, `gate`, `gate+`, `depende` (list or comma text of ids), `zona`, `criterio`; `""` removes a key. Refused if it would create a cycle or if the loop is working on that task right now; only that task's lines change (no commit). |
| `agregar_tareas` | `nombre`, `tareas` | Appends `- [ ] …` tasks (with their `criterio:` lines) to plan.md. While the loop runs they are queued and the engine adds and commits them at the start of its next iteration, on the branch it is working on; with the loop stopped they go straight into plan.md (no commit). |
| `leer_lecciones` | `nombre` | Content of `lecciones.md`. |
| `leer_contexto` | `nombre` | Content of `CONTEXTO.md`. |
| `leer_incidencias` | `nombre`, `limite=10`, `completo=false` | Last `limite` structured incidents from `incidencias.jsonl` as a JSON array; reasons cut to 300 characters unless `completo=true`. |
| `resumen_metricas` | `nombre`, `iteraciones=5` (max 100) | `{resumen, iteraciones}` parsed from `progreso.log`; the last `iteraciones` iterations. | Also `acumulado`: cost and tokens of all runs, total and per plan phase (`costo_usd` is «no disponible» when the CLI reports no tokens), `reseteo_cuota`, the last reset time a quota wait reported, and `revisor`: how many reviews rejected or left notes (`tasa_hallazgos`), from the `"tipo": "revision"` lines of metrics.jsonl.
| `cola_log` | `nombre`, `lineas=30`, `solo_ultimo_run=true` | Last `lineas` lines of `progreso.log`, by default only from the latest run's `== DEDALO INICIADO` header (an old run's `ABORTADO` is not shown as current); empty string if missing. |
| `estado_agentes` | — | Per-CLI state: installed, path, and whether it has a session. |
| `listar_modelos` | — | `{sugerido, modelos}` from the opencode catalog. |
| `listar_plantillas` | — | `{plantillas}`: the gate templates `instalar_proyecto` can install (one per stack, plus the optional `e2e`). |

Allowed `fichero` names: `plan.md`, `lecciones.md`, `CONTEXTO.md`,
`progreso.log`, `metrics.jsonl`, `incidencias.jsonl`, `mapeo.txt`.

The first three live at the project root. The four run artifacts live under
`<project>/.dedalo/estado/` (legacy root layouts are still resolved).

### Act

| Tool | Parameters | Effect |
|---|---|---|
| `instalar_proyecto` | `ruta`, `nombre=""`, `plantilla=""` (comma-separated templates or `auto`), `sobrescribir=false` | Creates the folder if needed, installs the Dédalo templates, initializes git (if absent), and registers the project. Returns `{nombre, ruta, creados, git}`. | The answer includes `avisos_plan`: templates whose checks need a file (package.json, Cargo.toml…) that none of the first 3 pending tasks says it creates.
| `confiar_gate` | `nombre` | Records consent for the project's current `gate_checks` (same as the GUI prompt). Required before a headless loop can run its gate. Returns `{proyecto, gate_confiado}`. |
| `correr_gate` | `nombre`, `timeout_s=1800` | Runs the gate **blocking** and returns `{rc, stdout, stderr}`; on timeout returns `{rc: -1, timeout: true, ...}`. Without gate consent it returns `rc: 3` and does not execute the checks. |
| `configurar_lanzamiento` | `nombre`, optional `iteraciones`, `agente_cli`, `agente`, `revisor_cli`, `revisor`, `costo_max`, `hasta`, `dual`, `reanudar_tras_cuota`, `pausa_por_fase`, `revisor_estricto`, `capturas_cmd`, `respaldo`, `pesos`, `revision_cruzada`, `trabajo_aislado`, `costo_iter`, `modelo_juez`, `padre`, `trabajo`, `pausar_si_crece`, `razonamiento` (`{tarea|revisor|juez: minimal…xhigh}`), `propuestas_con_aprobacion`, `revision_manual` (only `true`), `red_agente` (only `false`), `aislar` (only `true`; see docs/SEGURIDAD.md), `max_agentes` (1–8, experimental parallel mode), `compilacion` (`compartida`/`propia`), `modelo_escalado` (model for the retries of a task whose first attempt failed, same agent CLI) | Validates and saves the project's launch settings (the Run panel's fields) in `proyectos.json`; only the given fields change. `iteraciones=0` = automatic (pending tasks + 30 %, at least +3). Applies on the next `iniciar_loop`. Options that lower safety are GUI-only on purpose, so an MCP client cannot lift its own limits: `push`, `sin_sandbox_codex`, `comandos_extra` and `protegidos` are not accepted, `revision_manual` can only be turned on and `red_agente` only off. `trabajo_aislado`: the loop works in its own git worktree in `~/.cache/dedalo/copias/` (outside the repo; on by default for projects created with `instalar_proyecto`) and the user's folder stays free. `revision_cruzada`: the reviewer is taken from another company than the agent that did the task (claude ↔ codex; opencode by its model's provider) when one is installed, otherwise the configured one is kept and the log says so. `pesos`: `{ligero|normal|pesado: {agente_cli, agente}}`, what a task's `peso:` means (explicit `agente:`/`modelo:` in the task win over its weight, and the weight over the project's agent). `respaldo`: fallback chain `[{agente_cli, agente}]` — when the task agent runs out of quota the run goes on at once with the next one (the previous agent's partial work is offered to it as a stash); only when the whole chain is out does the quota wait apply. `capturas_cmd`: command that saves PNG screenshots of the app in `$CAPTURAS_DIR`; it runs for tasks whose title starts with `UI:` and the reviewer gets the images. |
| `integrar_run` | `nombre` | Fast-forwards the launch's parent branch (`padre`) to the newest run branch that has work it lacks. Refuses while the loop runs or with uncommitted changes; if the parent moved on (no fast-forward) it touches nothing and says so. `estado_proyecto` shows `run_sin_integrar` when there is such a run. To integrate automatically at the end of every run, set the launch's work branch (`trabajo`) to the parent. |
| `esperar_evento` | `nombre`, `tipos` (commit, fallo, bloqueo, pausa, cuota, fin; default all), `timeout=300` (max 3600), `desde` | Blocks until the loop writes a matching event and returns `{evento, linea, desde}`; pass `desde` back to continue without missing events. Returns `timeout` when nothing happened, and `fin` if the loop is no longer running. Use it instead of polling `estado_loop`/`cola_log`. |
| `limpiar` | `nombre`, `descartar` | Deletes the project's `dedalo/<run>` and `dedalo/tareas/*` branches whose work is already in the launch's parent branch (the loop also does it at the end of every run) and lists the kept work of blocked tasks (`dedalo/bloqueadas/*`); the ones in `descartar` are deleted for good. |
| `cambios` | `nombre`, `accion` (`listar`, `nuevo`, `ver`, `validar`, `aplicar`, `archivar`), `id`, `texto` | Changes by delta against `ESPEC.md` for existing projects: `nuevo` writes `cambios/<id>/cambio.md` (the template, or `texto`), `validar` checks it, `aplicar` puts its tasks into plan.md as their own phase (queued while the loop runs), `archivar` merges the delta into `ESPEC.md` once they are done (the engine also does it at the end of a run). |
| `guia` | optional `tema` (section number or words), `idioma` (`es`/`en`) | Dédalo's step-by-step guide for people: without `tema` its index, otherwise one section. Use it to explain Dédalo to someone; resource `dedalo://guia` has it whole. |
| `tareas_en_curso` | `nombre` | `{corriendo, tareas: [{carril, iteracion, tarea, rama}]}`: what is being done now; one entry per open lane in parallel mode. |
| `registro_cambios` | `nombre`, optional `ultimos` (default 10) | Change report of the latest integrated tasks in parallel mode: files with +/- lines, what each task did and `fuera_de_zona` (files outside its `zona:`). |
| `continuar_fase` | `nombre` | After a phase pause (`| pausa` in the phase header or `pausa_por_fase`), relaunches the loop with the same settings and returns the `iniciar_loop` result plus `fase_anterior`. Refuses when a loop runs or the latest run did not stop at a phase. Do the phase's `verificacion_manual` (in `estado_loop`) first. |
| `ensayo` | `nombre` | Dry run of the plan without running anything: order by levels, agent/model/gate of each task and a cost/time estimate from the project's metrics (`sin datos` when there is no history). Same as the dry run inside `validar_plan`. |
| `tareas_propuestas` | `nombre`, optional `accion` (`listar` default, `aprobar`, `descartar`), `numeros` | With the launch option `propuestas_con_aprobacion`, tasks an agent adds to plan.md during its task are moved out of the plan into this queue. `aprobar` puts them into plan.md (queued while the loop runs, like `agregar_tareas`); `descartar` drops them. |
| `pista_tarea` | `nombre`, `tarea` (text or line number), `texto` | Leaves a hint for the next attempt of that task: it goes once into the agent's prompt («PISTA DEL USUARIO») and is then discarded. To retry a blocked task, also turn its `- [B]` back into `- [ ]`. Needs the `.dedalo/` layout. |
| `deshacer_run` | `nombre`, `confirmar=false` | Takes the work/parent branch back to how it was before the last integrated run. Without `confirmar` it only previews the commits that would go; with it, it first saves them in `dedalo/deshecho/<run>` (recover with `git merge --ff-only` of that branch). Refuses while the loop runs or with uncommitted changes. Always preview and ask the user before confirming. |
| `validar_plan` | `nombre` | Checks plan.md: repeated ids, `depende:` to tasks or phases that do not exist, cycles (with the full cycle) and invalid task keys; returns a dry run with the pending tasks by level, their agent/model and an estimate from this project's metrics («sin datos» if none). Same as `python -m dedalo.plan check <plan.md>`. |
| `resumen_proyecto` | `nombre` | The project in four lines: loop state, current task, last failure and what it needs from the user. Start here instead of the log. |
| `grafo` | `nombre` | Tasks with id, title, level, state, phase, what each needs and unlocks, its weight and `usara` (the agent and model that will run a pending task: its own keys, then `pesos`, then the project); `modo` says whether the plan uses dependencies or runs in file order. |
| `instalar_skills` | `destino` (default `~/.claude/skills`) | Copies the four short skills (dedalo-piloto, dedalo-plan, dedalo-diagnostico, dedalo-reglas); never overwrites a skill of the user with the same name. The same guidance is in the server instructions. |
| `iniciar_loop` | `nombre` | Starts the engine in the background. Returns `{nombre, pid, baseline, agente_tarea, agente_revisor, revision_manual}`; it waits up to 120 s for the baseline, so `baseline.estado` is `ok`, `tolerado`, `fallo` (with `checks` and the last lines of the gate output in `salida`) or `pendiente`. Refuses if the loop is already running, there is no internet, the gate is not trusted, or no agent has a session. |
| `estado_loop` | `nombre` | `{nombre, corriendo, pid, origen, revision_pendiente, tarea_en_revision, baseline, cuota, pausa_fase, carriles, carriles_activos}`. `cuota`: `{esperando, reanuda}` while the run waits for quota. `pausa_fase`: `{fase, motivo, verificacion_manual, como_seguir}` when the latest run stopped at the end of a phase. `carriles`: the tasks being worked on (one lane until parallel agents arrive). Reflects loops started by the GUI too; `baseline` is the latest run's baseline state (see `iniciar_loop`). |
| `detener_loop` | `nombre`, `espera_s=5` | Stops the loop's whole process group (TERM, then KILL). Returns `{nombre, pid, detenido}`; `detenido: false` if it was not running or the process could not be stopped. |
| `resolver_revision` | `nombre`, `decision`, `motivo=""` | Writes `APPROVE` or `REJECT <motivo>` plus `# origen=mcp` to `.dedalo/review/decision` (mode `0600`). |

`decision` is case-insensitive and must be `APPROVE` or `REJECT`.

---

## Resources

| URI | Content |
|---|---|
| `dedalo://{nombre}/plan.md` | Task list. |
| `dedalo://{nombre}/lecciones.md` | Project memory. |
| `dedalo://{nombre}/CONTEXTO.md` | Permanent context. |
| `dedalo://{nombre}/progreso.log` | Loop log. |
| `dedalo://{nombre}/metrics.jsonl` | One JSON object per iteration. |
| `dedalo://{nombre}/incidencias.jsonl` | Structured incidents. |
| `dedalo://{nombre}/mapeo.txt` | Project map. |
| `dedalo://manual` | Full curated manual. |
| `dedalo://guia` | The step-by-step guide for people (Spanish; the `guia` tool also serves English). |

The same manual is sent in the `instructions` field of `initialize`, so the
model starts with Dédalo's vocabulary and file layout already loaded.

---

## Recommended pilot workflow

1. `listar_proyectos` → choose a project.
2. `estado_proyecto` → confirm the plan, memory and loop state.
3. `leer_contexto`, `leer_lecciones`, `leer_plan` → understand the work.
4. `cola_log` and `leer_incidencias` → see what happened last.
5. `confiar_gate` once (or after the checks change).
6. `correr_gate` → catch a broken baseline before spending tokens.
7. `iniciar_loop` → start it; keep the returned `pid`.
8. Call `esperar_evento` (or poll `estado_loop` every 30–60 s) and read `cola_log` for detail.
9. If `revision_pendiente` is true, inspect the diff in the project (the MCP
   surface does not expose a diff tool), then `resolver_revision` with
   `APPROVE` or `REJECT` plus a reason. `APPROVE` only takes effect with
   `REVISION_APRUEBA_AGENTE=1`; `REJECT` always works.
10. `detener_loop` only if you need to interrupt; otherwise wait for
    `estado_loop.corriendo` to become false and read `estado_proyecto` again.

---

## Consent, review and safety

- **Gate consent** is per project and tied to the contents of `gate_checks/`.
  `confiar_gate` is the headless equivalent of the GUI's first-run prompt.
  `correr_gate` returns `rc: 3` without it, and the engine aborts with exit
  code `3` if it runs out of options to ask.
- **Manual review:** with `REVISION_MANUAL=1` the loop pauses before each
  commit. An agent's `APPROVE` (`origen=mcp`) is **ignored by default**; the
  loop keeps waiting for a human. Set `REVISION_APRUEBA_AGENTE=1` to allow a
  pilot to approve. `REJECT` is always honored, and every decision is audited
  in `progreso.log` with its origin.
- **Push:** the loop pushes the work branch (default `dedalo/*`), never
  `main`/`master`/the configured base. Branch protection on GitHub is the final
  backstop.
- **Environment:** the engine receives only Dédalo's allowlist, not the full
  environment of the MCP client. Opt in extra variables with
  `DEDALO_ENTORNO_EXTRA`.
- **State:** the GUI, the MCP server and the engine share
  `~/.config/dedalo/loops.json`; the engine holds an exclusive `flock` for its
  lifetime, so a project cannot run two loops.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| The client does not list Dédalo | Wrong config key (`mcp` for opencode, `mcpServers` for Claude Desktop), or a relative/incorrect interpreter path. Use the absolute `.venv/bin/python`. Restart the client. |
| `ModuleNotFoundError: dedalo` or `mcp` | The client launched a different Python. Point `command` at the checkout's `.venv/bin/python` and install with `pip install -e ".[mcp]"`. |
| Tools behave like an old version | The MCP process cached the old modules. Restart the client. |
| `iniciar_loop` returns `iniciado: false` | The loop is already running, there is no internet, or no agent has a session (`estado_agentes`). |
| The gate aborts with code `3` | The project's checks are not trusted. Call `confiar_gate`, approve in the GUI, or set `DEDALO_GATE_CONSENT=1` for CI. |
| `APPROVE` seems to do nothing | Default policy ignores agent approvals. Use a human decision or set `REVISION_APRUEBA_AGENTE=1`. |
| No notifications from MCP-started loops | Configure a channel and its event switches in **Security → Notifications**; the engine uses the project's config. Failures are logged in `progreso.log`. |
| stdio transport unavailable in the binary | Expected: the packaged app is `--windowed`. Use the source checkout. |

---

## See also

- [README — MCP Server](../README.md#-mcp-server-pilot-agent)
- [Technical spec](FICHA_TECNICA.md)
- [Known bugs](BUGS_CONOCIDOS.md)

## Example: a whole run through the MCP

This is the flow `tests/test_mcp_punta_a_punta.py` runs with a real engine and
a fake agent; a client can follow the same steps.

```text
configurar_lanzamiento("app", max_agentes=2, propuestas_con_aprobacion=true)
validar_plan("app")              → errores: []
ensayo("app")                    → order by levels, agent and cost per task
confiar_gate("app")              → only once, for a repo you trust
iniciar_loop("app")              → pid and baseline; FASE 1 runs in 2 lanes
esperar_evento("app")            → waits for the next commit / pause / end
grafo("app")                     → state, level, what it unlocks, the model that will run it and lane of each task
editar_tarea("app", "api", {"peso": "pesado"})  → change one task (weight, model, gate, dependencies, criterion)
estado_loop("app")               → pausa_fase: {fase: "FASE 1", verificacion_manual: […]}
tareas_propuestas("app")         → tasks the agents proposed meanwhile
tareas_propuestas("app", "aprobar", [1])
pista_tarea("app", "Unir A y B", "reuse what A and B did")
continuar_fase("app")            → the next phase runs; the plan ends
registro_cambios("app")          → what each task changed
```

