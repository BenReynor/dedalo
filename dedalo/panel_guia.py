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
        self.indice.setFixedWidth(260)
        # Same look as the main sidebar (theme accent, not Qt's blue).
        self.indice.setObjectName("sidebar")
        self.indice.setWordWrap(True)
        self.texto = QTextBrowser()
        self.texto.setOpenExternalLinks(True)
        # The theme gives text boxes the code font (logs); a guide is prose.
        self.texto.setObjectName("guia")
        self.texto.setStyleSheet(
            f'QTextBrowser#guia {{ font-family: "{self.font().family()}"; font-size: 14px; '
            "padding: 18px 28px; }")
        self.texto.document().setDefaultStyleSheet(
            "h1 { font-size: 22px; margin-bottom: 6px; } h2 { font-size: 17px; margin-top: 18px; }"
            " code { font-family: monospace; } pre { font-family: monospace; }"
            " td, th { padding: 4px 10px; }")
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
