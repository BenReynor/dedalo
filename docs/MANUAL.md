# Dédalo user manual

Dédalo runs AI coding agents (Claude Code, Codex, opencode) on your project
unattended, one task at a time, and only keeps work that passes your checks.
This manual is for using it by hand, without reading its code.

## Contents

1. [What Dédalo is: concepts](#1-what-dédalo-is-concepts)
2. [Installation and requirements](#2-installation-and-requirements)
3. [The interface, panel by panel](#3-the-interface-panel-by-panel)
4. [Writing a good plan.md](#4-writing-a-good-planmd)
5. [Gates and templates](#5-gates-and-templates)
6. [Running, following, stopping and resuming](#6-running-following-stopping-and-resuming)
7. [Agents and models](#7-agents-and-models)
8. [MCP: driving Dédalo from another agent](#8-mcp-driving-dédalo-from-another-agent)
9. [Notifications](#9-notifications)
10. [Common problems](#10-common-problems)
11. [Glossary](#11-glossary)

## 1. What Dédalo is: concepts

Dédalo takes the next task of your `plan.md`, gives it to an agent, checks the
result with your **gate**, asks a second model to **review** the diff, and
commits it only if everything passes. Then it moves on to the next task.

- **Project**: a git repository registered in Dédalo.
- **Plan** (`plan.md`): the list of tasks, grouped in phases.
- **Task**: one line `- [ ] Title` with its keys below it. `[x]` done, `[B]`
  blocked, `[M]` only a person can do it.
- **Criterion** (`criterio:`): what must be true when the task is done.
- **Gate**: the checks every change must pass (tests, lint, build…), in
  `gate_checks/`.
- **Judge**: a model that checks the criterion is met (check `98_criterio`).
- **Reviewer**: a model that reads the whole diff and answers PASS or FAIL.
- **Iteration**: one task worked on (up to two attempts).
- **Run**: one launch of the loop, from start until it stops.
- **Task branch**: each task works on `dedalo/tareas/<run>/t<n>`; the run
  collects them on `dedalo/<run>` and can integrate into your branch.
- **Lessons** (`lecciones.md`): what went wrong before, given to the agent.
- **Map** (`mapeo.txt`): modules, tests, routes and commands of the project.
- **Incidents** (`incidencias.jsonl`): one line per failure, with its cause.
- **Metrics** (`metrics.jsonl`): cost, tokens and time per agent call.
- **Context** (`CONTEXTO.md`): what the project is about, written by you.

## 2. Installation and requirements

- Python 3.10+ and git. Linux is the reference platform; macOS works;
  Windows is experimental (Git Bash needed only for a custom `mapear.sh`).
- At least one agent CLI with a session:
  - **Claude Code**: install it and log in with `claude` → `/login`.
  - **Codex**: `codex login`; on Linux its sandbox needs bubblewrap.
  - **opencode**: `opencode auth login`.
- Install Dédalo with `./install.sh`, or by hand from its folder:
  `uv venv && uv pip install -e ".[mcp]"`, then run `python -m dedalo`. Packaged builds are on the Releases page.

## 3. The interface, panel by panel

![Plan view](capturas/en/plan.png)

The left sidebar lists your projects (➕ adds one) and the sections
(`Ctrl+1` … `Ctrl+9`). **F1** opens this manual.

- **Plan**: kanban and editor of `plan.md`. Save writes the file.
- **Lessons**: editor of `lecciones.md`; «+ New lesson» adds a template.
- **Incidents**: table of failures and blocks with their real cause.
- **Run**: launch options and the cockpit (below).
- **Logs**: live `progreso.log` and gate output. «📄 Open the last
  iteration's detail» opens the agent's full text of the last iteration.
- **Map**: the live **task graph**: each task is a node and each `depende:` an arrow, so you see which branches meet and what runs at once (the task in progress pulses and its arrow flows). Each column shows its phase or step and how many are done; a plan without dependencies reads phase after phase. Hovering a task tells its phase, state, what it needs, what it unlocks, weight, the agent and model that will run it (and the retry model) and its criterion; a click highlights its chain. Wheel or −/+ to zoom, «Fit» to see it whole, drag to move. **Double-click a task** (here or on a Plan card) to open the **task editor**: state (pending, for a person, blocked, done), weight, agent + model, reviewer + model, which gate checks it runs and an extra command, what it depends on (cycles are refused), zone and criterion, with a button that adds «Lo no especificado NO es motivo de rechazo». It writes only that task's lines in `plan.md`; a running loop uses it from its next task. `mapeo.txt` is in a second tab; Regenerate rebuilds the map.
- **Git**: commit history.
- **Metrics**: tasks per iteration, estimated cost, gate and reviewer results;
  Export CSV.
- **Security**: phone notifications (see §9).
- **Settings** (⚙): theme, language and game mode. The theme applies at once.
  The 🎮 game themes (Retro pixel, HUD cyberpunk, Anime, Fantasy RPG) also
  change the font (free fonts bundled with Dédalo), the shape of borders, the
  section icons and the task graph's colours.
- **Game mode** (Settings, off by default): the screen speaks like a game
  (task → quest, gate → trial, blocked → defeated…) without touching plan.md,
  the engine or the MCP, and each project earns local achievements (first
  quest, a phase without failures, phase and plan completed). The sections
  are ordered like a game menu and a new home, **🏰 Adventure**, shows the task
  tree under a bar with experience (plan progress), energy (quota, when known),
  coins (cost) and who is working now; your agents appear as a character or a
  party. Click a task to *equip* it: agent, model and weight are written under
  the task in plan.md. `Ctrl+1…` still open the same sections.

![Run view](capturas/en/run.png)

**Run** fields: deadline (`HH:MM`), max iterations (0 = automatic: pending
tasks + 30 %), parent branch (where the run starts) and work branch (where it
integrates; leave it equal to the parent to integrate at the end), task agent
and model, reviewer and model, dual review, manual review, budget and cost per
iteration. **Start** launches; **Stop** stops cleanly (half-done work goes to
a named stash). The cockpit shows the status, phase progress, current task and
attempt, the pipeline Agent → Gate → Reviewer → Commit and a timeline.

## 4. Writing a good plan.md

### Simple plan (recommended for small projects)

```markdown
# Plan

## FASE 1 — Base
- [ ] Create the project skeleton
  criterio: package.json and src/main.ts exist; `npm test` runs one test.
- [ ] Login screen
  criterio: the login form validates email and password; tests of both
  errors. What is not specified is NOT a reason to reject.
```

Tasks run in file order. Rules for a good task:

- **Size**: one change a reviewer can judge in one diff (hours, not days).
- **A verifiable criterion** names what must exist or happen and how it is
  tested. Good: «`/login` returns 401 with a wrong password; test in
  tests/test_auth.py». Bad: «login works well», «improve the code».
- End criteria with «What is not specified is NOT a reason to reject»
  (`Lo no especificado NO es motivo de rechazo`): reviewers then do not block
  over edge cases you never asked for.
- The first tasks must create what the gate checks need (`package.json`,
  `Cargo.toml`…); `instalar_proyecto` warns when they do not.
- `- [M] Task` is for a person; the loop skips it and lists it at the end.
- A `### Verificación manual` list inside a phase is what you test by hand.

### Advanced plan (big projects; adopt it bit by bit)

All keys go indented under the task, like `criterio:`; you can mix simple and
advanced tasks. A big example with three levels:

```markdown
# Plan

## FASE 1 — Base
- [ ] Project skeleton
  id: base
  peso: ligero
  criterio: package.json and src/main.ts exist; `npm test` runs one test.

## FASE 2 — Features | depende: FASE 1 | pausa
- [ ] Login API
  id: api
  agente: codex
  modelo: gpt-5
  gate: node
  criterio: POST /login returns 200/401; tests in tests/login.test.ts.
- [ ] Login screen
  id: pantalla
  peso: normal
  criterio: the form validates email and password; two tests.

## FASE 3 — Together
- [ ] Remember the session
  id: sesion
  depende: api, pantalla
  peso: pesado
  revisor: claude
  gate+: npm run e2e
  criterio: reloading keeps the user logged in; e2e test. Lo no especificado
  NO es motivo de rechazo.
```

Levels (floors): `base` is level 0, `api` and `pantalla` level 1 (they only
need FASE 1), `sesion` level 2 (it waits for both). `python -m dedalo.plan
check plan.md`, the MCP `validar_plan`/`ensayo`/`grafo` and the Map → Task graph show
them before you press Start.

![Task graph](capturas/en/arbol.png)

With any `depende` in the plan the loop picks the first **ready** task by
level; a task waiting for a blocked one is logged as waiting. Without
`depende` everything runs in file order, as in the simple plan.

| Key (under the task) | Meaning | Default | Example |
|---|---|---|---|
| `criterio:` | What must be true for the task to count as done; the judge checks it. | none (then tests/mapeo are the contract) | `criterio: /login returns 401 on a bad password` |
| `id:` | Name other tasks use in `depende:`. | a slug of the title | `id: api` |
| `depende:` | Starts only when these tasks (or phases) are `[x]`. | none: file order | `depende: api, pantalla` |
| `agente:` | CLI for this task. | the project's agent | `agente: codex` |
| `modelo:` | Model for this task. | the agent's model | `modelo: anthropic/sonnet` |
| `modelo_escalado` (launch option) | When a task's first attempt fails, its retries use this model (same agent CLI); the next task starts again with the normal one. | none | `gpt-6.2-sol` |
| `peso:` | Size of the task; the project maps each weight to an agent/model (`pesos`). | the project's agent | `peso: pesado` |
| `revisor:` / `modelo_revisor:` | Reviewer for this task. | the project's reviewer | `revisor: claude` |
| `gate:` | Run only these checks (the judge always runs). | all checks | `gate: rust, i18n` |
| `gate+:` | Extra command after the checks. | none | `gate+: npm run e2e` |
| `responsable:` | GitHub user who does the task (group work). | nobody (free) | `responsable: ana` |
| `issue:` | GitHub issue the task closes; assigned when the task is reserved. | none | `issue: 12` |
| `zona:` | Area of the repo the task works in (parallel mode): tasks of one zone never run at once; files outside it are flagged. | none | `zona: src/api` |

| In a phase header (`## …`) | Meaning | Example |
|---|---|---|
| `\| depende: FASE 1` | The whole phase waits for that phase. | `## FASE 2 — API \| depende: FASE 1` |
| `\| pausa` | Stop after this phase so you can test it; `continuar_fase` goes on. | `## FASE 2 \| pausa` |
| `\| gate: …` / `\| gate+: …` | Gate selection for every task of the phase. | `## FASE 3 \| gate+: npm run e2e` |

| Marker | Meaning |
|---|---|
| `- [ ]` / `- [x]` / `- [B]` | pending / done / blocked (with a lesson) |
| `- [M]` | for a person: the loop skips it and lists it at the end |
| `- [PARAR] text` | stop here; it becomes `- [PARADO]` so the next launch goes on |
| `### Verificación manual` | list of what to test by hand in that phase (shown at the pause) |

Launch options that change how tasks run (Run panel or `configurar_lanzamiento`):
`respaldo` (fallback chain when an agent runs out of quota), `reanudar_tras_cuota`
(wait for the quota and go on), `revision_cruzada` (the reviewer comes from another
company), `pesos` (what each weight means), `pausa_por_fase`, `propuestas_con_aprobacion`,
`trabajo_aislado` and `aislar`.

## 5. Gates and templates

The gate is the set of checks in `.dedalo/scripts/gate_checks/` (`NN_name.py`
or `.sh`), run in number order; every change must pass all of them. Templates
add checks per stack: node, python, rust, go, tauri, web, java, kotlin,
csharp, cpp, dart, php, ruby, swift, shell, generic and the optional **e2e**
(`E2E_CMD`, or Playwright when configured). `98_criterio` is the judge.

- **Run it by hand**: `.dedalo/estado/gate` (the same gate the loop runs);
  `--solo 03` runs one check. `bash .dedalo/scripts/gate.sh` delegates to it.
- **Your own check**: add `gate_checks/50_mine.py` with
  `def run(env): ...; return 0` (use `env.ok/env.fail/env.aviso`).
- The first run asks you to **trust** the gate (it runs code from the repo);
  it asks again when the checks change.

## 6. Running, following, stopping and resuming

- **Start** runs the baseline gate first; if it fails, the reason (which
  check) is shown and nothing starts.
- Each task: agent → gate → judge → reviewer → commit → mark `[x]`. Two
  failed attempts mark it `[B]`; its work is kept in `dedalo/bloqueadas/…`.
- **Manual review**: the loop pauses before each commit; approve or reject in
  the GUI (or `resolver_revision`). A reviewer's **high risk** also waits for
  you.
- **Stop** leaves the repo clean. **Relaunching** continues the interrupted
  run instead of redoing tasks.
- **Quota**: with «resume after quota» it waits for the reset; with a
  fallback chain it goes on with the next agent at once.
- **Costs**: an estimate (attempts × cost per iteration) unless the CLI
  reports tokens; set a budget before leaving it unattended.
- **Changes by delta** (Plan → «Δ Changes…», `python -m dedalo.cambios`, MCP `cambios`):
  for a project that already exists. `ESPEC.md` holds the living specification, one
  `### Requisito: <name>` per requirement. A change is `cambios/<id>/cambio.md` with why, what
  it ADDS, MODIFIES (whole new text) and REMOVES, and its tasks; you never document the
  whole app first. *Validate* checks the names against `ESPEC.md`; *Apply* adds its tasks as a
  phase `## CAMBIO <id> — … | cambio: <id>` (its agents get the delta in their prompt); when
  they are all done the run merges the delta into `ESPEC.md` and moves the change to
  `cambios/archivo/`.
- **Hidden test scenarios** (Run → «🔒 Hidden test scenarios…», expert mode): acceptance
  scripts you write (`*.sh`/`*.py`, exit 0 = passes) in `.dedalo/escenarios/` of your folder.
  Agents never see them (not in the repo, the copy, the prompt or the map; protected path;
  absent from the isolated sandbox) and the gate only tells them how many failed, so they
  cannot shape the code to them. `# tarea: login` in the first lines ties one to a task (its
  `id:` or words of its title), `# fase: FASE 2` to a phase, and an untagged one is
  acceptance of the whole project, run on the final gate. None runs on the baseline. The
  full output is in `.dedalo/estado/escenarios_ultimo.log`, for you. Write them yourself:
  if an agent writes them they are no longer hidden from agents.
- **Without a screen** (servers, CI): `dedalo run <project|folder>` runs the loop in the
  terminal with the project's launch settings (`--agente`, `--revisor`, `--iteraciones`,
  `--hasta ""`, `--max-agentes`, `--confiar-gate` override them) and exits with the
  engine's code; `dedalo estado` prints the task counts and the last log lines, and
  `dedalo gate` runs the gate. The downloaded binary accepts the same commands. Example
  GitHub Actions step (the agent CLI must be installed and logged in, e.g. with an API key
  secret):

  ```yaml
  - run: pip install "dedalo @ git+https://github.com/BenReynor/dedalo@v3.0.0" && dedalo run . --agente claude --revisor codex --hasta "" --confiar-gate
    env:
      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
      OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
  ```
- **Group work on GitHub** (optional): only `plan.md`, `lecciones.md` and `CONTEXTO.md` travel in the repo; gates, state, logs and accounts stay in your local `.dedalo/`. Run `python -m dedalo.grupo preparar` once in your clone: lessons merge by adding both sides, and `plan.md` merges task by task (no task is lost, a `[x]` wins over an untouched task). **Who does what**: `responsable: ana` under a task gives it to a GitHub user; with your user in Run → «GitHub user», Dédalo skips other people's tasks and, before starting a free one, pulls, writes `responsable:` for you, commits and pushes to `main` (a rejected push means someone was first: it looks again). With `issue: 12` it also assigns that issue on GitHub (`gh`). A task starts only when its dependencies are done in `main`, whoever did them. This mode pushes reservations, so it is GUI-only. **PR mode** (Run, GUI only): when a task passes the gate here, its branch is pushed and a pull request is opened with `gh`; if the repo has CI, Dédalo waits for it before marking the task done. A red CI goes back to the agent as feedback for another attempt; a CI that never ends blocks the task and leaves the PR open.
- **Parallel agents** (⚠ experimental; Run → «Agents at once», `max_agentes`): ready tasks of a graph plan run at once, each in its own copy. Logs colour each lane, the cockpit shows «N lanes active», the task list adds floor, depends-on and lane. `zona: src/api` keeps tasks of one zone apart and flags files outside it in the change log (`registro_cambios`).
- **Isolated mode** (`aislar`, Run panel «Isolate agents and gate»): agents and gate run in a sandbox (bubblewrap on Linux, Podman/Docker with an image) that only sees the repo copy, with the network closed except the model provider and package registries. See [SEGURIDAD.md](SEGURIDAD.md).
- **Your folder stays free** (`trabajo_aislado`, on for new projects): the loop works in its own copy in `~/.cache/dedalo/copias/` (a git worktree, outside your repo so linters and test runners in your folder never see it, that borrows `node_modules`, `.venv` and `target` from your folder), so you can open, test and edit your folder while it runs. At the end it integrates into your work branch; if your folder has uncommitted changes it leaves the work on `dedalo/<run>` for `integrar_run`.
- **Undo a run**: `deshacer_run` (MCP) previews and then moves the branch back,
  keeping everything in a backup branch.

## 7. Agents and models

- Choose the task agent and the reviewer in Run. «Cross review» picks a
  reviewer from another company (Claude ↔ Codex).
- **Weights** map `peso:` to an agent/model per project (`pesos`).
- **Fallback chain** (`respaldo`): when the task agent runs out of quota the
  run continues with the next one, which is told where the previous agent's
  partial work is.
- Agents get no secret-looking variables and cannot change CI or Dédalo's
  scripts; repo content is treated as data, not orders (see
  [SEGURIDAD.md](SEGURIDAD.md)).

### When an agent CLI changes

`estado_agentes` (and `instalar_proyecto`) show the version of each CLI. If a
new version stops being understood (quota not detected, «no verdict», no
tokens), compare its new message with the recorded ones in
`tests/fixtures/agentes/`: add the new output there, adjust the pattern in
`dedalo/loop_agentes.py` (quota, session) or `dedalo/codex_cli.py` (Codex
events) and run `pytest tests/test_contrato_agentes.py`.

## 8. MCP: driving Dédalo from another agent

Dédalo is also an MCP server (install the `mcp` extra: `pip install -e
".[mcp]"`). Register it in your client with the **absolute path** of Dédalo's
venv Python, e.g. for Claude Code:
`claude mcp add dedalo -- /path/to/dedalo/.venv/bin/python -m dedalo.mcp_server`
(opencode and Claude Desktop examples are in the README). Low-token flow: `resumen_proyecto`
→ `validar_plan` → `configurar_lanzamiento` → `iniciar_loop` →
`esperar_evento` → `cola_log` only when needed. `instalar_skills` copies four
short skills with this guidance. Ask the client to explain Dédalo and it reads
the guide with `guia`; for an existing project it can propose changes by delta
with `cambios`. Every tool is listed in [MCP.md](MCP.md).

## 9. Notifications

Security → Notifications: Telegram (bot token + chat id), Discord (webhook
URL) or WhatsApp. Choose the events (start, blocked task, plan grew, end,
quota, error) and press Test. Tokens are stored with user-only permissions
and never written to logs.

### Remote control (Telegram)

Off by default. In Security → Notifications → Telegram tick «Remote control»
and list the Telegram user ids allowed to give orders. From that chat:
`/estado [project]`, `/pausar <project>` (stops after the current task),
`/continuar <project>`, `/detener <project>`, `/aprobar <project>`,
`/rechazar <project> [reason]`. Stop and approve ask for `/si <code>`. Any
other chat, user or text is ignored; a message never reaches an agent. It
runs with the app, or alone with `python -m dedalo.remoto`. Discord control
is planned.

## 10. Common problems

| Problem | Cause | Solution |
|---|---|---|
| «baseline failed» | A check is red before any task | `estado_loop` → `baseline.checks`, or Logs; run `.dedalo/estado/gate --solo <n>` and fix it. A brand-new project tolerates red checks until they pass once. |
| Tasks redone after a stop | Old Dédalo version | Current versions resume the interrupted run (`RETOMANDO desde …`). |
| Quota exhausted | The provider's limit | Turn on «resume after quota» or a fallback chain; waits grow if the quota is still out. |
| Gate passes by hand, fails in the loop | Different PATH or `.py` checks | Use `.dedalo/estado/gate`; Dédalo reuses the PATH of the last green baseline. |
| Git conflict when integrating | Your branch moved meanwhile | The run stays on `dedalo/<run>`; `integrar_run` says when it cannot fast-forward; merge by hand. |
| Agent not installed or no session | CLI missing or logged out | Log in (§2); the loop stops instead of blocking tasks. |
| Killed for lack of memory | Heavy builds | With little RAM Dédalo limits Rust builds on its own (`CARGO_BUILD_JOBS` ≈ 1 per 3 GB; your own value wins). The MCP relaunches once with lighter builds; close heavy programs. |
| Reviewer rejects edge cases | Criterion too loose | Add «Lo no especificado NO es motivo de rechazo», or leave a `pista_tarea`. |
| A task never starts («ESPERANDO: «x» espera a «y» (bloqueada o manual)») | It depends on a blocked or `[M]` task | Fix or unblock `y` (`pista_tarea`, then set it back to `- [ ]`), or remove the dependency. |
| «RESPALDO: … sin cuota; sigue con …» | The fallback chain took over | Normal: the next agent goes on with the partial work. Check `respaldo` if you did not expect it. |
| «ABORTADO: plan inválido: ciclo de dependencias: a → b → a» | Two tasks wait for each other | Remove one `depende`; `python -m dedalo.plan check plan.md` shows the whole cycle. |
| Shortcuts on Wayland / Windows | Platform limits | `Ctrl+N` shortcuts need the window focused; Windows support is partial. |
| The loop froze overnight | The computer went to sleep | While it runs, Dédalo blocks system sleep (`systemd-inhibit`, `caffeinate` or Windows); the screen still turns off. `DEDALO_DESPIERTO=0` disables it. Closing a laptop lid still suspends it. |
| "poco espacio en disco" (low disk space) | Less than 2 GB free | Checked before the baseline and before each task, so no work is lost. The message names the big build caches (e.g. `target/debug/incremental`) you can delete. `DEDALO_MIN_DISCO_GB` changes the minimum (0 disables it). |
| A blocked task goes back to `- [ ]` by itself ("REINTENTO: …") | It was blocked in this run | When the pending tasks are done, each task blocked in the run is retried **once**, with the block reason and its work branch as a hint. Not retried if it touched protected files. `REINTENTAR_BLOQUEADAS=0` turns it off. |
| "AVISO: … pide «workflow», que el agente no puede cambiar" | The criterion asks for a protected file (`.github/workflows/`, Dédalo's scripts or your `protegidos` list) | That task cannot pass: do it by hand, drop it from the criterion or mark it `[M]`. `validar_plan` shows these warnings before launching. |

## 11. Glossary

- **Baseline**: the gate run before the first task.
- **Blocked** `[B]`: a task that failed twice; its work is kept.
- **Criterion**: the acceptance condition of a task.
- **Fallback chain**: agents tried in order when one runs out of quota.
- **Gate**: the project's checks.
- **Judge**: the model that verifies the criterion.
- **Level** (piso): the depth of a task in the dependency graph.
- **Pilot**: an agent that drives Dédalo through MCP.
- **Reviewer**: the model that reviews the diff.
- **Run**: one launch of the loop.
- **Weight** (peso): ligero / normal / pesado, mapped to an agent/model.
