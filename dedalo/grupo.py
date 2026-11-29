"""Group work on GitHub (optional): only plan.md, lecciones.md and
CONTEXTO.md travel in the repo; gates, state, logs and account settings stay
local (they live in .dedalo/, ignored by git).

Avoidable conflicts are avoided with git's own tools:
- lecciones.md merges by union (both sides' lessons are kept);
- plan.md uses the `dedalo-plan` merge driver: tasks are merged one by one,
  nobody's task is lost, and a mark ([x]/[B]) set on one side wins over the
  other side leaving it untouched.

`python -m dedalo.grupo preparar [repo]` writes .gitattributes and registers
the driver in the repo's git config (each person runs it once in their clone).
"""

import os
import re
import subprocess
import sys

ATRIBUTOS = ("lecciones.md merge=union", "CONTEXTO.md merge=union", "plan.md merge=dedalo-plan")
_TAREA = re.compile(r"^- \[([ xXBM])\] (.+)$")
PRIORIDAD = {"x": 3, "X": 3, "B": 2, "M": 1, " ": 0}


def bloques(texto):
    """[(key, lines)]: one block per task (its line plus indented keys) and
    one per other line; the key of a task is ("t", title)."""
    salida = []
    lineas = texto.split("\n")
    i = 0
    while i < len(lineas):
        m = _TAREA.match(lineas[i])
        if not m:
            salida.append((("l", i, lineas[i]), [lineas[i]]))
            i += 1
            continue
        fin = i + 1
        while fin < len(lineas) and lineas[fin].strip() and re.match(r"[ \t]", lineas[fin]):
            fin += 1
        salida.append((("t", m.group(2).strip()), lineas[i:fin]))
        i = fin
    return salida


def _estado(lineas):
    return _TAREA.match(lineas[0]).group(1)


def _con_estado(lineas, estado):
    m = _TAREA.match(lineas[0])
    return [f"- [{estado}] {m.group(2)}", *lineas[1:]]


def _tareas(texto):
    return {k[1]: v for k, v in bloques(texto) if k[0] == "t"}


def fusionar(base, nuestro, suyo):
    """plan.md merged task by task (never conflict markers).

    Order and non-task lines come from `nuestro`; tasks only in `suyo` are
    inserted after the task they follow there (or at the end of its phase).
    Per task: a side that changed it wins over a side that did not; if both
    changed it, the higher mark wins (x > B > M > pending) and the key lines
    of both are kept.
    """
    t_base, t_suyo = _tareas(base), _tareas(suyo)
    eliminadas_por_ellos = {t for t in t_base if t not in t_suyo}
    salida, vistos = [], set()
    for clave, lineas in bloques(nuestro):
        if clave[0] != "t":
            salida.append(lineas)
            continue
        titulo = clave[1]
        vistos.add(titulo)
        if titulo in eliminadas_por_ellos and lineas == t_base.get(titulo):
            continue  # they removed it and we did not touch it
        ellos = t_suyo.get(titulo)
        antes = t_base.get(titulo)
        if ellos is None or ellos == lineas or ellos == antes:
            salida.append(lineas)
        elif lineas == antes:
            salida.append(ellos)
        else:
            estado = max(_estado(lineas), _estado(ellos), key=lambda e: PRIORIDAD.get(e, 0))
            extra = [li for li in ellos[1:] if li not in lineas[1:]]
            salida.append(_con_estado(lineas, estado) + extra)
    # Tasks only they added, placed after the task they follow in their file.
    orden_suyo = [k[1] for k, _ in bloques(suyo) if k[0] == "t"]
    for pos, titulo in enumerate(orden_suyo):
        if titulo in vistos or titulo in t_base:
            continue
        anterior = next((orden_suyo[j] for j in range(pos - 1, -1, -1)
                         if orden_suyo[j] in vistos), None)
        indice = len(salida)
        if anterior is not None:
            indice = next(i for i, b in enumerate(salida)
                          if _TAREA.match(b[0] or "") and _TAREA.match(b[0]).group(2).strip()
                          == anterior) + 1
        salida.insert(indice, t_suyo[titulo])
        vistos.add(titulo)
    return "\n".join(li for b in salida for li in b)


def driver(ruta_base, ruta_nuestro, ruta_suyo):
    """git merge driver entry: writes the result over %A, exit 0."""
    leer = lambda r: open(r, encoding="utf-8", errors="replace").read()  # noqa: E731
    resultado = fusionar(leer(ruta_base), leer(ruta_nuestro), leer(ruta_suyo))
    with open(ruta_nuestro, "w", encoding="utf-8") as f:
        f.write(resultado)
    return 0


