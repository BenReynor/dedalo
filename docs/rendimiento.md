# Performance notes (Dédalo 3)

Measured before optimizing. Every iteration now writes two measurement lines
to `metrics.jsonl` (readers of agent calls skip them): `"tipo": "prompt"`
(approximate tokens of the task prompt and of its lessons/context parts) and
`"tipo": "gate"` (seconds of each check). `resumen_metricas` shows the
slowest checks (`checks_lentos`) and the average prompt size (`prompts`).

## What was measured (ARGUS, 2026-11-29)

| Input of every task prompt | Size | ≈ tokens |
|---|---|---|
| `lecciones.md` (pasted whole) | 54 100 chars | 13 500 |
| `CONTEXTO.md` | 9 400 chars | 2 300 |
| `mapeo.txt` | 38 600 chars | not pasted (the prompt names the file) |

The lessons were the biggest avoidable cost: about 13 500 tokens on every
attempt of every task, most of them about unrelated past tasks.

## What was changed

- **Lessons in the prompt are bounded** (8 000 chars ≈ 2 000 tokens): the
  hand-written head, then the entries that share words with the task and its
  criterion, then the newest; a line says how many were left out. On ARGUS
  that is ≈ 11 500 tokens less per attempt.
- **lecciones.md is archived** past 40 000 chars: the oldest automatic entries
  move to `.dedalo/estado/archivo/lecciones-<date>.md`, the head and the
  newest 25 stay. Old lessons are archived, not summarized by a model: no
  extra agent call, and nothing is lost.
- **CONTEXTO.md is capped** at 12 000 chars in the prompt, with a notice.

## Optimizations applied and their effect

| Optimization | Before | After |
|---|---|---|
| Lessons bounded in the prompt (ARGUS) | ≈ 13 500 tokens per attempt | ≈ 2 000 tokens per attempt |
| Agent's long text out of progreso.log | agent prose in the log the GUI repaints and parsers scan | one DETALLE line per attempt |
| MCP read tools short by default | 50 incidents / 60 log lines / 25 iterations | 10 / 30 / 5, more on request |

Regression tests: `test_lecciones_acotadas_en_el_prompt_y_archivado`,
`test_el_texto_del_agente_va_a_su_fichero_y_no_al_log`,
`test_respuestas_cortas_por_defecto`.

## Not changed (the measurements do not justify it yet)

- Gate check times: now recorded per check; decide timeouts or caching once
  a few real runs have data (`checks_lentos`).
- Only the relevant part of `mapeo.txt`: the map is not pasted, so there is
  nothing to cut yet.
- GUI with huge logs: the Logs view already reads only the tail
  (`TAIL_LOG_BYTES`) and the agent's long text now lives in per-iteration
  files.
