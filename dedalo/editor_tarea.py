"""Editor of one task of plan.md: state, weight, agent/model, reviewer, gate,
dependencies, zone and criterion, written back as the task's keys.

Opened from the task graph (double click on a node) and from the Plan board
(double click on a card). It only edits the task's own lines; the rest of
plan.md is left as it is. A running loop picks the change up from its next
task.
"""

import os
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import grafo
from .i18n import t
from .lista_tareas import poner_clave
from .plan import AGENTES, PESOS

ESTADOS = (("pendiente", " "), ("manual", "M"), ("bloqueada", "B"), ("hecha", "x"))
FRASE_ACOTAR = "Lo no especificado NO es motivo de rechazo."
_TAREA = re.compile(r"^- \[(.)\] (.*)$")


def leer_tarea(texto, linea):
    """{marca, titulo, claves, criterio} of the task on 1-based `linea`."""
    lineas = texto.split("\n")
    m = _TAREA.match(lineas[linea - 1])
    if not m:
        raise ValueError(f"line {linea} is not a task")
    claves, criterio, en_criterio = {}, [], False
    for sig in lineas[linea:]:
        if not sig.strip():
            break
        if not re.match(r"[ \t]", sig) or _TAREA.match(sig.strip()):
            break
        c = re.match(r"^[ \t]+([a-z_+]+):[ \t]*(.*?)\s*$", sig)
        if c and c.group(1) == "criterio":
            criterio, en_criterio = [c.group(2)], True
        elif c and _es_clave(c.group(1)):
            claves[c.group(1)] = c.group(2)
            en_criterio = False
        elif en_criterio:
            criterio.append(sig.strip())  # the criterion goes on over several lines
    return {"marca": m.group(1), "titulo": m.group(2).strip(), "claves": claves,
            "criterio": " ".join(x for x in criterio if x)}


def _es_clave(nombre):
    from .plan import CLAVES_TAREA
    return nombre in CLAVES_TAREA or nombre in ("id", "depende")


def poner_criterio(texto, linea, criterio):
    """plan.md with the task's criterion replaced (all its lines) by one line."""
    lineas = texto.split("\n")
    i = linea  # first line under the task
    fin = i
    while fin < len(lineas) and lineas[fin].strip() and re.match(r"[ \t]", lineas[fin]) \
            and not _TAREA.match(lineas[fin].strip()):
        fin += 1
    inicio = next((j for j in range(i, fin) if re.match(r"^[ \t]+criterio:", lineas[j])), None)
    if inicio is not None:
        final = inicio + 1
        while final < fin and not re.match(r"^[ \t]+[a-z_+]+:", lineas[final]):
            final += 1  # continuation lines of the old criterion
        del lineas[inicio:final]
        fin -= final - inicio
        donde = inicio
    else:
        donde = fin
    if criterio.strip():
        lineas.insert(donde, f"  criterio: {criterio.strip()}")
    return "\n".join(lineas)


def aplicar(texto, linea, valores, ids_anteriores=None):
    """plan.md text with the task on `linea` set to `valores`.

    `valores`: marca, titulo, criterio and any task key (empty = removed).
    If the title changes on a task without `id:` that others depend on, its
    old id is kept as `id:` so their `depende:` still points at it."""
    lineas = texto.split("\n")
    previo = leer_tarea(texto, linea)
    marca = valores.get("marca", previo["marca"])
    titulo = (valores.get("titulo") or previo["titulo"]).strip()
    lineas[linea - 1] = f"- [{marca}] {titulo}"
    texto = "\n".join(lineas)
    if titulo != previo["titulo"] and "id" not in previo["claves"] and ids_anteriores:
        viejo = grafo.slug(previo["titulo"])
        if viejo in ids_anteriores:
            texto = poner_clave(texto, linea, "id", viejo)
    # The criterion first: it may span several deeper-indented lines, and the
    # keys take their indentation from the task's last line.
    if "criterio" in valores:
        texto = poner_criterio(texto, linea, valores["criterio"])
    for clave, valor in valores.items():
        if clave in ("marca", "titulo", "criterio"):
            continue
        texto = poner_clave(texto, linea, clave, (valor or "").strip())
    return texto


def checks_del_gate(proyecto):
    """Names a task can select with `gate:` (the judge always runs)."""
    from .gate import _grupos
    grupos = _grupos(proyecto) or {}
    nombres = []
    for (_num, base) in sorted(grupos):
        limpio = re.sub(r"^\d+_", "", base)  # «01_ruff_python» → «ruff_python»
        if "criterio" not in limpio and limpio not in nombres:
            nombres.append(limpio)
    return nombres


