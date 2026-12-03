# Guide: from an idea to a project built with Dédalo

Read this guide end to end the first time. The manual (F1) is the reference
for every button and key; this explains **how to work**.

## 1. The idea in one sentence

Dédalo does not trust the AI to say «done». You write **what** you want and
**how it is checked**; agents do it task by task, and only what passes the
tests, the judge and the reviewer is committed. It is what is now called
*spec-driven development*: the specification, not the prompt, drives the work
and also defines when it is finished.

## 2. Before the plan: write what you want (5 minutes)

Open `CONTEXTO.md` and write, in a few lines:

- **Who it is for and what for.**
- **What it is NOT** (what you do not want it to do).
- **Technology**, if you already know it (Python, Tauri, web…).
- **Rules** that must always hold («texts in Spanish», «no paid dependencies»).

Agents read this file on every task. Keep it short: whatever a test can check
belongs in a gate check rather than in this text.

## 3. Clear up doubts before starting

The best results come when doubts are settled **before** the agent writes
code. Ask your agent (through the MCP or in a normal session) to read your
idea and ask you questions: what happens if the user makes a mistake, what
data is stored, which screen comes first. Write the answers in `CONTEXTO.md`
or in the criteria.

## 4. The plan: small tasks with their check

Start with the **simple plan**:

```markdown
## FASE 1 — Base
- [ ] Create the project skeleton
  criterio: package.json and src/main.ts exist; `npm test` runs one test.
- [ ] Login screen
  criterio: the form validates email and password; tests of both errors.
  Lo no especificado NO es motivo de rechazo.
```

Rules that work:

- **One task = one change a reviewer can judge at a glance** (hours, not days).
- **The criterion says what must exist and how it is checked.** Good:
  «`/login` returns 401 on a bad password; test in tests/test_auth.py». Bad:
  «login works well».
- **End criteria with «Lo no especificado NO es motivo de rechazo»** so the
  reviewer does not block over cases you never asked for.
- **The first tasks create what the gate needs** (package.json, Cargo.toml,
  the tests folder).
- **Split into phases** and add `| pausa` to those you want to test by hand.

**Does the project already exist?** No need to document all of it: write in
`ESPEC.md` only the requirements you will touch and ask for the change as a
**delta** (Plan → «Δ Changes…»): what is added, modified and removed, with its
tasks. When it is done, the delta is merged into `ESPEC.md` by itself.

As the project grows, move bit by bit to the **advanced plan**:

- `depende: a, b`: the task waits for those. **Without `depende:` everything
  runs in order, one task after another**; with it, tasks that do not depend on
  each other can run **at the same time** (several agents) and branches meet
  where a task needs two.
- `peso: ligero | normal | pesado`: how hard it is. In the launch, `pesos` says
  which agent and model does each weight (e.g. light → a cheap model, heavy →
  the strongest): easy tasks cost less and hard ones start with the good model.
- `agente:`, `modelo:`, `revisor:`, `gate:`, `zona:`: for one task.

No need to type it by hand: **double-click a task** (in the Map graph or on a
Plan card) to open its editor. See the result in **Map → Task graph** and check
it with `python -m dedalo.plan check plan.md`.

## 5. The gate: what decides whether something is done

The gate is the project's tests and lint plus the judge that reads your
criterion. When you install a project, Dédalo adds templates for its stack.
What matters:

- The first time it asks you to **trust the gate** (it runs code from the repo).
- You can run it by hand: `.dedalo/estado/gate` (or `--solo 03` for one check).
- **If something must always hold, make it a check**: more reliable than
  asking the agent in words.
- **Hidden scenarios**: your own tests the agent never sees (`.dedalo/escenarios/`,
  with `# tarea:` or `# fase:`). It only learns how many failed, so it cannot
  cheat by shaping the code to the tests: it has to really comply.

## 6. Launch and let it work

1. Pick the agent (claude, codex or opencode) and the reviewer, ideally from a
   **different company** than the agent (cross review).
2. Set a deadline or a budget if you want.
3. Press **Start**. The first run checks the empty gate (baseline) to know the
   starting point.

While it runs you can keep using your folder: the loop works in its own copy.

**If the quota runs out**, you choose in Run what happens:

- **«Wait for the quota and go on alone»**: it sleeps until the provider's
  reset time and goes on.
- **«If it runs out, go on with: [agent]»**: it goes on at once with another
  agent (e.g. from Codex to Claude), which gets the half-done work.
- With neither, it stops and you relaunch it.

If a task resists, `modelo_escalado` makes its retries use a stronger model.

## 7. Review what it did

- **Run** shows the current task and the result of each step.
- **Map → Task graph** shows progress live: the task in progress pulses, the
  arrows already walked turn green and, on hover, you see its phase, what it
  needs, what it unlocks and which agent and model will run it.
- **Logs** has the details; **Incidents**, why something failed.
- Each task is **a commit on its own branch**: review it as you would a
  colleague's work.
- When a phase with a pause ends, **test it by hand** before going on.

## 8. When something goes wrong

| You see | What to do |
|---|---|
| A blocked `[B]` task | Read its lesson in `lecciones.md`; split the task or sharpen the criterion, leave a hint (`pista_tarea`) and set it back to `- [ ]`. |
| «baseline failed» | A check was already red before starting: fix it, or run it with `--solo` to see why. |
| The reviewer rejects details | Add «Lo no especificado NO es motivo de rechazo» (the task editor has a button) or make the criterion concrete. |
| A hard task fails with the normal model | Give it `peso: pesado` or a stronger `modelo:`, or turn on `modelo_escalado`. |
| The same errors repeat | Turn it into a gate check; lessons help, checks enforce. |

## 9. Habits that make good projects

- **Verifying is the job**: generating code is easy now; the value is knowing
  it is right. Invest in criteria and tests.
- **Fresh context on every task**: Dédalo starts each task with the plan, the
  lessons and the map, not with a long conversation. That is why small tasks
  work better.
- **The plan is a living document**: add, split or reorder tasks as you learn;
  Dédalo respects your changes.
- **Start simple**: simple plan, one agent, cross review. Expert mode
  (Settings) brings parallel agents, isolation and group work for when you
  need them.

## 10. Using Dédalo from another agent (MCP)

If you work with Claude Code or another MCP client, it can drive Dédalo for
you: `resumen_proyecto` for the state, `validar_plan` and `ensayo` before
launching, `iniciar_loop`, `esperar_evento` while it runs and
`continuar_fase` after a pause. Ask it «explain the Dédalo guide» and it will
read it with the `guia` tool.
