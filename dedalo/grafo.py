"""Task graph of plan.md: ids, dependencies, validation, levels and scheduling.

A task may carry `id:` (else a unique slug of its title) and `depende: a, b`;
a phase header may say `| depende: FASE 1, FASE 3` (the whole phase waits and
its tasks inherit it). A plan with no `depende` anywhere keeps the classic
behaviour: tasks run in file order, one after another.
"""

import re
import unicodedata

_TAREA = re.compile(r"^- \[(.)\] (.*)$")
_CLAVE = re.compile(r"^[ \t]+(id|depende):[ \t]*(.*?)\s*$")
_FASE_DEP = re.compile(r"\|\s*depende:\s*([^|]+)", re.I)
ESTADO = {" ": "pendiente", "x": "hecha", "X": "hecha", "B": "bloqueada", "b": "bloqueada",
          "M": "manual", "m": "manual"}


def slug(texto):
    """Lower-case ASCII slug of a title (first 6 words)."""
    base = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    palabras = re.findall(r"[a-z0-9]+", base.lower())[:6]
    return "-".join(palabras) or "tarea"


def _nombre_fase(cabecera):
    return cabecera.lstrip("# ").split("|", 1)[0].strip()


def _casa_fase(ref, nombre):
    """«FASE 1» matches «FASE 1 — Manual» (prefix on a word boundary)."""
    ref, nombre = ref.strip().lower(), nombre.lower()
    return nombre == ref or nombre.startswith(ref + " ") or nombre.startswith(ref + "—")


def leer(texto):
    """Tasks [{id, titulo, linea, estado, fase, depende, explicito}] and phases."""
    tareas, fases = [], []
    fase = {"nombre": "", "depende": []}
    lineas = texto.splitlines()
    usados = set()
    for i, linea in enumerate(lineas):
        if linea.startswith("## "):
            m = _FASE_DEP.search(linea)
            fase = {"nombre": _nombre_fase(linea), "linea": i + 1,
                    "depende": [d.strip() for d in m.group(1).split(",") if d.strip()]
                    if m else []}
            fases.append(fase)
            continue
        m = _TAREA.match(linea)
        if not m:
            continue
        claves = {}
        for sig in lineas[i + 1:]:
            if not sig.strip():
                continue
            if not re.match(r"[ \t]", sig) or _TAREA.match(sig):
                break
            c = _CLAVE.match(sig)
            if c:
                claves[c.group(1)] = c.group(2)
        titulo = m.group(2).strip()
        tid = claves.get("id") or slug(titulo)
        if "id" not in claves:
            base, n = tid, 2
            while tid in usados:
                tid, n = f"{base}-{n}", n + 1
        usados.add(tid)
        tareas.append({
            "id": tid, "titulo": titulo, "linea": i + 1,
            "estado": ESTADO.get(m.group(1), "pendiente"), "fase": fase["nombre"],
            "depende": [d.strip() for d in claves.get("depende", "").split(",") if d.strip()],
            "id_explicito": "id" in claves,
        })
    return tareas, fases


def con_dependencias(texto):
    """True if the plan uses `depende` anywhere (graph mode)."""
    return bool(re.search(r"^[ \t]+depende:|\|\s*depende:", texto, re.M | re.I))


def _resolver(tareas, fases):
    """{id: set(ids it needs)} with phase dependencies inherited, and errors."""
    errores = []
    por_fase = {}
    for t in tareas:
        por_fase.setdefault(t["fase"], []).append(t["id"])
    ids = {t["id"] for t in tareas}
    necesita = {}
    for t in tareas:
        req = set()
        for d in t["depende"]:
            if d in ids:
                req.add(d)
            else:
                errores.append(f"línea {t['linea']}: «{t['id']}» depende de «{d}», que no existe")
        fase = next((f for f in fases if f["nombre"] == t["fase"]), None)
        for ref in (fase or {}).get("depende", []):
            casadas = [f["nombre"] for f in fases if _casa_fase(ref, f["nombre"])]
            if not casadas:
                errores.append(f"línea {fase.get('linea', '?')}: la fase «{t['fase']}» depende de "
                               f"«{ref}», que no existe")
            for nombre in casadas:
                req |= {x for x in por_fase.get(nombre, []) if x != t["id"]}
        necesita.setdefault(t["id"], set()).update(req)  # a repeated id must not hide a cycle
    return necesita, sorted(set(errores))


def _ciclo(necesita):
    """A dependency cycle as [a, b, …, a], or []."""
    estado = {}

    def visitar(n, camino):
        estado[n] = 1
        for d in sorted(necesita.get(n, ())):
            if estado.get(d) == 1:
                return camino[camino.index(d):] + [d] if d in camino else [n, d]
            if not estado.get(d):
                c = visitar(d, camino + [d])
                if c:
                    return c
        estado[n] = 2
        return []

    for n in sorted(necesita):
        if not estado.get(n):
            c = visitar(n, [n])
            if c:
                return c
    return []


def validar(texto):
    """{"errores": [...], "pisos": {id: n}, "tareas": [...]} of a plan."""
    tareas, fases = leer(texto)
    errores = []
    vistos = {}
    for t in tareas:
        if t["id"] in vistos:
            errores.append(f"línea {t['linea']}: id «{t['id']}» repetido (ya en la línea "
                           f"{vistos[t['id']]})")
        vistos.setdefault(t["id"], t["linea"])
    necesita, err = _resolver(tareas, fases)
    errores += err
    ciclo = _ciclo(necesita)
    if ciclo:
        errores.append("ciclo de dependencias: " + " → ".join(ciclo))
    pisos = {}
    if not ciclo:
        def piso(n, pila=()):
            if n not in pisos:
                pisos[n] = 1 + max((piso(d, pila + (n,)) for d in necesita.get(n, ())), default=-1)
            return pisos[n]
        for t in tareas:
            piso(t["id"])
    return {"errores": errores, "pisos": pisos, "tareas": tareas, "necesita": necesita}


def siguiente(texto):
    """(task or None, waiting) in graph mode.

    Ready = pending tasks whose needs are all done [x]; the lowest level wins,
    then plan order. `waiting` maps each pending task that cannot start to the
    blocked [B] or manual task holding it.
    """
    v = validar(texto)
    if v["errores"]:
        return None, {}
    por_id = {t["id"]: t for t in v["tareas"]}
    listas = [t for t in v["tareas"] if t["estado"] == "pendiente"
              and all(por_id[d]["estado"] == "hecha" for d in v["necesita"][t["id"]])]
    esperando = {}
    for t in v["tareas"]:
        if t["estado"] != "pendiente" or t in listas:
            continue
        culpable = _culpable(t["id"], v["necesita"], por_id)
        if culpable:
            esperando[t["id"]] = culpable
    if not listas:
        return None, esperando
    listas.sort(key=lambda t: (v["pisos"].get(t["id"], 0), t["linea"]))
    return listas[0], esperando


def _culpable(tid, necesita, por_id, vistos=None):
    """The blocked/manual task a pending task ultimately waits for, or ""."""
    vistos = vistos if vistos is not None else set()
    for d in sorted(necesita.get(tid, ())):
        if d in vistos:
            continue
        vistos.add(d)
        if por_id[d]["estado"] in ("bloqueada", "manual"):
            return d
        c = _culpable(d, necesita, por_id, vistos)
        if c:
            return c
    return ""
