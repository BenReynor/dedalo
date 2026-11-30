"""Δ Changes dialog: changes by delta (cambios/<id>) of a project."""

import os

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
)

from . import cambios
from .i18n import t


class DialogoCambios(QDialog):
    def __init__(self, proyecto, parent=None, al_cambiar_plan=None):
        super().__init__(parent)
        self.proyecto = proyecto
        self.al_cambiar_plan = al_cambiar_plan or (lambda: None)
        self.setWindowTitle(t("Δ Changes by delta"))
        self.resize(640, 420)
        v = QVBoxLayout(self)
        ayuda = QLabel(t("A change describes what it ADDS, MODIFIES and REMOVES from ESPEC.md, "
                         "and its tasks. Apply puts the tasks in the plan; when they are done "
                         "the run merges the change into ESPEC.md."))
        ayuda.setWordWrap(True)
        v.addWidget(ayuda)
        self.lista = QListWidget()
        v.addWidget(self.lista, 1)
        self.resultado = QLabel("")
        self.resultado.setWordWrap(True)
        v.addWidget(self.resultado)
        fila = QHBoxLayout()
        for texto, accion in ((t("New…"), self._nuevo), (t("Open"), self._abrir),
                              (t("Validate"), self._validar), (t("Apply to plan"), self._aplicar),
                              (t("Archive"), self._archivar)):
            b = QPushButton(texto)
            b.clicked.connect(accion)
            fila.addWidget(b)
        v.addLayout(fila)
        self.refrescar()

    def refrescar(self):
        self.lista.clear()
        self._ids = []
        for c in cambios.listar(self.proyecto):
            self._ids.append(c["id"])
            self.lista.addItem(f"{c['id']} — {c['titulo']}   [{c['estado']} "
                               f"{c['hechas']}/{c['tareas']}]")
        if self._ids:
            self.lista.setCurrentRow(0)

    def _actual(self):
        fila = self.lista.currentRow()
        return self._ids[fila] if 0 <= fila < len(self._ids) else ""

    def _decir(self, texto):
        self.resultado.setText(texto)

    def _nuevo(self):
        cid, ok = QInputDialog.getText(self, t("New change"),
                                       t("Id (lowercase and hyphens, e.g. login-google):"))
        if not ok or not cid.strip():
            return
        try:
            ruta = cambios.nuevo(self.proyecto, cid.strip())
        except ValueError as e:
            self._decir(f"✗ {e}")
            return
        self.refrescar()
        QDesktopServices.openUrl(QUrl.fromLocalFile(ruta))

    def _abrir(self):
        if self._actual():
            QDesktopServices.openUrl(QUrl.fromLocalFile(
                cambios.ruta_cambio(self.proyecto, self._actual())))

    def _validar(self):
        if not self._actual():
            return
        errores = cambios.validar(self.proyecto, self._actual())
        self._decir("✓ " + t("Valid") if not errores else "✗ " + "\n".join(errores))

    def _aplicar(self):
        if not self._actual():
            return
        try:
            n = cambios.aplicar(self.proyecto, self._actual())
        except ValueError as e:
            self._decir(f"✗ {e}")
            return
        self._decir(t("{n} task(s) added to plan.md", n=n))
        self.al_cambiar_plan()
        self.refrescar()

    def _archivar(self):
        if not self._actual():
            return
        try:
            destino = cambios.archivar(self.proyecto, self._actual())
        except ValueError as e:
            self._decir(f"✗ {e}")
            return
        self._decir(t("Merged into ESPEC.md and archived in {ruta}",
                      ruta=os.path.relpath(destino, self.proyecto)))
        self.refrescar()
