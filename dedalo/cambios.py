"""Changes by delta (in the style of OpenSpec), for projects that already exist.

ESPEC.md is the living specification: one «### Requisito: <name>» block per
requirement, under any headings. A change is cambios/<id>/cambio.md with why
it is made, what it ADDS, MODIFIES and REMOVES, and its tasks:

    # Cambio: login-social — Entrar con Google
    ## Por qué
    ...
    ## AÑADIDO
    ### Requisito: Login con Google
    ...
    ## MODIFICADO
    ### Requisito: Login
    (the whole new text of the requirement)
    ## ELIMINADO
    ### Requisito: Login solo con email
    ## Tareas
    - [ ] Botón «Entrar con Google»
      criterio: ...

So a change to a big app can be specified without documenting all of it
first. validar checks the delta against ESPEC.md; aplicar puts its tasks in
plan.md as a phase «## CAMBIO <id> — … | cambio: <id>» (the agents of those
tasks get the delta in their prompt); archivar, once every task of that
phase is done, merges the delta into ESPEC.md and moves the change to
cambios/archivo/. The engine archives finished changes at the end of a run.

    python -m dedalo.cambios nuevo|validar|aplicar|archivar|listar <id> [título]
"""

import os
import re
import shutil
import sys
import time

ESPEC = "ESPEC.md"
CARPETA = "cambios"
SECCIONES = ("AÑADIDO", "MODIFICADO", "ELIMINADO")
_REQ = re.compile(r"(?m)^### Requisito:\s*(.+?)\s*$")
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,60}")
PLANTILLA = """# Cambio: {id} — {titulo}

## Por qué
Qué problema resuelve este cambio y para quién.

## AÑADIDO
### Requisito: Nombre del requisito nuevo
Qué debe hacer el sistema, de forma que se pueda comprobar.

## MODIFICADO
<!-- ### Requisito: Nombre EXACTO de un requisito de ESPEC.md
El texto completo nuevo del requisito. -->

## ELIMINADO
<!-- ### Requisito: Nombre EXACTO de un requisito de ESPEC.md -->

## Tareas
- [ ] Primera tarea del cambio
  criterio: qué debe existir y cómo se comprueba. Lo no especificado NO es motivo de rechazo.
"""


def ruta_cambio(proyecto, cid):
    return os.path.join(proyecto, CARPETA, cid, "cambio.md")


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _sin_comentarios(texto):
    return re.sub(r"<!--.*?-->", "", texto, flags=re.S)


def requisitos(texto):
    """{name: block text} of the «### Requisito:» blocks of a text."""
    salida = {}
    marcas = list(_REQ.finditer(texto))
    for i, m in enumerate(marcas):
        fin = marcas[i + 1].start() if i + 1 < len(marcas) else len(texto)
        bloque = texto[m.start():fin]
        corte = re.search(r"(?m)^#{1,2} ", bloque[3:])
        if corte:
            bloque = bloque[:corte.start() + 3]
        salida[m.group(1)] = bloque.rstrip() + "\n"
    return salida


def leer(texto):
    """{"titulo", "por_que", "AÑADIDO": {...}, "MODIFICADO": {...},
    "ELIMINADO": [names], "tareas": text} of a change file."""
    texto = _sin_comentarios(texto)
    m = re.search(r"(?m)^# Cambio:\s*(.+)$", texto)
    partes = re.split(r"(?m)^## (.+?)\s*$", texto)
    secciones = {partes[i].strip().upper(): partes[i + 1] for i in range(1, len(partes) - 1, 2)}
    return {"titulo": m.group(1).strip() if m else "",
            "por_que": secciones.get("POR QUÉ", secciones.get("POR QUE", "")).strip(),
            "AÑADIDO": requisitos(secciones.get("AÑADIDO", "")),
            "MODIFICADO": requisitos(secciones.get("MODIFICADO", "")),
            "ELIMINADO": list(requisitos(secciones.get("ELIMINADO", ""))),
            "tareas": secciones.get("TAREAS", "").strip()}


