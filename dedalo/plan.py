"""Data model for plan.md: reading, counting and saving tasks.

Separates the plan format from the UI so that counting and saving are
consistent and testable (same criterion used by the dedalo.sh script:
task `- [ ]`, done `- [x]`, blocked `- [B]`).
"""

import os
import re

# `- [M]`: only a person can do it; the loop skips it and lists it at the end.
ESTADOS = {" ": "pendiente", "x": "hecha", "b": "bloqueada", "m": "manual"}

_LINEA_TAREA = re.compile(r"^\s*-\s+\[(.)\]\s*(.*)$")

# Per-task keys (indented under the task, like `criterio:`).
CLAVES_TAREA = ("agente", "modelo", "peso", "revisor", "modelo_revisor", "gate", "gate+", "zona",
                "responsable", "issue")
AGENTES = ("auto", "claude", "codex", "opencode")
PESOS = ("ligero", "normal", "pesado")
_CLAVE = re.compile(r"^[ \t]+(" + "|".join(re.escape(c) for c in CLAVES_TAREA)
                    + r"):[ \t]*(.*?)\s*$")


def claves_de(lineas: list[str], inicio: int) -> dict[str, str]:
    """{clave: valor} of the indented key lines under the task at `inicio`
    (0-based index of its `- [ ]` line) until the next task or unindented line."""
    claves = {}
    for linea in lineas[inicio + 1:]:
        if not linea.strip():
            continue
        if not re.match(r"[ \t]", linea) or _LINEA_TAREA.match(linea):
            break
        m = _CLAVE.match(linea)
        if m:
            claves[m.group(1)] = m.group(2)
    return claves


def validar_claves(texto):
    """Errors «línea N: …» for unknown per-task values (agent, weight)."""
    errores = []
    lineas = texto.splitlines()
    for i, linea in enumerate(lineas, start=1):
        m = _CLAVE.match(linea)
        if not m:
            continue
        clave, valor = m.group(1), m.group(2)
        if clave in ("agente", "revisor") and valor not in AGENTES:
            errores.append(f"línea {i}: {clave}: «{valor}» no es uno de {', '.join(AGENTES)}")
        elif clave == "peso" and valor not in PESOS:
            errores.append(f"línea {i}: peso: «{valor}» no es uno de {', '.join(PESOS)}")
        elif clave in ("modelo", "modelo_revisor") and (not valor or any(c.isspace() for c in valor)):
            errores.append(f"línea {i}: {clave}: modelo vacío o con espacios")
    return errores


class Plan:
    def __init__(self, ruta):
        self.ruta = ruta
        self.texto = ""

    def existe(self):
        return os.path.isfile(self.ruta)

    def cargar(self):
        try:
            with open(self.ruta, encoding="utf-8") as f:
                self.texto = f.read()
        except OSError:
            self.texto = ""
        return self.texto

    def guardar(self, texto):
        with open(self.ruta, "w", encoding="utf-8") as f:
            f.write(texto)
        self.texto = texto

    @property
    def tareas(self):
        """List of dicts {linea, estado, texto}, in file order."""
        out = []
        lineas = self.texto.splitlines()
        for i, linea in enumerate(lineas, start=1):
            m = _LINEA_TAREA.match(linea)
            if not m:
                continue
            estado = m.group(1).lower()
            tarea = {
                "linea": i,
                "estado": ESTADOS.get(estado, "pendiente"),
                "texto": m.group(2).strip(),
            }
            claves = claves_de(lineas, i - 1)
            if claves:
                tarea["claves"] = claves
            out.append(tarea)
        return out

    def conteo(self):
        """Returns (pending, done, blocked)."""
        pend = hecho = bloq = 0
        for t in self.tareas:
            if t["estado"] == "pendiente":
                pend += 1
            elif t["estado"] == "hecha":
                hecho += 1
            elif t["estado"] == "bloqueada":
                bloq += 1
        return pend, hecho, bloq

    @property
    def manuales(self):
        """Texts of the tasks only a person can do (`- [M]`)."""
        return [t["texto"] for t in self.tareas if t["estado"] == "manual"]

    def marcar_tarea(self, texto, estado):
        """Marks the pending task whose line is exactly `- [ ] <texto>`.

        The loop remembers which task it started; marking "the first pending"
        marked the wrong one when plan.md changed during the iteration (a task
        unblocked or inserted above). Returns False, touching nothing, when
        that task is no longer pending.
        """
        objetivo = "- [ ] " + (texto or "")
        return self._marcar_linea(
            lambda linea: linea.rstrip("\r\n") == objetivo, estado)

    def marcar_primera(self, estado):
        """Marks the FIRST pending task with `estado` (`x`/`B`).

        Same semantics as `marcar_plan` in dedalo.sh: only the first
        line that starts (column 0) with `- [ ]`. Atomic write (temporary
        file in the same directory + os.replace) so the plan is not left
        half-written if the process dies mid-write. Returns True if it
        touched some task.
        """
        return self._marcar_linea(lambda linea: linea.startswith("- [ ]"),
                                  estado)

    def _marcar_linea(self, coincide, estado):
        """Marks the first line matching `coincide` (atomic write)."""
        marca = "B" if str(estado).upper() == "B" else "x"
        hecha = False
        lineas = []
        for linea in self.texto.splitlines(keepends=True):
            if not hecha and coincide(linea):
                lineas.append(linea.replace("- [ ]", f"- [{marca}]", 1))
                hecha = True
            else:
                lineas.append(linea)
        if not hecha:
            return False
        tmp = os.path.join(
            os.path.dirname(self.ruta),
            f".plan.md.tmp.{os.getpid()}")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("".join(lineas))
            os.replace(tmp, self.ruta)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self.texto = "".join(lineas)
        return True


