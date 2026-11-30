"""Guide section of the GUI: the step-by-step guide, readable inside Dédalo."""

from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import ayuda
from .i18n import idioma, t


class PanelGuia(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        raiz = QHBoxLayout(self)
        self.indice = QListWidget()
        self.indice.setFixedWidth(240)
        self.texto = QTextBrowser()
        self.texto.setOpenExternalLinks(True)
        raiz.addWidget(self.indice)
        derecha = QVBoxLayout()
        derecha.addWidget(self.texto)
        raiz.addLayout(derecha, 1)
        self._lista = ayuda.secciones(ayuda.texto_guia(idioma()))
        self.indice.addItem(t("Whole guide"))
        for n, titulo, _ in self._lista:
            self.indice.addItem(f"{n}. {titulo}")
        self.indice.currentRowChanged.connect(self._mostrar)
        self.indice.setCurrentRow(0)

    def _mostrar(self, fila):
        if fila <= 0:
            self.texto.setMarkdown(ayuda.texto_guia(idioma()))
        elif fila - 1 < len(self._lista):
            self.texto.setMarkdown(self._lista[fila - 1][2])