def nuevo(proyecto, cid, titulo=""):
    if not _ID.fullmatch(cid or ""):
        raise ValueError("id: minúsculas, números y guiones (p. ej. login-social)")
    ruta = ruta_cambio(proyecto, cid)
    if os.path.exists(ruta):
        raise ValueError(f"el cambio {cid} ya existe")
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(PLANTILLA.format(id=cid, titulo=titulo or cid))
    return ruta


def validar(proyecto, cid):
    """List of problems of a change against ESPEC.md ([] = valid)."""
    texto = _leer(ruta_cambio(proyecto, cid))
    if not texto:
        return [f"no existe {CARPETA}/{cid}/cambio.md"]
    c = leer(texto)
    actuales = requisitos(_leer(os.path.join(proyecto, ESPEC)))
    errores = []
    for nombre in c["AÑADIDO"]:
        if nombre in actuales:
            errores.append(f"AÑADIDO «{nombre}» ya está en ESPEC.md (¿querías MODIFICADO?)")
    for nombre in list(c["MODIFICADO"]) + c["ELIMINADO"]:
        if nombre not in actuales:
            errores.append(f"«{nombre}» no está en ESPEC.md (el nombre debe ser exacto)")
    if not any((c["AÑADIDO"], c["MODIFICADO"], c["ELIMINADO"])):
        errores.append("el cambio no añade, modifica ni elimina ningún requisito")
    tareas = [li for li in c["tareas"].splitlines() if li.startswith("- [ ] ")]
    if not tareas:
        errores.append("sin tareas «- [ ] …» en ## Tareas")
    elif "criterio:" not in c["tareas"]:
        errores.append("las tareas no tienen criterio:")
    return errores


def cabecera_fase(cid, titulo):
    return f"## CAMBIO {cid} — {titulo or cid} | cambio: {cid}"


def aplicar(proyecto, cid, plan="plan.md"):
    """Appends the change's tasks to plan.md as their own phase; returns how many."""
    errores = validar(proyecto, cid)
    if errores:
        raise ValueError("; ".join(errores))
    c = leer(_leer(ruta_cambio(proyecto, cid)))
    ruta_plan = os.path.join(proyecto, plan)
    actual = _leer(ruta_plan)
    if f"| cambio: {cid}" in actual:
        raise ValueError(f"el cambio {cid} ya está en el plan")
    titulo = c["titulo"].split("—", 1)[-1].strip() if "—" in c["titulo"] else c["titulo"]
    bloque = cabecera_fase(cid, titulo) + "\n" + c["tareas"] + "\n"
    with open(ruta_plan, "w", encoding="utf-8") as f:
        f.write(actual.rstrip("\n") + "\n\n" + bloque)
    return sum(1 for li in c["tareas"].splitlines() if li.startswith("- [ ] "))


def tareas_de_cambio(texto_plan, cid):
    """[(state mark, title)] of the tasks under the change's phase in plan.md."""
    salida, dentro = [], False
    for linea in texto_plan.splitlines():
        if linea.startswith("## "):
            dentro = bool(re.search(r"\|\s*cambio:\s*" + re.escape(cid) + r"\b", linea))
            continue
        m = re.match(r"- \[(.)\] (.+)", linea)
        if dentro and m:
            salida.append((m.group(1), m.group(2).strip()))
    return salida


def cambio_de_fase(cabecera):
    """Change id of a «## … | cambio: id» header, or ""."""
    m = re.search(r"\|\s*cambio:\s*([a-z0-9-]+)", cabecera or "")
    return m.group(1) if m else ""


def fusionar(espec, c):
    """ESPEC.md text with a change's delta merged in."""
    texto = espec if espec.strip() else "# Especificación\n"
    for nombre in c["ELIMINADO"]:
        bloque = requisitos(texto).get(nombre)
        if bloque:
            texto = texto.replace(bloque, "", 1)
    for nombre, nuevo_bloque in c["MODIFICADO"].items():
        bloque = requisitos(texto).get(nombre)
        if bloque:
            texto = texto.replace(bloque, nuevo_bloque, 1)
    if c["AÑADIDO"]:
        texto = texto.rstrip("\n") + "\n\n" + "\n".join(b.rstrip() + "\n" for b in
                                                        c["AÑADIDO"].values())
    return re.sub(r"\n{3,}", "\n\n", texto).rstrip("\n") + "\n"