class DialogoTarea(QDialog):
    """Edits one task. `guardado(texto)` fires with the new plan.md text."""

    guardado = Signal(str)

    def __init__(self, ruta_plan, linea, proyecto="", conf=None, parent=None):
        super().__init__(parent)
        self.ruta_plan, self.linea = ruta_plan, linea
        self.proyecto = proyecto or os.path.dirname(ruta_plan)
        self.conf = conf or {}
        with open(ruta_plan, encoding="utf-8") as f:
            self._texto = f.read()
        self._tarea = leer_tarea(self._texto, linea)
        self._grafo = grafo.validar(self._texto)
        self._id = next((x["id"] for x in self._grafo["tareas"] if x["linea"] == linea), "")
        self.setWindowTitle(t("Edit task"))
        self.setMinimumWidth(640)
        self._ui()

    # ----- UI -----

    def _por_defecto(self, rol):
        cli = self.conf.get(f"{rol}_cli") or "auto"
        modelo = self.conf.get(rol) or ""
        return f"{cli} · {modelo}" if modelo else cli

    def _ui(self):
        v = QVBoxLayout(self)
        claves = self._tarea["claves"]
        forma = QFormLayout()
        # Labels centred on their field, not stuck to its top edge.
        forma.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        forma.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        self.txt_titulo = QLineEdit(self._tarea["titulo"])
        forma.addRow(t("Title:"), self.txt_titulo)

        self.cmb_estado = QComboBox()
        nombres = {"pendiente": t("Pending (the loop does it)"), "manual": t("For a person (the loop skips it)"),
                   "bloqueada": t("Blocked"), "hecha": t("Done")}
        for clave, marca in ESTADOS:
            self.cmb_estado.addItem(nombres[clave], marca)
        marca = self._tarea["marca"]
        indice = self.cmb_estado.findData("x" if marca == "X" else marca.upper()
                                          if marca in "mb" else marca)
        self.cmb_estado.setCurrentIndex(max(0, indice))
        forma.addRow(t("State:"), self.cmb_estado)

        self.cmb_peso = QComboBox()
        self.cmb_peso.addItem(t("— (not set)"), "")
        for p in PESOS:
            self.cmb_peso.addItem(p, p)
        self.cmb_peso.setCurrentIndex(max(0, self.cmb_peso.findData(claves.get("peso", ""))))
        forma.addRow(t("Weight:"), self.cmb_peso)

        self.cmb_agente, self.txt_modelo = self._fila_agente(
            forma, t("Agent + model:"), claves.get("agente", ""), claves.get("modelo", ""),
            self._por_defecto("agente"))
        self.cmb_revisor, self.txt_modelo_rev = self._fila_agente(
            forma, t("Reviewer + model:"), claves.get("revisor", ""),
            claves.get("modelo_revisor", ""), self._por_defecto("revisor"))
        v.addLayout(forma)

        # Gate: which checks this task runs (none ticked = all).
        caja_gate = QGroupBox(t("Gate for this task"))
        g = QGridLayout(caja_gate)
        elegidos = {x.strip() for x in claves.get("gate", "").split(",") if x.strip()}
        self.chk_gate = []
        for i, nombre in enumerate(checks_del_gate(self.proyecto)):
            chk = QCheckBox(nombre)
            chk.setChecked(any(e == nombre or e in nombre for e in elegidos))
            self.chk_gate.append(chk)
            g.addWidget(chk, i // 3, i % 3)
        fila = (len(self.chk_gate) + 2) // 3
        g.addWidget(QLabel(t("None ticked = every check. The judge always runs.")), fila, 0, 1, 3)
        self.txt_gate_extra = QLineEdit(claves.get("gate+", ""))
        self.txt_gate_extra.setPlaceholderText(t("extra command after the checks, e.g. npm run e2e"))
        g.addWidget(QLabel(t("Extra command:")), fila + 1, 0)
        g.addWidget(self.txt_gate_extra, fila + 1, 1, 1, 2)
        v.addWidget(caja_gate)

        # Dependencies: the other tasks, ticked if this one waits for them.
        caja_dep = QGroupBox(t("Depends on"))
        dv = QVBoxLayout(caja_dep)
        self.lst_depende = QListWidget()
        self.lst_depende.setMinimumHeight(120)
        self.lst_depende.setMaximumHeight(180)
        actuales = {d.strip() for d in claves.get("depende", "").split(",") if d.strip()}
        # Tasks that already wait for this one (directly or not) are not
        # offered: depending on them would close a cycle.
        hijos = {}
        for x in self._grafo["tareas"]:
            for d in x["depende"]:
                hijos.setdefault(d, set()).add(x["id"])
        descendientes, pila = set(), [self._id]
        while pila:
            for h in hijos.get(pila.pop(), ()):
                if h not in descendientes:
                    descendientes.add(h)
                    pila.append(h)
        for x in self._grafo["tareas"]:
            if x["linea"] == self.linea or x["id"] in descendientes:
                continue
            item = QListWidgetItem(f"{x['titulo']}  ({x['id']})")
            item.setData(Qt.UserRole, x["id"])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if x["id"] in actuales else Qt.Unchecked)
            self.lst_depende.addItem(item)
        dv.addWidget(self.lst_depende)
        v.addWidget(caja_dep)

        forma2 = QFormLayout()

        # Labels centred on their field, not stuck to its top edge.

        forma2.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.txt_zona = QLineEdit(claves.get("zona", ""))
        self.txt_zona.setPlaceholderText(t("part of the repo, e.g. src/api (parallel mode)"))
        forma2.addRow(t("Zone:"), self.txt_zona)
        self.txt_criterio = QPlainTextEdit(self._tarea["criterio"])
        self.txt_criterio.setMinimumHeight(90)
        forma2.addRow(t("Criterion:"), self.txt_criterio)
        from .paneles import _BtnGhost
        b_acotar = _BtnGhost(t("Add «not specified is not a reason to reject»"))
        b_acotar.clicked.connect(self._acotar)
        fila_b = QHBoxLayout()
        fila_b.addWidget(b_acotar)
        fila_b.addStretch()
        forma2.addRow("", fila_b)
        v.addLayout(forma2)

        nota = QLabel(t("If the loop is running, the change applies from its next task."))
        nota.setWordWrap(True)
        v.addWidget(nota)
        botones = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        botones.button(QDialogButtonBox.Save).setText(t("Save"))
        botones.button(QDialogButtonBox.Cancel).setText(t("Cancel"))
        botones.accepted.connect(self.guardar)
        botones.rejected.connect(self.reject)
        v.addWidget(botones)

    def _fila_agente(self, forma, etiqueta, agente, modelo, defecto):
        h = QHBoxLayout()
        cmb = QComboBox()
        cmb.addItem(t("the project's ({defecto})", defecto=defecto), "")
        for a in AGENTES:
            if a != "auto":
                cmb.addItem(a, a)
        cmb.setCurrentIndex(max(0, cmb.findData(agente)))
        txt = QLineEdit(modelo)
        txt.setPlaceholderText(t("model, e.g. openai/gpt-6.2-sol (empty = the agent's)"))
        h.addWidget(cmb)
        h.addWidget(txt, 1)
        w = QWidget()
        w.setLayout(h)
        h.setContentsMargins(0, 0, 0, 0)
        forma.addRow(etiqueta, w)
        return cmb, txt

    def _acotar(self):
        texto = self.txt_criterio.toPlainText().strip()
        if FRASE_ACOTAR.lower() not in texto.lower():
            self.txt_criterio.setPlainText((texto + " " + FRASE_ACOTAR).strip())

    # ----- save -----

    def valores(self):
        gate = ", ".join(c.text() for c in self.chk_gate if c.isChecked())
        depende = ", ".join(self.lst_depende.item(i).data(Qt.UserRole)
                            for i in range(self.lst_depende.count())
                            if self.lst_depende.item(i).checkState() == Qt.Checked)
        return {
            "marca": self.cmb_estado.currentData(), "titulo": self.txt_titulo.text().strip(),
            "peso": self.cmb_peso.currentData(), "agente": self.cmb_agente.currentData(),
            "modelo": self.txt_modelo.text().strip(), "revisor": self.cmb_revisor.currentData(),
            "modelo_revisor": self.txt_modelo_rev.text().strip(), "gate": gate,
            "gate+": self.txt_gate_extra.text().strip(), "depende": depende,
            "zona": self.txt_zona.text().strip(), "criterio": self.txt_criterio.toPlainText(),
        }

    def guardar(self):
        valores = self.valores()
        if not valores["titulo"]:
            QMessageBox.warning(self, t("Edit task"), t("The task needs a title."))
            return
        usados = {d for x in self._grafo["tareas"] for d in x["depende"]}
        nuevo = aplicar(self._texto, self.linea, valores, ids_anteriores=usados)
        errores = grafo.validar(nuevo)["errores"]
        if errores:
            QMessageBox.warning(self, t("Edit task"),
                                t("Not saved: {error}", error="; ".join(errores[:3])))
            return
        with open(self.ruta_plan, encoding="utf-8") as f:
            if f.read() != self._texto:
                QMessageBox.warning(self, t("Edit task"),
                                    t("plan.md changed meanwhile (the loop or another editor). "
                                      "Open the task again."))
                return
        with open(self.ruta_plan, "w", encoding="utf-8") as f:
            f.write(nuevo)
        self.guardado.emit(nuevo)
        self.accept()
