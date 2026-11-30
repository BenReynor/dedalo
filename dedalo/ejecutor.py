"""Task executor interface: what the coordinator gets back from one task.

The executor (`loop.ejecutar_tarea`: agent → gate → judge → reviewer, with
retries) works on an EstadoTarea; this module turns that into a structured
result the coordinator (in a row or in lanes) can act on.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

Estado = Literal["hecha", "bloqueada", "abortada"]
Ejecutor = Callable[[Any, Any], "int | None"]


@dataclass
class ResultadoTarea:
    tarea: str
    estado: Estado
    coste: str = "0.00"
    motivo: str = ""
    informe: str = ""
    rc: int | None = None
    archivos: list[str] = field(default_factory=list)


def resultado(st: Any, rc: int | None, motivo: dict[str, Any] | None = None) -> ResultadoTarea:
    """Structured result of a task from its state after the executor ran."""
    if rc is not None:
        estado: Estado = "abortada"
    elif getattr(st, "hecho", 0) == 1:
        estado = "hecha"
    else:
        estado = "bloqueada"
    motivo_txt = str((motivo or {}).get("motivo") or "") if estado != "hecha" else ""
    fallos = list(getattr(st, "fallos_gate", None) or [])
    return ResultadoTarea(
        tarea=str(getattr(st, "tarea", "")), estado=estado,
        coste=str(getattr(st, "costo_iter", "0.00") or "0.00"), motivo=motivo_txt,
        informe="; ".join(str(f) for f in fallos)[:600], rc=rc,
        archivos=sorted(str(n) for n in (getattr(st, "nuevos", None) or [])))


def ejecutar(cfg: Any, st: Any, ejecutor: Ejecutor | None = None) -> ResultadoTarea:
    """Runs one task with `ejecutor` (default: the engine's) and returns its result."""
    if ejecutor is None:
        from .loop_ejecutor import ejecutar_tarea
        ejecutor = ejecutar_tarea
    rc = ejecutor(cfg, st)
    return resultado(st, rc, getattr(cfg, "ultimo_motivo", None))