def archivar(proyecto, cid, plan="plan.md", forzar=False):
    """Merges a finished change into ESPEC.md and moves it to cambios/archivo/."""
    tareas = tareas_de_cambio(_leer(os.path.join(proyecto, plan)), cid)
    if not forzar and (not tareas or any(e != "x" for e, _t in tareas)):
        raise ValueError(f"el cambio {cid} tiene tareas sin terminar en plan.md")
    c = leer(_leer(ruta_cambio(proyecto, cid)))
    ruta_espec = os.path.join(proyecto, ESPEC)
    fusionada = fusionar(_leer(ruta_espec), c)  # read BEFORE opening it for writing
    with open(ruta_espec + ".tmp", "w", encoding="utf-8") as f:
        f.write(fusionada)
    os.replace(ruta_espec + ".tmp", ruta_espec)
    destino = os.path.join(proyecto, CARPETA, "archivo", f"{time.strftime('%Y-%m-%d')}-{cid}")
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    shutil.move(os.path.dirname(ruta_cambio(proyecto, cid)), destino)
    return destino


def listar(proyecto, plan="plan.md"):
    """[{id, titulo, estado}] of the open changes (borrador / en plan / terminado)."""
    base = os.path.join(proyecto, CARPETA)
    try:
        ids = sorted(d for d in os.listdir(base)
                     if d != "archivo" and os.path.isfile(ruta_cambio(proyecto, d)))
    except OSError:
        return []
    texto_plan = _leer(os.path.join(proyecto, plan))
    salida = []
    for cid in ids:
        tareas = tareas_de_cambio(texto_plan, cid)
        estado = ("borrador" if not tareas else
                  "terminado" if all(e == "x" for e, _t in tareas) else "en plan")
        salida.append({"id": cid, "titulo": leer(_leer(ruta_cambio(proyecto, cid)))["titulo"],
                       "estado": estado,
                       "hechas": sum(e == "x" for e, _t in tareas), "tareas": len(tareas)})
    return salida


def contexto_para_prompt(proyecto, cabecera_fase_actual, maximo=4000):
    """The delta of the change a task belongs to, for the agent's prompt."""
    cid = cambio_de_fase(cabecera_fase_actual)
    texto = _leer(ruta_cambio(proyecto, cid)) if cid else ""
    if not texto:
        return ""
    c = leer(texto)
    partes = [f"CAMBIO «{cid}»: {c['titulo']}", f"Por qué: {c['por_que'][:600]}"]
    for seccion in ("AÑADIDO", "MODIFICADO"):
        for bloque in c[seccion].values():
            partes.append(f"[{seccion}] {bloque.strip()}")
    for nombre in c["ELIMINADO"]:
        partes.append(f"[ELIMINADO] Requisito: {nombre}")
    partes.append("La especificación vigente está en ESPEC.md; este cambio la modifica así.")
    return "\n".join(partes)[:maximo]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    proyecto = os.getcwd()
    if not argv or argv[0] not in ("nuevo", "validar", "aplicar", "archivar", "listar"):
        print(__doc__.strip().splitlines()[-1].strip())
        return 2
    orden, cid = argv[0], (argv[1] if len(argv) > 1 else "")
    try:
        if orden == "listar":
            for c in listar(proyecto):
                print(f"{c['id']}: {c['estado']} ({c['hechas']}/{c['tareas']}) — {c['titulo']}")
        elif orden == "nuevo":
            print(nuevo(proyecto, cid, " ".join(argv[2:])))
        elif orden == "validar":
            errores = validar(proyecto, cid)
            print("\n".join(errores) or "válido")
            return 1 if errores else 0
        elif orden == "aplicar":
            print(f"{aplicar(proyecto, cid)} tarea(s) añadidas a plan.md")
        else:
            print("archivado en", archivar(proyecto, cid, forzar="--forzar" in argv))
    except ValueError as e:
        print(f"✗ {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
