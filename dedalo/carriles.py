"""Several agents at once (experimental, option `max_agentes` > 1).

Each task in progress works in its own git worktree (a «lane») on its task
branch, with its own slot, port range and, optionally, build dir, so gates do
not step on each other. Only the coordinator writes plan.md, lecciones.md,
mapeo.txt and integrates; this module holds the pieces that do not need the
engine: copies, lane environment, ready tasks, memory check, change reports
and the «under construction» marks for the map.
"""

import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Iterable
from typing import Any

from . import grafo, rutas

PUERTO_BASE = 20000
PUERTOS_POR_CARRIL = 100
MEMORIA_POR_AGENTE_MB = 1500
COMPARTIDOS = ("plan.md", "lecciones.md", "CONTEXTO.md", "mapeo.txt")


def _git(repo: str, *args: str) -> tuple[int, str, str]:
    p = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def dir_carriles(original: str, run: str) -> str:
    """Where the lane copies of a run live (outside the repo, like the copy)."""
    return os.path.join(os.path.dirname(rutas.dir_copia(original)), "carriles", run)


def crear_copia(repo: str, base: str, tid: str, rama: str, desde: str) -> str:
    """git worktree for task `tid` on a new branch `rama` from `desde`."""
    copia = os.path.join(base, tid)
    if os.path.exists(copia):
        borrar_copia(repo, copia)
    os.makedirs(base, exist_ok=True)
    rc, _o, err = _git(repo, "worktree", "add", "-q", "-B", rama, copia, desde)
    if rc != 0:
        raise OSError(f"git worktree add {copia}: {err.strip()[:300]}")
    return copia


def _quitar_solo_lectura(funcion: Callable[[str], object], ruta: str, _exc: object) -> None:
    """rmtree helper: Windows read-only and locked files (git objects…)."""
    try:
        os.chmod(ruta, stat.S_IWRITE)
        funcion(ruta)
    except OSError:
        pass


def borrar_copia(repo: str, copia: str) -> None:
    """Removes a lane copy (also on Windows: long paths, read-only files)."""
    _git(repo, "worktree", "remove", "--force", copia)
    if os.path.exists(copia):
        ruta = copia
        if sys.platform == "win32" and not ruta.startswith("\\\\?\\"):
            ruta = "\\\\?\\" + os.path.abspath(ruta)
        shutil.rmtree(ruta, onerror=_quitar_solo_lectura)
    _git(repo, "worktree", "prune")


def entorno_carril(env: dict[str, str], slot: int, copia: str, compilacion: str = "compartida",
                   original: str = "") -> dict[str, str]:
    """Environment of a lane: its slot, its own port range and build dir."""
    nuevo = dict(env)
    nuevo["DEDALO_SLOT"] = str(slot)
    nuevo["DEDALO_PORT_BASE"] = str(PUERTO_BASE + slot * PUERTOS_POR_CARRIL)
    if compilacion == "propia":
        nuevo["CARGO_TARGET_DIR"] = os.path.join(copia, "target")
    elif original:
        nuevo.setdefault("CARGO_TARGET_DIR", os.path.join(original, "target"))
    return nuevo


def zona_de(texto_plan: str, titulo: str) -> str:
    """`zona:` of a task (empty when it has none)."""
    from .plan import claves_de
    lineas = texto_plan.split("\n")
    for i, linea in enumerate(lineas):
        if linea.startswith("- [ ] ") and linea[6:].strip() == titulo:
            return str(claves_de(lineas, i).get("zona", "")).strip()
    return ""


def listas(texto_plan: str, en_curso: Iterable[str] = (), maximo: int = 1) -> list[str]:
    """Up to `maximo` ready task titles that can start now.

    Ready = pending, every dependency done, not already in progress and not
    in a zone another task in progress is working on. A plan without
    `depende` is a chain (file order), so only one task is ever ready.
    """
    en_curso = set(en_curso)
    if not grafo.con_dependencias(texto_plan):
        if en_curso:
            return []
        siguiente = next((li[6:].strip() for li in texto_plan.splitlines()
                          if li.startswith("- [ ] ")), None)
        return [siguiente] if siguiente else []
    v = grafo.validar(texto_plan)
    if v["errores"]:
        return []
    por_id = {t["id"]: t for t in v["tareas"]}
    zonas = {zona_de(texto_plan, t) for t in en_curso} - {""}
    elegidas: list[str] = []
    for t in sorted(v["tareas"], key=lambda x: (v["pisos"].get(x["id"], 0), x["linea"])):
        if len(elegidas) >= maximo:
            break
        if t["estado"] != "pendiente" or t["titulo"] in en_curso:
            continue
        if not all(por_id[d]["estado"] == "hecha" for d in v["necesita"].get(t["id"], ())):
            continue
        zona = zona_de(texto_plan, t["titulo"])
        if zona and zona in zonas:
            continue
        if zona:
            zonas.add(zona)
        elegidas.append(t["titulo"])
    return elegidas