def preparar(repo):
    """Writes .gitattributes and registers the dedalo-plan driver in `repo`."""
    ruta = os.path.join(repo, ".gitattributes")
    actual = open(ruta, encoding="utf-8").read() if os.path.exists(ruta) else ""
    faltan = [a for a in ATRIBUTOS if a not in actual.splitlines()]
    if faltan:
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(("" if not actual or actual.endswith("\n") else "\n")
                    + "# Dédalo: group work (dedalo.grupo)\n" + "\n".join(faltan) + "\n")
    python = sys.executable.replace("\\", "/")
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")
    for clave, valor in (("merge.dedalo-plan.name", "Dédalo: plan.md task by task"),
                         ("merge.dedalo-plan.driver",
                          f'env PYTHONPATH="{raiz}" "{python}" -m dedalo.grupo driver %O %A %B')):
        subprocess.run(["git", "config", clave, valor], cwd=repo, check=True)
    return faltan


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["driver"] and len(argv) == 4:
        return driver(*argv[1:])
    if argv[:1] == ["preparar"]:
        repo = argv[1] if len(argv) > 1 else os.getcwd()
        print("añadido a .gitattributes:", preparar(repo) or "nada (ya estaba)")
        return 0
    print("uso: python -m dedalo.grupo preparar [repo] | driver %O %A %B")
    return 2


if __name__ == "__main__":
    sys.exit(main())


# ---------- who does each task (responsable:) ----------

def _g(repo, *args):
    p = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def plan_remoto(repo, rama="main", ruta_plan="plan.md"):
    """plan.md as it is in origin/<rama> after a fetch ("" if unreachable)."""
    _g(repo, "fetch", "-q", "origin", rama)
    rc, texto, _ = _g(repo, "show", f"origin/{rama}:{ruta_plan}")
    return texto if rc == 0 else ""


def candidatas(texto_local, texto_remoto, usuario):
    """Pending titles this person may start, in order: free or already
    theirs, with every dependency done in main (whoever did it)."""
    from . import grafo
    from .plan import claves_de
    lineas = texto_remoto.split("\n") if texto_remoto else texto_local.split("\n")
    fuente = texto_remoto or texto_local
    hechas_main = {t["id"] for t in grafo.validar(fuente)["tareas"] if t["estado"] == "hecha"}
    v = grafo.validar(texto_local)
    salida = []
    remotas = {t["titulo"]: t for t in grafo.validar(fuente)["tareas"]}
    for t in sorted(v["tareas"], key=lambda x: (v["pisos"].get(x["id"], 0), x["linea"])):
        if t["estado"] != "pendiente":
            continue
        remota = remotas.get(t["titulo"])
        if remota and remota["estado"] != "pendiente":
            continue  # done or blocked in main meanwhile
        claves = claves_de(lineas, remota["linea"] - 1) if remota else {}
        dueño = claves.get("responsable", "").strip().lstrip("@")
        if dueño and dueño != usuario:
            continue
        if not all(d in hechas_main for d in v["necesita"].get(t["id"], ())):
            continue
        salida.append((t["titulo"], bool(dueño)))
        if not grafo.con_dependencias(texto_local):
            break  # a plan in a row: only the first pending one
    return salida


def reservar(repo, titulo, usuario, rama="main", ruta_plan="plan.md", gh=None):
    """Writes `responsable: usuario` under the task in origin/<rama> and pushes.

    True when the push went through (the task is ours); False when it was
    rejected (someone else pushed first: look at the plan again).
    """
    import tempfile

    from .lista_tareas import poner_clave
    tmp = tempfile.mkdtemp(prefix="dedalo-reserva-")
    copia = os.path.join(tmp, "w")
    try:
        if _g(repo, "worktree", "add", "-q", "--detach", copia, f"origin/{rama}")[0] != 0:
            return False
        ruta = os.path.join(copia, ruta_plan)
        texto = open(ruta, encoding="utf-8").read()
        lineas = texto.split("\n")
        linea = next((i + 1 for i, li in enumerate(lineas)
                      if _TAREA.match(li) and _TAREA.match(li).group(2).strip() == titulo), None)
        if linea is None:
            return False
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(poner_clave(texto, linea, "responsable", usuario))
        _g(copia, "add", ruta_plan)
        if _g(copia, "commit", "-q", "-m", f"dedalo: {usuario} toma «{titulo[:60]}»")[0] != 0:
            return False
        if _g(copia, "push", "-q", "origin", f"HEAD:{rama}")[0] != 0:
            return False
        from .plan import claves_de
        issue = claves_de(lineas, linea - 1).get("issue", "").lstrip("#").strip()
        if issue.isdigit():
            (gh or _gh_asignar)(repo, issue, usuario)
        return True
    finally:
        _g(repo, "worktree", "remove", "--force", copia)
        _g(repo, "worktree", "prune")
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def _gh_asignar(repo, issue, usuario):
    try:
        subprocess.run(["gh", "issue", "edit", issue, "--add-assignee", usuario], cwd=repo,
                       capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        pass


def tomar_tarea(repo, texto_local, usuario, rama="main", intentos=5, gh=None):
    """(title, note) of the task this person takes now, reserving it in main
    when it had no owner; (None, why) when there is none."""
    for _ in range(intentos):
        remoto = plan_remoto(repo, rama)
        opciones = candidatas(texto_local, remoto, usuario)
        if not opciones:
            return None, "no hay tareas libres para ti (o esperan dependencias en main)"
        titulo, ya_mia = opciones[0]
        if ya_mia:
            return titulo, "ya era tuya"
        if reservar(repo, titulo, usuario, rama, gh=gh):
            return titulo, "reservada en main"
    return None, "otros reservaron antes; vuelve a intentarlo"
