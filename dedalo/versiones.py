"""Notice of a newer Dédalo release (at most once a day, opt-out).

Only an anonymous GET of the public «latest release» of the project is made,
with a generic User-Agent: no data about the user or their projects is sent.
Any network error is silent.
"""

import json
import os
import re
import time
import urllib.request
from collections.abc import Callable
from typing import Any

from . import __version__
from . import configuracion as cfg

URL = "https://api.github.com/repos/BenReynor/dedalo/releases/latest"
UN_DIA = 24 * 3600


def _ruta_cache() -> str:
    return os.path.join(cfg.CONFIG_DIR, "ultima_version.json")


def _num(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version or "")[:3]) or (0,)


def _pedir(url: str = URL, timeout: int = 5) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "dedalo",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed https URL
        datos: dict[str, Any] = json.loads(r.read().decode("utf-8"))
        return datos


def comprobar(actual: str = __version__, pedir: Callable[[], dict[str, Any]] = _pedir,
              ahora: float | None = None, activo: bool = True) -> dict[str, str] | None:
    """{"version", "notas", "url"} when a newer release exists, else None.

    Checks the network at most once a day (cached in the config dir).
    """
    if not activo:
        return None
    ahora = time.time() if ahora is None else ahora
    ruta = _ruta_cache()
    cache: dict[str, Any] = {}
    try:
        with open(ruta, encoding="utf-8") as f:
            cache = dict(json.load(f))
    except (OSError, ValueError):
        cache = {}
    if not cache or ahora - float(cache.get("ts", 0)) >= UN_DIA:
        try:
            datos = pedir()
            cache = {"ts": ahora, "version": str(datos.get("tag_name") or "").lstrip("v"),
                     "notas": str(datos.get("body") or "")[:2000],
                     "url": str(datos.get("html_url") or "")}
        except Exception:  # noqa: BLE001 - offline or API change: never bother the user
            cache = {"ts": ahora, **{k: cache.get(k, "") for k in ("version", "notas", "url")}}
        try:
            os.makedirs(os.path.dirname(ruta), exist_ok=True)
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False)
        except OSError:
            pass
    if cache.get("version") and _num(cache["version"]) > _num(actual):
        return {"version": cache["version"], "notas": cache.get("notas", ""),
                "url": cache.get("url", "")}
    return None
