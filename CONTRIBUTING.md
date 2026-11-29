# Contributing to Dédalo

**English** · [Español](CONTRIBUTING.es.md)

Thanks for helping. Dédalo is made for people who code alone or in small
groups with AI agents, so the bar is: small, tested changes that keep it
simple to use.

## Reporting a bug or proposing an improvement

Use the issue templates (**Bug report** / **Improvement**). Say what you did,
what you expected and what happened, and attach the relevant lines of
`.dedalo/estado/progreso.log` or `incidencias.jsonl`. **Never paste tokens,
API keys or the contents of `~/.config/dedalo/proyectos.json`.** Security
problems go privately, as [SECURITY.md](SECURITY.md) says.

## Working on the code

```bash
uv venv && uv pip install -e ".[mcp,dev]"
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/ -q   # the whole suite
uvx ruff check dedalo tests                                      # lint
```

- One change per branch and pull request, with tests: a test that fails
  without your change and passes with it.
- Keep plans compatible: a `plan.md` that works today must keep working.
- User-visible text goes through `t("English text")` with its Spanish entry
  in `dedalo/i18n.py`.
- Options that lower safety (push, sandbox off, wider network) stay GUI-only:
  an MCP client must never be able to lift its own limits.
- Tests never touch the real home: use `tmp_path`; the suite isolates
  `~/.config/dedalo`, QSettings and the working copies.

## Using Dédalo to work on Dédalo

You can: add tasks to a `plan.md` with clear `criterio:` lines and let the
loop do them. Review the diffs as you would any pull request.