# What a task cannot change: Dédalo restores CI workflows and its own scripts.
# A criterion that asks for them can never pass (MultiVoice, 2026-12-09: «el
# workflow de build genera…» was retried 21 times). Control files such as
# progreso.log are left out: plans name them as a topic far more often than
# as something to edit.
_INTOCABLES = re.compile(
    r"\.github/workflows|\bworkflows?\b|github actions|\.dedalo/(?:scripts|escenarios)", re.I)


def avisos_intocables(texto, extra=()):
    """Pending tasks whose title or criterion names a file the agent may not change.

    `extra` = the project's own «protegidos» list. Returns warning strings.
    """
    patrones = [_INTOCABLES] + [re.compile(re.escape(p.strip().rstrip("/")), re.I)
                                for p in extra if p and p.strip()]
    avisos, tarea, bloque = [], None, []

    def cerrar():
        if tarea is None:
            return
        junto = " ".join([tarea[1], *bloque])
        for rx in patrones:
            m = rx.search(junto)
            if m:
                avisos.append(f"línea {tarea[0]}: «{tarea[1][:60]}» pide «{m.group(0)}», "
                              "que el agente no puede cambiar (archivo protegido): la "
                              "tarea no podrá pasar; hazlo a mano, quítalo del criterio "
                              "o márcala [M]")
                return

    for i, linea in enumerate(texto.splitlines(), 1):
        m = re.match(r"- \[(.)\] (.*)$", linea)
        if m:
            cerrar()
            tarea, bloque = ((i, m.group(2).strip()) if m.group(1) == " " else None), []
        elif tarea and linea[:1] in (" ", "\t"):
            bloque.append(linea.strip())
        elif linea.strip():
            cerrar()
            tarea, bloque = None, []
    cerrar()
    return avisos


def ensayo(texto, metricas=(), protegidos=()):
    """Dry run of a graph plan: tasks by level with agent/model and an estimate
    from past metrics of that agent («sin datos» when there is none)."""
    from . import grafo
    v = grafo.validar(texto)
    medias = {}
    for m in metricas:
        if "tipo" in m:
            continue
        a = medias.setdefault(m.get("agente", ""), [0.0, 0, 0])
        a[0] += float(m.get("costo_usd") or 0)
        a[1] += int(m.get("dur_ms") or 0)
        a[2] += 1
    lineas = texto.splitlines()
    filas = []
    for t in sorted((t for t in v["tareas"] if t["estado"] == "pendiente"),
                    key=lambda t: (v["pisos"].get(t["id"], 0), t["linea"])):
        claves = claves_de(lineas, t["linea"] - 1)
        agente = claves.get("agente", "proyecto")
        dato = medias.get(agente)
        filas.append({"piso": v["pisos"].get(t["id"]), "id": t["id"], "tarea": t["titulo"],
                      "agente": agente, "modelo": claves.get("modelo", ""),
                      "estimacion": (f"~{dato[0] / dato[2]:.2f} USD, ~{dato[1] / dato[2] / 60000:.0f} min"
                                     if dato and dato[2] else "sin datos")})
    return {"errores": v["errores"] + validar_claves(texto), "pisos": max(v["pisos"].values(), default=-1) + 1,
            "orden": filas, "avisos": avisos_intocables(texto, protegidos)}


def main(argv=None):
    """python -m dedalo.plan check <plan.md>: validates the graph; rc 1 if invalid."""
    import json
    import sys
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] != "check":
        print("uso: python -m dedalo.plan check <ruta/plan.md>")
        return 2
    try:
        with open(args[1], encoding="utf-8") as f:
            texto = f.read()
    except OSError as e:
        print(f"no se pudo leer {args[1]}: {e}")
        return 2
    datos = ensayo(texto)
    print(json.dumps(datos, ensure_ascii=False, indent=2))
    return 1 if datos["errores"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
