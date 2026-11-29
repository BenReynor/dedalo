"""Task list of the Run panel: state, task, agent and weight per task.

plan.md stays the only source of truth: every change is written under the
task as `agente:` / `peso:` lines (removed when set back to automatic), and
editing plan.md by hand refreshes the list.
"""

import os
import re

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .i18n import t
from .plan import AGENTES, PESOS, Plan, claves_de

ICONO = {"pendiente": "⬜", "hecha": "✅", "bloqueada": "⛔", "manual": "👤"}


def poner_clave(texto, linea, clave, valor):
    """plan.md text with `clave: valor` set (or removed when `valor` is empty)
    under the task on 1-based line `linea`."""
    lineas = texto.split("\n")
    i = linea - 1
    sangria = "  "
    fin = i + 1
    while fin < len(lineas) and lineas[fin].strip() and re.match(r"[ \t]", lineas[fin]):
        m = re.match(r"([ \t]+)", lineas[fin])
        sangria = m.group(1) if m else sangria
        fin += 1
    patron = re.compile(r"^[ \t]+" + re.escape(clave) + r":")
    existente = next((j for j in range(i + 1, fin) if patron.match(lineas[j])), None)
    if existente is not None:
        if valor:
            lineas[existente] = f"{sangria}{clave}: {valor}"
        else:
            del lineas[existente]
    elif valor:
        lineas.insert(fin, f"{sangria}{clave}: {valor}")
    return "\n".join(lineas)


class ListaTareas(QWidget):
    """Table of the plan's tasks with an agent and weight selector per row."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ruta = ""
        self._mtime = 0.0
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        filtros = QHBoxLayout()
        filtros.addWidget(QLabel(t("Show:")))
        self.cmb_filtro = QComboBox()
        self.cmb_filtro.addItem(t("Pending"), "pendiente")
        self.cmb_filtro.addItem(t("All"), "")
        self.cmb_filtro.currentIndexChanged.connect(self.refrescar)
        filtros.addWidget(self.cmb_filtro)
        filtros.addStretch()
        v.addLayout(filtros)
        self.tabla = QTableWidget(0, 4)
        self.tabla.setHorizontalHeaderLabels([t("State"), t("Task"), t("Agent"), t("Weight")])
        from PySide6.QtWidgets import QHeaderView
        cabecera = self.tabla.horizontalHeader()
        cabecera.setSectionResizeMode(1, QHeaderView.Stretch)
        self.tabla.setColumnWidth(0, 50)
        self.tabla.setColumnWidth(2, 140)
        self.tabla.setColumnWidth(3, 110)
        self.tabla.verticalHeader().setVisible(False)
        v.addWidget(self.tabla)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._si_cambio)
        self._timer.start(2000)

    def set_plan(self, ruta):
        self.ruta = ruta or ""
        self._mtime = 0.0
        self.refrescar()

    def _si_cambio(self):
        try:
            m = os.path.getmtime(self.ruta) if self.ruta else 0.0
        except OSError:
            return
        if m != self._mtime:
            self.refrescar()

    def refrescar(self, *_):
        p = Plan(self.ruta)
        texto = p.cargar() if self.ruta else ""
        try:
            self._mtime = os.path.getmtime(self.ruta) if self.ruta else 0.0
        except OSError:
            self._mtime = 0.0
        filtro = self.cmb_filtro.currentData()
        lineas = texto.splitlines()
        tareas = [x for x in p.tareas if not filtro or x["estado"] == filtro]
        self.tabla.setRowCount(len(tareas))
        for fila, tarea in enumerate(tareas):
            claves = claves_de(lineas, tarea["linea"] - 1)
            self.tabla.setItem(fila, 0, QTableWidgetItem(ICONO.get(tarea["estado"], "")))
            self.tabla.setItem(fila, 1, QTableWidgetItem(tarea["texto"]))
            agente = QComboBox()
            agente.addItem(t("Auto (weight)"), "")
            for a in AGENTES[1:]:
                agente.addItem(a, a)
            agente.setCurrentIndex(max(0, agente.findData(claves.get("agente", ""))))
            peso = QComboBox()
            peso.addItem("—", "")
            for w in PESOS:
                peso.addItem(w, w)
            peso.setCurrentIndex(max(0, peso.findData(claves.get("peso", ""))))
            editable = tarea["estado"] == "pendiente"
            agente.setEnabled(editable)
            peso.setEnabled(editable)
            agente.currentIndexChanged.connect(
                lambda _i, c=agente, ln=tarea["linea"]: self._guardar(ln, "agente", c.currentData()))
            peso.currentIndexChanged.connect(
                lambda _i, c=peso, ln=tarea["linea"]: self._guardar(ln, "peso", c.currentData()))
            self.tabla.setCellWidget(fila, 2, agente)
            self.tabla.setCellWidget(fila, 3, peso)

    def _guardar(self, linea, clave, valor):
        if not self.ruta:
            return
        p = Plan(self.ruta)
        p.guardar(poner_clave(p.cargar(), linea, clave, valor or ""))
        self.refrescar()
