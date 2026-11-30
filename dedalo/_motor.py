"""Lazy reference to the running engine module (dedalo.loop).

Modules split out of loop.py call its helpers as `_m.<name>` at call time,
so tests that monkeypatch `dedalo.loop.<name>` keep working. When the engine
runs as `python -m dedalo.loop` it is `__main__`, not `dedalo.loop`:
importing `dedalo.loop` again would load a second copy (and a circular
import), so that module is used instead."""

import sys


class _Motor:
    def _modulo(self):
        principal = sys.modules.get("__main__")
        espec = getattr(principal, "__spec__", None)
        if espec is not None and espec.name == "dedalo.loop":
            return principal
        modulo = sys.modules.get("dedalo.loop")
        if modulo is None:
            from . import loop as modulo
        return modulo

    def __getattr__(self, nombre):
        return getattr(self._modulo(), nombre)


motor = _Motor()