def memoria_libre_mb(leer: Callable[[], str] | None = None) -> int | None:
    """Available memory in MB (Linux /proc/meminfo, macOS/Windows best effort)."""
    try:
        texto = leer() if leer else open("/proc/meminfo", encoding="utf-8").read()
        for linea in texto.splitlines():
            if linea.startswith("MemAvailable:"):
                return int(linea.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def aviso_memoria(agentes: int, libre_mb: int | None,
                  por_agente: int = MEMORIA_POR_AGENTE_MB) -> tuple[str, int]:
    """("" or a warning, suggested number of agents). Never blocks."""
    if libre_mb is None or agentes <= 1:
        return "", agentes
    caben = max(1, libre_mb // por_agente)
    if caben >= agentes:
        return "", agentes
    return (f"hay {libre_mb} MB libres; {agentes} agentes a la vez necesitan unos "
            f"{agentes * por_agente} MB: se sugieren {caben}"), caben


def archivos_cambiados(copia: str, base: str) -> list[str]:
    """Paths changed in a lane copy against `base` (commits + working tree)."""
    rc, out, _ = _git(copia, "diff", "--name-only", base)
    rc2, sin, _ = _git(copia, "ls-files", "--others", "--exclude-standard")
    nombres = (out if rc == 0 else "").splitlines() + (sin if rc2 == 0 else "").splitlines()
    return sorted({n.strip() for n in nombres if n.strip()})


def dentro_de_zona(ruta: str, zona: str) -> bool:
    """True when `ruta` belongs to `zona` (a path prefix or a glob list)."""
    import fnmatch
    for parte in [z.strip() for z in zona.split(",") if z.strip()]:
        if fnmatch.fnmatch(ruta, parte) or ruta.startswith(parte.rstrip("/") + "/") or ruta == parte:
            return True
    return False


def informe(repo: str, base: str, rama: str, tarea: str, zona: str = "",
            explicacion: str = "") -> dict[str, Any]:
    """Change report of a finished task: files with +/- lines, what it did,
    and the files outside its optional zone."""
    rc, out, _ = _git(repo, "diff", "--numstat", f"{base}...{rama}")
    archivos: list[dict[str, Any]] = []
    for linea in (out if rc == 0 else "").splitlines():
        partes = linea.split("\t")
        if len(partes) == 3:
            mas, menos, ruta = partes
            archivos.append({"ruta": ruta, "mas": int(mas) if mas.isdigit() else 0,
                             "menos": int(menos) if menos.isdigit() else 0})
    fuera = [str(a["ruta"]) for a in archivos if zona and not dentro_de_zona(str(a["ruta"]), zona)]
    if not explicacion:
        explicacion = (f"{len(archivos)} archivo(s): "
                       + ", ".join(str(a["ruta"]) for a in archivos[:8])
                       + (" …" if len(archivos) > 8 else ""))
    return {"tarea": tarea, "rama": rama, "zona": zona, "archivos": archivos,
            "fuera_de_zona": fuera, "explicacion": explicacion}


def solapes(mios: Iterable[str], de_otros: dict[str, list[str]]) -> dict[str, list[str]]:
    """{other task: shared files} between a task's files and other lanes'."""
    mios = set(mios) - set(COMPARTIDOS)
    return {otra: sorted(mios & set(archivos)) for otra, archivos in de_otros.items()
            if mios & set(archivos)}


def mapa_en_obras(texto_mapa: str, en_obras: dict[str, list[str]]) -> str:
    """mapeo.txt with «[en obras por <id>]» after files other lanes change."""
    if not en_obras:
        return texto_mapa
    marcas: dict[str, list[str]] = {}
    for tid, archivos in en_obras.items():
        for ruta in archivos:
            marcas.setdefault(ruta, []).append(tid)
    salida = []
    for linea in texto_mapa.splitlines():
        ruta = linea.strip().split()[0] if linea.strip() else ""
        if ruta in marcas:
            linea += f"  [en obras por {', '.join(marcas[ruta])}]"
        salida.append(linea)
    aviso = ("\n\nARCHIVOS EN OBRAS (otras tareas en curso los están cambiando; no los toques):\n"
             + "\n".join(f"- {r} ({', '.join(t)})" for r, t in sorted(marcas.items())))
    return "\n".join(salida) + aviso


def en_curso_del_log(run: str) -> list[dict[str, Any]]:
    """[{carril, iteracion, tarea, rama}] being worked on, from the text of the
    latest run in progreso.log (one entry in a row, one per open lane)."""
    import re
    if re.search(r"== DEDALO FINALIZADO|ABORTADO:", run[-3000:]):
        return []
    todas = list(re.finditer(
        r"== Iteración (\d+): (.*?) \(rama ([^)]*)\)( \[carril (\d+)\])?", run))
    if not todas:
        return []
    if not todas[-1].group(5):
        m = todas[-1]
        return [{"carril": 1, "iteracion": int(m.group(1)), "tarea": m.group(2),
                 "rama": m.group(3)}]
    abiertas = []
    for m in todas:
        if not m.group(5):
            continue
        cola = run[m.end():]
        cerrada = (f"{m.group(3)} -> " in cola
                   or f"BLOQUEADA [carril {m.group(5)}]: {m.group(2)}" in cola
                   or f"«{m.group(2)}» chocó" in cola
                   or f"CONFLICTO al integrar «{m.group(2)}»" in cola)
        if not cerrada:
            abiertas.append({"carril": int(m.group(5)), "iteracion": int(m.group(1)),
                             "tarea": m.group(2), "rama": m.group(3)})
    return abiertas


def carriles_del_log(ruta_log: str) -> list[dict[str, Any]]:
    """Open lanes of the latest run, read from the end of progreso.log."""
    try:
        with open(ruta_log, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 300_000))
            texto = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    corte = texto.rfind("== DEDALO INICIADO")
    return en_curso_del_log(texto[corte:] if corte >= 0 else texto)
