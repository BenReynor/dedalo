"""Settings section: appearance (theme, language) and the optional game mode.

The theme selector used to live in the top bar; here it sits with the other
interface preferences. Changing the theme applies at once (no restart).
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from .i18n import IDIOMAS, NOMBRES_IDIOMA, idioma, t
from .temas import NOMBRES, TEMAS_JUEGO


class PanelAjustes(QWidget):
    """Theme, language and game mode. Emits the choices; the window applies them."""

    tema_cambiado = Signal(str)
    idioma_cambiado = Signal(str)
    modo_juego_cambiado = Signal(bool)
    experto_cambiado = Signal(bool)

    def __init__(self, tema="", modo_juego=False, parent=None, experto=False):
        super().__init__(parent)
        raiz = QVBoxLayout(self)
        titulo = QLabel(t("⚙ Settings"))
        titulo.setProperty("heading", True)
        raiz.addWidget(titulo)

        apariencia = QGroupBox(t("Appearance"))
        form = QFormLayout(apariencia)
        # Labels centred on their field, not stuck to its top edge.
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.cmb_tema = QComboBox()
        self.cmb_tema.setMaximumWidth(380)  # a name, not the whole window
        for nombre in NOMBRES:
            if nombre in TEMAS_JUEGO and self.cmb_tema.findText(nombre) < 0 and \
                    not any(self.cmb_tema.itemText(i) in TEMAS_JUEGO
                            for i in range(self.cmb_tema.count())):
                self.cmb_tema.insertSeparator(self.cmb_tema.count())
            self.cmb_tema.addItem(nombre)
        if tema in NOMBRES:
            self.cmb_tema.setCurrentText(tema)
        self.cmb_tema.currentTextChanged.connect(self.tema_cambiado)
        form.addRow(t("Theme:"), self.cmb_tema)
        ayuda = QLabel(t("🎮 themes change fonts, shapes and icons too."))
        ayuda.setProperty("secondary", True)
        form.addRow("", ayuda)

        self.cmb_idioma = QComboBox()
        self.cmb_idioma.setMaximumWidth(380)  # a name, not the whole window
        for cod in IDIOMAS:
            self.cmb_idioma.addItem(NOMBRES_IDIOMA[cod], cod)
        self.cmb_idioma.setCurrentIndex(IDIOMAS.index(idioma()))
        self.cmb_idioma.currentIndexChanged.connect(
            lambda _i: self.idioma_cambiado.emit(self.cmb_idioma.currentData()))
        form.addRow(t("Language:"), self.cmb_idioma)
        raiz.addWidget(apariencia)

        avanzado = QGroupBox(t("Expert mode"))
        caja_av = QVBoxLayout(avanzado)
        self.chk_experto = QCheckBox(t("Show every option (parallel agents, isolation, group work, "
                                       "PR mode, cost per task)"))
        self.chk_experto.setChecked(bool(experto))
        self.chk_experto.toggled.connect(self.experto_cambiado)
        caja_av.addWidget(self.chk_experto)
        raiz.addWidget(avanzado)

        juego = QGroupBox(t("Game mode"))
        caja = QVBoxLayout(juego)
        self.chk_juego = QCheckBox(t("Game mode (missions, trials, achievements)"))
        self.chk_juego.setChecked(bool(modo_juego))
        self.chk_juego.toggled.connect(self.modo_juego_cambiado)
        caja.addWidget(self.chk_juego)
        nota = QLabel(t("Only changes what you see: plan.md, the engine and the MCP stay the same."))
        nota.setWordWrap(True)
        nota.setProperty("secondary", True)
        caja.addWidget(nota)
        self.lbl_logros = QLabel("")
        self.lbl_logros.setWordWrap(True)
        caja.addWidget(self.lbl_logros)
        raiz.addWidget(juego)
        raiz.addStretch()

    def mostrar_logros(self, textos):
        """Achievements of the current project (shown only in game mode)."""
        if not self.chk_juego.isChecked():
            self.lbl_logros.setText("")
            return
        self.lbl_logros.setText(t("Achievements: {lista}", lista=", ".join(textos))
                                if textos else t("No achievements yet in this project."))
