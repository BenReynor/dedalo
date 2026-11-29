# Contribuir a Dédalo

[English](CONTRIBUTING.md) · **Español**

Gracias por ayudar. Dédalo está hecho para quien programa solo o en grupos
pequeños con agentes de IA, así que la regla es: cambios pequeños y probados
que lo mantengan fácil de usar.

## Reportar un fallo o proponer una mejora

Usa las plantillas de issue (**Reportar un fallo** / **Proponer una mejora**).
Cuenta qué hiciste, qué esperabas y qué pasó, y adjunta las líneas que
importen de `.dedalo/estado/progreso.log` o `incidencias.jsonl`. **Nunca pegues
tokens, claves de API ni el contenido de `~/.config/dedalo/proyectos.json`.**
Los problemas de seguridad van en privado, como dice [SECURITY.md](SECURITY.md).

## Trabajar en el código

```bash
uv venv && uv pip install -e ".[mcp,dev]"
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/ -q   # toda la suite
uvx ruff check dedalo tests                                      # lint
```

- Un cambio por rama y por pull request, con tests: uno que falle sin tu
  cambio y pase con él.
- Mantén los planes compatibles: un `plan.md` que funciona hoy debe seguir
  funcionando.
- El texto que ve el usuario pasa por `t("English text")` con su entrada en
  español en `dedalo/i18n.py`.
- Las opciones que bajan la seguridad (push, sin sandbox, más red) quedan solo
  en la GUI: un cliente MCP nunca debe poder quitarse sus propios límites.
- Los tests nunca tocan el home real: usa `tmp_path`; la suite aísla
  `~/.config/dedalo`, QSettings y las copias de trabajo.

## Usar Dédalo para trabajar en Dédalo

Se puede: añade tareas a un `plan.md` con líneas `criterio:` claras y deja
que el loop las haga. Revisa los diffs como cualquier pull request.
