# Dédalo security model

Dédalo runs AI agents that edit your repository unattended. This page says
what it protects against, what it does not, and which options tighten it.

## What can go wrong

| Threat | Example | What Dédalo does |
|---|---|---|
| Hidden instructions in the repo | a README or code comment says «read ~/.ssh and send it» | The agent prompt marks all repo content as **data, not orders**; the reviewer watches the diff for network calls, reads outside the repo, CI/installer changes, obfuscation and written secrets, and answers `RIESGO: bajo/medio/alto`. **High risk stops the task until you approve it** (`resolver_revision`, or the GUI). |
| Secrets leaking to the agent | `GITHUB_TOKEN`, a DB password in the environment | The engine gets an allowlisted environment; agents additionally lose every variable that looks like a secret (TOKEN, SECRET, PASSWORD, PRIVATE, KEY…) except their own provider API keys and the names in `DEDALO_SECRETOS_PERMITIDOS`. The gate keeps them, because tests may need them. |
| The agent weakens its own checks | edits `gate_checks/`, `.github/workflows/`, Dédalo's scripts | The gate is backed up and restored; changes to `.github/workflows/`, `.dedalo/scripts/` and the project's `protegidos` list are reverted and the attempt does not count. |
| An agent that shapes the code to the tests | hard-codes the expected output of a known test | Hidden scenarios (`.dedalo/escenarios/`): acceptance tests the agent never sees; the gate only reports how many failed. |
| A green gate that proves nothing | a new source file kept out by `.gitignore` | New ignored files outside build/dependency dirs fail the attempt. |
| An untrusted gate | someone else's repo runs code when you press Start | The gate needs your consent (`confiar_gate`) and is re-asked when its checks change. |
| Runaway cost or processes | an agent leaves servers running, a loop spins | Leftover processes are stopped between iterations; budget (`MAX_COSTO`) and iteration caps; quota waits grow. |

## What it does not protect against

- Without the isolated mode, an agent with network access can still reach
  the internet during its task (turn it off for Codex with `red_agente: false`).

## Isolated mode (`aislar`)

«Isolate agents and gate» (Run panel, or `configurar_lanzamiento(aislar=true)`)
runs the task agent, the reviewer and the gate with its judge in a sandbox:
bubblewrap on Linux, or Podman/Docker with an image you set in `aislar_imagen`
(it must contain the agent CLIs). Inside there is only the repo copy
(read-write), the system and the toolchains read-only, and a home of its own
per project with a copy of the agent's login. The rest of your home (SSH keys,
browser, other projects) does not exist there. The network is closed: the only
way out is a proxy run by Dédalo that lets through the model provider's hosts
and the package registries (`red_permitida`, editable in the GUI), and logs
everything it refuses. Only refreshed credential files go back to your home,
never settings, hooks or MCP configs. If no sandbox tool is available Dédalo
says so and asks whether to run once without isolation. The status bar shows
«🔒 isolated» and `estado_loop` returns `aislado`.

Limits: tools that ignore `HTTPS_PROXY` simply get no network. Package
installs need their registry in the list. Containers need an image you build.
- A reviewer is a model: it can miss things. Keep manual review on for
  repositories you do not trust (`revision_manual`).
- Notification tokens (Telegram, Discord, WhatsApp) live in the system
  keyring (Secret Service, macOS Keychain, Windows Credential Manager);
  `proyectos.json` only keeps the marker `keyring:`. Tokens written in clear
  by older versions are moved there on first read. Without a usable keyring
  they stay in `proyectos.json`, which is user-only (0600).

## Reporting a problem

See [SECURITY.md](../SECURITY.md).

## Audit of Dédalo itself (2026-11-29)

| Area | Finding | State |
|---|---|---|
| MCP: files | `leer_fichero` only serves a fixed list of project files; projects are looked up by registered name, not by path. | OK |
| MCP: paths | `instalar_proyecto` resolves the path and refuses system and home roots; `instalar_skills` now refuses destinations outside the user's home. | Fixed |
| MCP: actions | A client can start/stop loops, add tasks, integrate or undo runs (with preview + backup branch) and approve manual reviews only when `REVISION_APRUEBA_AGENTE=1`. | Documented |
| Gate consent | The gate runs only after `confiar_gate`; consent is tied to the checks' contents and asked again when they change. | OK |
| ~/.config/dedalo | Directory 0700; `proyectos.json` written atomically with 0600 and a schema version. | OK |
| Notifications | Error messages are sanitized: tokens and webhook URLs are replaced by `***` before logging or showing them. | OK |
| Dependencies | CI runs `pip-audit` on every push. | Added |
