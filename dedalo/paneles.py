"""Widgets for the panel tabs and the overheat warning.

Each class builds its UI and exposes signals/methods; the window (app.py) only
orchestrates: connects signals, manages processes and updates state.
"""

import json
import os
import re
import subprocess

from PySide6.QtCore import QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import configuracion as cfg
from . import mapeo, modelos, plan, plantillas, rutas
from .cabina import CabinaLoop, PipelineLoop  # noqa: F401 (re-exported)
from .codex_cli import modelo_codex
from .i18n import t
from .loop_agentes import modelo_claude
from .modelos import PROVEEDORES_CATALOGO
from .paneles_webhooks import PanelWebhooks
from .proceso import PanelTarea, Trabajo
from .selector_modelo import SelectorModelo


class ColoresCarril(QSyntaxHighlighter):
    """Logs: one colour per lane for the lines tagged «[carril N]»."""

    COLORES = ("#60a5fa", "#f472b6", "#34d399", "#fbbf24", "#a78bfa", "#f87171",
               "#22d3ee", "#a3e635")

    def highlightBlock(self, texto):  # noqa: N802 - Qt API
        m = re.search(r"\[carril (\d+)\]", texto)
        if m:
            formato = QTextCharFormat()
            formato.setForeground(QColor(self.COLORES[(int(m.group(1)) - 1) % len(self.COLORES)]))
            self.setFormat(0, len(texto), formato)

def lista_hosts(texto):
    """Allowed hosts typed in the GUI, or None (= the default registries)."""
    hosts = [h.strip().lower() for h in (texto or "").replace(";", ",").split(",")]
    hosts = [h for h in hosts if re.fullmatch(r"(\*\.)?[a-z0-9.-]+", h)]
    return hosts or None

class DialogoPlantillas(QDialog):
    """Multi-select of gate templates: one checkable box per stack."""

    def __init__(self, padre, disponibles, pre_seleccionadas=None):
        super().__init__(padre)
        self.setWindowTitle(t("Gate templates"))
        caja = QVBoxLayout(self)
        caja.addWidget(QLabel(t("Select the stacks this project uses:")))
        self.lista = QListWidget(self)
        pre = set(pre_seleccionadas or [])
        for nombre in disponibles:
            item = QListWidgetItem(nombre)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if nombre in pre else Qt.Unchecked)
            self.lista.addItem(item)
        caja.addWidget(self.lista)
        caja.addWidget(QLabel(t("None checked = python/backend (default)")))
        botones = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        caja.addWidget(botones)

    def seleccion(self):
        return [self.lista.item(i).text()
                for i in range(self.lista.count())
                if self.lista.item(i).checkState() == Qt.Checked]


def _fuente_monospace(objeto):
    from PySide6.QtGui import QFont
    fuente = QFont(objeto.font())
    fuente.setFamily(cfg.FUENTE_MONO)
    objeto.setFont(fuente)


def _escribir_privado(ruta, texto):
    """Writes a review decision file with 0o600 (it is user-sensitive data).

    Swallows OSError like the previous plain `open()` did, so a failed write
    never breaks the UI."""
    try:
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
    except OSError:
        pass


def _fuente_ui(objeto):
    from PySide6.QtGui import QFont
    fuente = QFont(objeto.font())
    fuente.setFamily(cfg.FUENTE_UI)
    objeto.setFont(fuente)


def _numero(texto, defv, tipo=float, minimo=None):
    """Parses a tolerant numeric text (ignores weird characters)."""
    try:
        valor = tipo(re.sub(r"[^\d.-]", "", texto or "").strip() or defv)
    except ValueError:
        valor = defv
    if minimo is not None:
        valor = max(minimo, valor)
    return valor


class _LabelMuted(QLabel):
    """Label with secondary text color."""
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setProperty("status", "muted")


class _LabelStatus(QLabel):
    """Label with semantic status (success/warning/error/info)."""
    def __init__(self, text="", status="info", parent=None):
        super().__init__(text, parent)
        self.setProperty("status", status)


class _BtnPrimary(QPushButton):
    """Primary button (main action)."""
    def __init__(self, text, parent=None):
        super().__init__(text, parent)


class _BtnGhost(QPushButton):
    """Secondary (ghost) button."""
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setProperty("ghost", True)


class _BtnDanger(QPushButton):
    """Destructive (danger) button."""
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setProperty("danger", True)


class _BtnDangerGhost(QPushButton):
    """Subtle destructive button (red border/text, transparent background).

    For risky actions in tables (revert, delete) where a solid red block
    would be visually too heavy.
    """
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setProperty("danger_ghost", True)


class _BtnSmallGhost(QPushButton):
    """Compact ghost button (tables/lists), consistent with the theme."""
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setProperty("ghost", True)
        self.setProperty("small", True)


# ─── COCKPIT: pipeline, pill and phase detection ──────────────────

# Canonical order of the loop phases (mirrors dedalo.sh)
PIPELINE_FASES = ["Plan", "Agente", "Gate", "Revisor", "Commit"]


def _sincronizar_modelo(selector, cmb_cli):
    """Enables the model selector only for agents that accept a model.

    opencode takes any provider/model; Claude and Codex use their own providers.
    """
    if selector is None or cmb_cli is None:
        return
    actual = cmb_cli.currentData() or "auto"
    selector.setEnabled(True)
    if actual == "codex":
        selector.setToolTip(
            t("Codex uses OpenAI models available to your account; an empty "
              "selection uses your Codex configuration"))
        if not modelo_codex(selector.currentText()):
            selector.setCurrentText("openai")
    elif actual == "claude":
        selector.setToolTip(
            t("claude only runs Anthropic models: anthropic/haiku is the "
              "cheapest, sonnet and opus are stronger"))
        if not modelo_claude(selector.currentText()):
            selector.setCurrentText("anthropic/haiku")
    else:
        selector.setToolTip("")


def fase_actual(log_ruta: str) -> str:
    """Fallback phase from progreso.log when there is no estado_loop.json.

    Walks the last lines from the END and returns the phase of the most
    recent marker (matching anywhere in a 40-line blob made an old GATE line
    hide a later commit, and never yielded Plan). "" if not running.
    """
    if not log_ruta or not os.path.isfile(log_ruta):
        return ""
    try:
        with open(log_ruta, encoding="utf-8", errors="replace") as f:
            lineas = f.readlines()[-60:]
    except OSError:
        return ""
    marcas = (
        (r"DEDALO FINALIZADO|ABORTADO|tarea BLOQUEADA", ""),
        (r"commit en |mergeada ", "Commit"),
        (r"ESPERANDO REVISIÓN MANUAL|REVISOR (PASS|FAIL)", "Revisor"),
        (r"GATE: ejecutando|GATE FALLÓ|GATE ALTERADO", "Gate"),
        (r"AGENTE FALLÓ", "Agente"),
        (r"== Iteración", "Plan"),
        (r"DEDALO INICIADO|Baseline", "Plan"),
    )
    for linea in reversed(lineas):
        for patron, fase in marcas:
            if re.search(patron, linea):
                return fase
    return ""


class LoopPill(QLabel):
    """Loop status pill: '● 3/40 · phase: Gate'. Click it to open Run.

    With cfg.MOTION the pill "breathes" (amber opacity, QPropertyAnimation).
    """

    pulsada = Signal()

    def mousePressEvent(self, _ev):
        self.pulsada.emit()

    def set_vista(self, vista):
        """Same summary as the cockpit, for every section of the app."""
        from .cabina import nombre_fase
        e = vista["e"]
        if not vista["corriendo"]:
            self.setEstado(0, 0, "", False)
            return
        fase = ""
        if e.get("esperando_humano"):
            fase = t("your review")
        elif e.get("fase"):
            fase = nombre_fase(e["fase"])
        self.setEstado(e.get("iteracion", 0), e.get("max_iter", 0), fase, True)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("pill_loop")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(t("Open the Run section"))
        self.setProperty("running", False)
        self.setText(t("Loop stopped"))
        self._efecto = QGraphicsOpacityEffect(self)
        self._efecto.setOpacity(1.0)
        self.setGraphicsEffect(self._efecto)
        self._anim = QPropertyAnimation(self._efecto, b"opacity", self)
        self._anim.setDuration(2000)
        self._anim.setStartValue(0.55)
        self._anim.setEndValue(1.0)
        self._anim.setLoopCount(-1)
        if not cfg.MOTION:
            self._anim.stop()

    def _set_running(self, corriendo: bool):
        self.setProperty("running", corriendo)
        self.style().unpolish(self)
        self.style().polish(self)
        if not cfg.MOTION:
            self._efecto.setOpacity(1.0)
            return
        if corriendo:
            if not self._anim.state() == QPropertyAnimation.Running:
                self._anim.start()
        else:
            self._anim.stop()
            self._efecto.setOpacity(1.0)

    def setEstado(self, iter_actual: int, total: int, fase: str, corriendo: bool):
        self._set_running(corriendo)
        if corriendo:
            itxt = f"{iter_actual}/{total}" if total else str(iter_actual)
            ftext = t(" · phase: {fase}", fase=fase) if fase else ""
            self.setText(f"● {itxt}{ftext}")
        else:
            self.setText(t("Loop stopped"))


def _criterio_de(lineas, linea):
    """The `criterio:` text under the task at 1-based `linea` ("" if none)."""
    for siguiente in lineas[linea:linea + 6]:
        limpio = siguiente.strip()
        if limpio.startswith("- ["):
            break
        if limpio.lower().startswith("criterio:"):
            return limpio.split(":", 1)[1].strip()
    return ""


def _detalle_tarjeta(criterio, peso, largo=110):
    """Second line of a kanban card: weight and the start of the criterion."""
    trozos = []
    if peso:
        trozos.append(f"⚖ {peso}")
    if criterio:
        corto = criterio if len(criterio) <= largo else criterio[:largo].rsplit(" ", 1)[0] + "…"
        trozos.append(corto)
    return " · ".join(trozos)


class KanbanWidget(QWidget):
    """Kanban view of tasks: 3 columns (Pending, Done, Blocked)."""

    tarea_seleccionada = Signal(str)
    tarea_editar = Signal(int)  # plan.md line of the card double-clicked

    def __init__(self, parent=None):
        super().__init__(parent)
        self._plan = None

        h = QHBoxLayout(self)
        h.setSpacing(8)
        h.setContentsMargins(0, 0, 0, 0)

        self.col_pend = self._crear_columna(t("Pending"), "#3b82f6")
        self.col_hecha = self._crear_columna(t("Done"), "#22c55e")
        self.col_bloq = self._crear_columna(t("Blocked"), "#ef4444")

        h.addWidget(self.col_pend, 1)
        h.addWidget(self.col_hecha, 1)
        h.addWidget(self.col_bloq, 1)

    def _crear_columna(self, titulo, color_acento):
        frame = QFrame()
        frame.setFrameShape(QFrame.StyledPanel)
        frame.setProperty("class", "kanban-col")
        frame.setStyleSheet("""
            QFrame[class="kanban-col"] {
                background-color: transparent;
                border-radius: 8px;
                border: 1px solid transparent;
            }
        """)
        v = QVBoxLayout(frame)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)

        # Header with title + counter
        header = QHBoxLayout()
        header.setSpacing(8)
        lbl = QLabel(titulo)
        lbl.setStyleSheet(f"color: {color_acento}; font-weight: 600; font-size: 11px; letter-spacing: 0.06em; text-transform: uppercase;")
        header.addWidget(lbl)
        header.addStretch()
        badge = QLabel("0")
        badge.setProperty("class", "kanban-badge")
        badge.setStyleSheet(f"""
            QLabel[class="kanban-badge"] {{
                background: {color_acento};
                color: white;
                font-size: 10px;
                font-weight: 600;
                padding: 2px 6px;
                border-radius: 10px;
                min-width: 18px;
                text-align: center;
            }}
        """)
        badge.setAlignment(Qt.AlignCenter)
        header.addWidget(badge)
        frame.header_layout = header
        frame.badge = badge
        v.addLayout(header)

        lista = QListWidget()
        lista.setSelectionMode(QAbstractItemView.SingleSelection)
        lista.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lista.setStyleSheet(f"""
            QListWidget {{
                background: transparent;
                border: 1px solid {color_acento}40;
                border-radius: 6px;
                outline: none;
            }}
            QListWidget::item {{
                background: palette(base);
                border: 1px solid palette(mid);
                border-radius: 4px;
                padding: 8px 10px;
                margin: 2px;
                color: palette(text);
            }}
            QListWidget::item:selected {{
                background: palette(highlight);
                color: palette(highlighted-text);
                border-color: palette(highlight);
            }}
            QListWidget::item:hover:!selected {{
                background: palette(alternate-base);
            }}
        """)
        # The card shows more than the title: emit the task text kept in its data.
        lista.itemClicked.connect(lambda item: self.tarea_seleccionada.emit(
            item.data(Qt.UserRole) or item.text()))
        lista.itemDoubleClicked.connect(
            lambda item: self.tarea_editar.emit(int(item.data(Qt.UserRole + 1) or 0)))
        lista.setWordWrap(True)
        lista.setSpacing(1)
        v.addWidget(lista, 1)

        frame.lista = lista
        frame.color_acento = color_acento
        return frame

    def cargar(self, plan_obj):
        self._plan = plan_obj
        self._actualizar()

    def marcar_en_curso(self, tarea):
        """Highlights the task the loop is working on (None = none)."""
        tarea = (tarea or "").strip() or None
        if tarea != getattr(self, "_en_curso", None):
            self._en_curso = tarea
            self._actualizar()

    def _actualizar(self):
        for col in (self.col_pend, self.col_hecha, self.col_bloq):
            col.lista.clear()
            col.badge.setText("0")
        if not self._plan:
            return
        pend = hecha = bloq = 0
        lineas = (getattr(self._plan, "texto", "") or "").splitlines()
        for tarea in self._plan.tareas:
            item = QListWidgetItem(tarea["texto"])
            item.setData(Qt.UserRole, tarea["texto"])
            item.setData(Qt.UserRole + 1, tarea["linea"])
            criterio = _criterio_de(lineas, tarea["linea"])
            item.setToolTip(t("Line {linea}", linea=tarea["linea"])
                            + (f"\n\n{criterio}" if criterio else ""))
            if tarea["estado"] in ("pendiente", "bloqueada"):
                detalle = _detalle_tarjeta(criterio, (tarea.get("claves") or {}).get("peso", ""))
                if detalle:
                    item.setText(f"{tarea['texto']}\n{detalle}")
            # Visual states
            if tarea["estado"] == "pendiente":
                if getattr(self, "_en_curso", None) == tarea["texto"].strip():
                    from .temas import ACCENTO_CABINA
                    item.setText(t("▶ Now · {tarea}", tarea=tarea["texto"]))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                    item.setForeground(QColor(ACCENTO_CABINA))
                    item.setToolTip(t("The loop is working on this task"))
                    self.col_pend.lista.insertItem(0, item)
                else:
                    self.col_pend.lista.addItem(item)
                pend += 1
            elif tarea["estado"] == "hecha":
                # Visual strikethrough
                font = item.font()
                font.setStrikeOut(True)
                item.setFont(font)
                item.setForeground(Qt.gray)
                self.col_hecha.lista.addItem(item)
                hecha += 1
            elif tarea["estado"] == "bloqueada":
                # Red, same weight as the other columns (the column already says it).
                from .temas import DATOS_ERROR
                item.setForeground(QColor(DATOS_ERROR))
                self.col_bloq.lista.addItem(item)
                bloq += 1
            elif tarea["estado"] == "manual":
                # Listed with the pending ones, but the loop will not take it.
                item.setText(t("👤 For a person · {tarea}", tarea=tarea["texto"]))
                item.setForeground(Qt.gray)
                self.col_pend.lista.addItem(item)
        # An empty column says so instead of showing a blank box.
        for col, texto in ((self.col_pend, t("No pending tasks")),
                           (self.col_hecha, t("Nothing done yet")),
                           (self.col_bloq, t("No blocked tasks"))):
            if col.lista.count() == 0:
                vacio = QListWidgetItem(texto)
                vacio.setFlags(Qt.NoItemFlags)
                vacio.setForeground(Qt.gray)
                col.lista.addItem(vacio)
        # Update badges
        self.col_pend.badge.setText(str(pend))
        self.col_hecha.badge.setText(str(hecha))
        self.col_bloq.badge.setText(str(bloq))

    def clear(self):
        for col in (self.col_pend, self.col_hecha, self.col_bloq):
            col.lista.clear()
            col.badge.setText("0")


def abrir_editor_tarea(padre, ruta_plan, linea, al_guardar=None):
    """Opens the task editor for the task on `linea` of `ruta_plan`."""
    from .arbol import _conf_lanzamiento
    from .editor_tarea import DialogoTarea
    proyecto = os.path.dirname(os.path.abspath(ruta_plan))
    try:
        dialogo = DialogoTarea(ruta_plan, linea, proyecto, _conf_lanzamiento(proyecto), padre)
    except (OSError, ValueError) as e:
        QMessageBox.warning(padre, t("Edit task"), str(e))
        return
    if al_guardar:
        dialogo.guardado.connect(lambda _texto: al_guardar())
    dialogo.exec()


class PanelPlan(QWidget):
    """plan.md editor with task counter and Kanban view."""

    guardado = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._plan = None
        self._modificado = False
        self._huella_guardada = None

        v = QVBoxLayout(self)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)

        self.lbl_conteo = _LabelMuted("")
        v.addWidget(self.lbl_conteo)

        # Splitter: Kanban on top, editor below
        self.splitter = QSplitter(Qt.Vertical)
        self.splitter.setHandleWidth(4)
        self.splitter.setChildrenCollapsible(False)

        self.kanban = KanbanWidget()
        self.marcar_en_curso = self.kanban.marcar_en_curso
        self.kanban.tarea_seleccionada.connect(self._en_editor_seleccionar)
        self.kanban.tarea_editar.connect(self._editar_tarea)
        self.splitter.addWidget(self.kanban)

        self.editor = QPlainTextEdit()
        _fuente_monospace(self.editor)
        self.editor.textChanged.connect(self._actualizar_conteo)
        self.splitter.addWidget(self.editor)
        # The board is what you look at; the raw file is for editing.
        self.splitter.setSizes([560, 240])
        v.addWidget(self.splitter, 1)

        h = QHBoxLayout()
        h.setSpacing(8)
        b_recargar = _BtnGhost(t("Reload"))
        b_recargar.clicked.connect(lambda: self.cargar())
        b_guardar = _BtnPrimary(t("Save plan.md"))
        b_guardar.clicked.connect(self.guardar)
        b_cambios = _BtnGhost(t("Δ Changes…"))
        b_cambios.setToolTip(t("Changes by delta against ESPEC.md, for projects that already "
                               "exist"))
        b_cambios.clicked.connect(self._abrir_cambios)
        h.addWidget(b_cambios)
        h.addStretch()
        h.addWidget(b_recargar)
        h.addWidget(b_guardar)
        v.addLayout(h)

    def _editar_tarea(self, linea):
        """Task editor for the card on `linea`; the board reloads after it."""
        if not self._plan or not linea:
            return
        if self._modificado:
            QMessageBox.information(self, t("Edit task"),
                                    t("Save or reload plan.md first: it has unsaved changes."))
            return
        abrir_editor_tarea(self, self._plan.ruta, linea, lambda: self.cargar())

    def _abrir_cambios(self):
        if not self._plan:
            return
        from .dialogo_cambios import DialogoCambios
        DialogoCambios(os.path.dirname(self._plan.ruta), self,
                       al_cambiar_plan=lambda: self.cargar()).exec()

    def _en_editor_seleccionar(self, texto):
        """Scrolls the editor to the line of the task selected in Kanban."""
        if not self._plan:
            return
        for i, linea in enumerate(self.editor.toPlainText().splitlines(), 1):
            if texto in linea:
                cursor = self.editor.textCursor()
                cursor.movePosition(cursor.Start)
                for _ in range(i - 1):
                    cursor.movePosition(cursor.Down)
                self.editor.setTextCursor(cursor)
                self.editor.ensureCursorVisible()
                break

    def cargar(self, ruta=None):
        if ruta is not None:
            self._plan = plan.Plan(ruta) if ruta else None
        if not self._plan:
            self.clear()
            return
        if not self._plan.existe():
            self.editor.setPlainText(t(
                "# PLAN\n\n- [ ] your first task — criterion: ...\n"))
            self.lbl_conteo.setText(t("plan.md does not exist yet"))
            self.kanban.clear()
            self._modificado = False
            self._huella_guardada = None
            return
        self.editor.setPlainText(self._plan.cargar())
        self.kanban.cargar(self._plan)
        self._modificado = False
        self._huella_guardada = self._huella_plan()

    def _huella_plan(self):
        """(mtime, size) of plan.md on disk; None if it cannot be read."""
        if not self._plan:
            return None
        try:
            return (os.path.getmtime(self._plan.ruta),
                    os.path.getsize(self._plan.ruta))
        except OSError:
            return None

    def _recargar_si_cambio(self):
        """Reloads plan.md if it changed on disk; never overwrites unsaved edits."""
        if not self._plan or self._modificado:
            return
        huella = self._huella_plan()
        if huella is None or huella == self._huella_guardada:
            return
        self.editor.setPlainText(self._plan.cargar())
        self.kanban.cargar(self._plan)
        self._modificado = False
        self._huella_guardada = huella
        self.guardado.emit(self._plan.ruta)

    def guardar(self):
        if not self._plan:
            return
        self._plan.guardar(self.editor.toPlainText())
        self.lbl_conteo.setText(
            f"plan.md guardado ({self._plan.ruta})")
        self.kanban.cargar(self._plan)
        self._modificado = False
        self._huella_guardada = self._huella_plan()
        self.guardado.emit(self._plan.ruta)

    def clear(self):
        self.editor.clear()
        self.lbl_conteo.setText("")
        self.kanban.clear()

    def _actualizar_conteo(self):
        if not self._plan:
            return
        self._plan.texto = self.editor.toPlainText()
        self._modificado = True
        pend, hecho, bloqueada = self._plan.conteo()
        texto = t("Pending: {pend}   ·   Done: {hecho}   ·   "
                  "Blocked: {bloqueada}",
                  pend=pend, hecho=hecho, bloqueada=bloqueada)
        manuales = len(self._plan.manuales)
        if manuales:
            texto += "   ·   " + t("For a person: {n}", n=manuales)
        self.lbl_conteo.setText(texto)
        self.kanban._actualizar()


class PanelContexto(QWidget):
    """Project context (CONTEXTO.md): editor + auto-reload.

    The content is injected into the agent and reviewer as permanent context.
    """

    guardado = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ruta = None
        self._modificado = False
        self._huella_guardada = None

        v = QVBoxLayout(self)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)

        h = QHBoxLayout()
        lbl = QLabel(t("📋 Project context"))
        _fuente_ui(lbl)
        lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        h.addWidget(lbl)
        self.lbl_estado = _LabelMuted("")
        h.addWidget(self.lbl_estado)
        h.addStretch()
        self.lbl_apunte = _LabelMuted(
            t("Permanent context injected into the agent and reviewer "
              "before every task. Write architecture notes, constraints, "
              "decision logs, etc."))
        h.addWidget(self.lbl_apunte)
        v.addLayout(h)

        self.editor = QPlainTextEdit()
        _fuente_monospace(self.editor)
        self.editor.textChanged.connect(self._marcar_modificado)
        v.addWidget(self.editor, 1)

        h = QHBoxLayout()
        h.setSpacing(8)
        b_recargar = _BtnGhost(t("Reload"))
        b_recargar.clicked.connect(lambda: self.cargar())
        b_guardar = _BtnGhost(t("Save CONTEXTO.md"))
        b_guardar.clicked.connect(self.guardar)
        h.addStretch()
        h.addWidget(b_recargar)
        h.addWidget(b_guardar)
        v.addLayout(h)

    def _marcar_modificado(self):
        if self._ruta:
            self._modificado = True

    def cargar(self, ruta=None):
        if ruta is not None:
            self._ruta = ruta or None
        if not self._ruta:
            self.editor.clear()
            self.lbl_estado.setText("")
            return
        if not os.path.isfile(self._ruta):
            self.editor.setPlainText(
                t("# Project context — permanent notes\n\n"))
            self.lbl_estado.setText(t("CONTEXTO.md does not exist yet"))
            self._modificado = False
            self._huella_guardada = None
            return
        with open(self._ruta, encoding="utf-8", errors="replace") as f:
            self.editor.setPlainText(f.read())
        self._modificado = False
        self._huella_guardada = self._huella()
        self.lbl_estado.setText(self._ruta)

    def _huella(self):
        if not self._ruta:
            return None
        try:
            return (os.path.getmtime(self._ruta), os.path.getsize(self._ruta))
        except OSError:
            return None

    def _recargar_si_cambio(self):
        """Reloads CONTEXTO.md if it changed on disk; never overwrites unsaved edits."""
        if not self._ruta or self._modificado:
            return
        huella = self._huella()
        if huella is None or huella == self._huella_guardada:
            return
        with open(self._ruta, encoding="utf-8", errors="replace") as f:
            self.editor.setPlainText(f.read())
        self._modificado = False
        self._huella_guardada = huella
        self.lbl_estado.setText(t("🔄 reloaded ({ruta})", ruta=self._ruta))

    def guardar(self):
        if not self._ruta:
            return
        with open(self._ruta, "w", encoding="utf-8") as f:
            f.write(self.editor.toPlainText())
        self._modificado = False
        self._huella_guardada = self._huella()
        self.lbl_estado.setText(
            t("CONTEXTO.md saved ({ruta})", ruta=self._ruta))
        self.guardado.emit(self._ruta)


class PanelLecciones(QWidget):
    """Project memory (lecciones.md): editor + new lesson + auto-reload.

    The content is injected into the agent on every task (single correction of
    errors); dedalo also adds lessons when tasks get blocked.
    """

    guardado = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ruta = None
        self._modificado = False
        self._huella_guardada = None

        v = QVBoxLayout(self)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)

        h = QHBoxLayout()
        lbl = QLabel(t("🧠 Project memory"))
        _fuente_ui(lbl)
        lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        h.addWidget(lbl)
        self.lbl_estado = _LabelMuted("")
        h.addWidget(self.lbl_estado)
        h.addStretch()
        self.lbl_apunte = _LabelMuted(
            t("Injected into the agent before every task; it adds an entry "
              "automatically when a task gets blocked."))
        h.addWidget(self.lbl_apunte)
        v.addLayout(h)

        self.editor = QPlainTextEdit()
        _fuente_monospace(self.editor)
        self.editor.textChanged.connect(self._marcar_modificado)
        v.addWidget(self.editor, 1)

        h = QHBoxLayout()
        h.setSpacing(8)
        b_nueva = _BtnPrimary(t("＋ New lesson"))
        b_nueva.clicked.connect(self._nueva_leccion)
        b_recargar = _BtnGhost(t("Reload"))
        b_recargar.clicked.connect(lambda: self.cargar())
        b_guardar = _BtnGhost(t("Save lecciones.md"))
        b_guardar.clicked.connect(self.guardar)
        h.addWidget(b_nueva)
        h.addStretch()
        h.addWidget(b_recargar)
        h.addWidget(b_guardar)
        v.addLayout(h)

    def _marcar_modificado(self):
        if self._ruta:
            self._modificado = True

    def _nueva_leccion(self):
        """Appends a lesson template to the end of the editor and focuses it."""
        from datetime import datetime
        bloque = t(
            "\n## {fecha} — Brief lesson title\n"
            "- Symptom: what failed.\n"
            "- Cause: why it failed.\n"
            "- Prevention: what to do to avoid repeating it.\n",
            fecha=datetime.now().strftime("%Y-%m-%d %H:%M"))
        texto = self.editor.toPlainText()
        if texto and not texto.endswith("\n"):
            bloque = "\n" + bloque
        self.editor.appendPlainText(bloque.strip("\n"))
        cursor = self.editor.textCursor()
        cursor.movePosition(cursor.End)
        self.editor.setTextCursor(cursor)
        self.editor.ensureCursorVisible()
        self._modificado = True

    def cargar(self, ruta=None):
        if ruta is not None:
            self._ruta = ruta or None
        if not self._ruta:
            self.editor.clear()
            self.lbl_estado.setText("")
            return
        if not os.path.isfile(self._ruta):
            self.editor.setPlainText(
                t("# Lessons learned — project memory\n\n"))
            self.lbl_estado.setText(t("lecciones.md does not exist yet"))
            self._modificado = False
            self._huella_guardada = None
            return
        with open(self._ruta, encoding="utf-8", errors="replace") as f:
            self.editor.setPlainText(f.read())
        self._modificado = False
        self._huella_guardada = self._huella()
        self.lbl_estado.setText(self._ruta)

    def _huella(self):
        if not self._ruta:
            return None
        try:
            return (os.path.getmtime(self._ruta), os.path.getsize(self._ruta))
        except OSError:
            return None

    def _recargar_si_cambio(self):
        """Reloads lecciones.md if it changed on disk; never overwrites unsaved edits."""
        if not self._ruta or self._modificado:
            return
        huella = self._huella()
        if huella is None or huella == self._huella_guardada:
            return
        with open(self._ruta, encoding="utf-8", errors="replace") as f:
            self.editor.setPlainText(f.read())
        self._modificado = False
        self._huella_guardada = huella
        self.lbl_estado.setText(t("🔄 reloaded ({ruta})", ruta=self._ruta))

    def guardar(self):
        if not self._ruta:
            return
        with open(self._ruta, "w", encoding="utf-8") as f:
            f.write(self.editor.toPlainText())
        self._modificado = False
        self._huella_guardada = self._huella()
        self.lbl_estado.setText(
            t("lecciones.md saved ({ruta})", ruta=self._ruta))
        self.guardado.emit(self._ruta)


_TIPOS_INCIDENCIA = (("gate", "Gate / judge rejected"), ("revisor", "Reviewer"),
                     ("bloqueada", "Blocked tasks"), ("parada", "Stops (quota, baseline…)"),
                     ("otra", "Other"))
_COLOR_INCIDENCIA = {"gate": "#f59e0b", "revisor": "#3b82f6", "bloqueada": "#ef4444",
                     "parada": "#a855f7"}


def _grupo_incidencia(tipo):
    """Family of an incident type, for the filter and its colour."""
    if tipo.startswith("gate"):
        return "gate"
    if tipo.startswith("revisor"):
        return "revisor"
    if tipo in ("bloqueada", "protegidos_alterados"):
        return "bloqueada"
    if tipo.startswith("aborto") or tipo in ("baseline", "detenido"):
        return "parada"
    return "otra"


def _motivo_corto(motivo):
    """The reason without the gate's timing lines, on one line."""
    m = re.search(r"juez: criterio NO cumplido \((.*?)\)\s*(\[GATE\]|$)", motivo)
    if m:
        return t("judge: {razon}", razon=m.group(1))
    limpio = re.sub(r"\s*\[GATE\] ⏱ [^\[]*", "", motivo)
    return " ".join(limpio.split())[:300]


class PanelIncidencias(QWidget):
    """Loop incidents (incidencias.jsonl): failures and blocks, in a table.

    One JSON line per incident (ts, iteration, task, type, reason). The panel
    reloads itself when the file changes on disk, just like PanelLecciones.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ruta = None
        self._huella_guardada = None

        v = QVBoxLayout(self)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)

        h = QHBoxLayout()
        lbl = QLabel(t("⚠ Loop incidents"))
        _fuente_ui(lbl)
        lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        h.addWidget(lbl)
        self.lbl_estado = _LabelMuted("")
        h.addWidget(self.lbl_estado)
        h.addStretch()
        self.lbl_apunte = _LabelMuted(
            t("Failures, aborts and blocked tasks with their real reason."))
        h.addWidget(self.lbl_apunte)
        v.addLayout(h)

        # Filter by kind and text: a long run has dozens of incidents.
        f = QHBoxLayout()
        f.setSpacing(8)
        self.cmb_tipo = QComboBox()
        self.cmb_tipo.addItem(t("All kinds"), "")
        for clave, nombre in _TIPOS_INCIDENCIA:
            self.cmb_tipo.addItem(t(nombre), clave)
        self.cmb_tipo.currentIndexChanged.connect(lambda _i: self.cargar())
        self.txt_buscar = QLineEdit()
        self.txt_buscar.setPlaceholderText(t("Search task or reason…"))
        self.txt_buscar.setMaximumWidth(360)
        self.txt_buscar.textChanged.connect(lambda _t: self.cargar())
        f.addWidget(QLabel(t("Show:")))
        f.addWidget(self.cmb_tipo)
        f.addWidget(self.txt_buscar)
        f.addStretch()
        v.addLayout(f)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(
            [t("Time"), t("Iteration"), t("Task"), t("Type"), t("Reason")])
        self.tree.setColumnWidth(0, 130)
        self.tree.setColumnWidth(1, 70)
        self.tree.setColumnWidth(2, 260)
        self.tree.setColumnWidth(3, 150)
        self.tree.setColumnWidth(4, 700)
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionBehavior(QTreeWidget.SelectRows)
        self.tree.currentItemChanged.connect(self._ver_detalle)
        # The full reason of the selected incident, wrapped, under the table.
        self.detalle = QPlainTextEdit()
        self.detalle.setReadOnly(True)
        self.detalle.setPlaceholderText(t("Select an incident to read its full reason."))
        division = QSplitter(Qt.Vertical)
        division.addWidget(self.tree)
        division.addWidget(self.detalle)
        division.setSizes([520, 160])
        v.addWidget(division, 1)

        h = QHBoxLayout()
        h.setSpacing(8)
        b_recargar = _BtnGhost(t("Reload"))
        b_recargar.clicked.connect(lambda: self.cargar())
        h.addStretch()
        h.addWidget(b_recargar)
        v.addLayout(h)

    def cargar(self, ruta=None):
        if ruta is not None:
            self._ruta = ruta or None
        self.tree.clear()
        if not self._ruta or not os.path.isfile(self._ruta):
            self.lbl_estado.setText(t("incidencias.jsonl does not exist yet"))
            self._huella_guardada = None
            return
        try:
            with open(self._ruta, encoding="utf-8", errors="replace") as f:
                lineas = f.read().splitlines()
        except OSError:
            lineas = []
        n = 0
        for li in lineas:
            li = li.strip()
            if not li:
                continue
            try:
                d = json.loads(li)
            except ValueError:
                continue
            tipo = str(d.get("tipo", ""))
            motivo = str(d.get("motivo", ""))
            tarea = str(d.get("tarea", "") or "—")
            filtro = self.cmb_tipo.currentData()
            if filtro and _grupo_incidencia(tipo) != filtro:
                continue
            buscar = self.txt_buscar.text().strip().lower()
            if buscar and buscar not in (tarea + " " + motivo).lower():
                continue
            item = QTreeWidgetItem([
                str(d.get("ts", "")).replace("T", " ").rstrip("Z")[:16],
                str(d.get("iteracion", "")),
                tarea,
                tipo,
                _motivo_corto(motivo),
            ])
            item.setData(0, Qt.UserRole, motivo)
            item.setToolTip(4, motivo[:600])
            color = _COLOR_INCIDENCIA.get(_grupo_incidencia(tipo))
            if color:
                item.setForeground(3, QColor(color))
            self.tree.insertTopLevelItem(0, item)  # newest first
            n += 1
        self._huella_guardada = self._huella()
        self.lbl_estado.setText(
            t("{n} incident(s) · {ruta}", n=n, ruta=self._ruta))

    def _huella(self):
        if not self._ruta:
            return None
        try:
            return (os.path.getmtime(self._ruta), os.path.getsize(self._ruta))
        except OSError:
            return None

    def _ver_detalle(self, actual, _previo=None):
        if actual is None:
            self.detalle.clear()
            return
        texto = actual.data(0, Qt.UserRole) or ""
        # «[GATE] ⏱ …» timings are noise when reading why it failed.
        texto = re.sub(r"\s*\[GATE\] ⏱ [^\[]*", "", texto)
        self.detalle.setPlainText(
            f"{actual.text(2)} · {actual.text(3)} · {actual.text(0)}\n\n{texto.strip()}")

    def _recargar_si_cambio(self):
        """Reloads if incidencias.jsonl changed on disk (read-only)."""
        if not self._ruta:
            return
        huella = self._huella()
        if huella is None or huella == self._huella_guardada:
            return
        self.cargar()


class PanelMapa(QWidget):
    """Viewer for mapeo.txt (module -> test map)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ruta = None
        self._proyecto = None
        v = QVBoxLayout(self)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)

        self.lbl_estado = _LabelMuted(t("No project"))
        v.addWidget(self.lbl_estado)

        # The task tree is the project's progress view; mapeo.txt (for the
        # agents) stays one tab away.
        from .arbol import ArbolTareas
        self.pestanas = QTabWidget()
        self.arbol = ArbolTareas()
        self.arbol.tarea_editar.connect(self._editar_tarea)
        grafo_w = QWidget()
        gv = QVBoxLayout(grafo_w)
        gv.setContentsMargins(0, 6, 0, 0)
        gv.setSpacing(6)
        barra = QHBoxLayout()
        from .arbol import COLORES, ETIQUETAS, _nombres_estado
        nombres = _nombres_estado()
        leyenda = "   ".join(
            f"<span style='color:{COLORES[k]}'>■</span> {ETIQUETAS[k]} {nombres[k]}"
            for k in ("disponible", "en_curso", "hecha", "esperando", "bloqueada", "manual"))
        self.lbl_leyenda = QLabel(leyenda)
        self.lbl_leyenda.setTextFormat(Qt.RichText)
        self.lbl_leyenda.setToolTip(t("Hover a task to see its phase, what it needs, what it "
                                      "unlocks and which agent and model will run it. Click it "
                                      "to highlight its chain."))
        barra.addWidget(self.lbl_leyenda)
        barra.addStretch()
        for texto_b, ayuda, accion in (("−", t("Zoom out"), lambda: self.arbol.acercar(1 / 1.2)),
                                       ("+", t("Zoom in"), lambda: self.arbol.acercar(1.2)),
                                       (t("Fit"), t("Fit the whole graph"), self.arbol.ajustar)):
            b = _BtnGhost(texto_b)
            b.setToolTip(ayuda)
            b.setAccessibleName(ayuda)
            b.clicked.connect(accion)
            barra.addWidget(b)
        gv.addLayout(barra)
        gv.addWidget(self.arbol, 1)
        self.pestanas.addTab(grafo_w, t("🕸 Task graph"))
        self.editor = QPlainTextEdit()
        self.editor.setReadOnly(True)
        _fuente_monospace(self.editor)
        self.pestanas.addTab(self.editor, "mapeo.txt")
        v.addWidget(self.pestanas, 1)

        h = QHBoxLayout()
        h.setSpacing(8)
        b_recargar = _BtnGhost(t("Reload"))
        b_recargar.clicked.connect(lambda: self.cargar())
        b_regenerar = _BtnPrimary(t("🔄 Regenerate map"))
        b_regenerar.clicked.connect(self._regenerar)
        h.addStretch()
        h.addWidget(b_recargar)
        h.addWidget(b_regenerar)
        v.addLayout(h)

    def cargar(self, ruta=None, proyecto=None):
        if proyecto is not None:
            self._proyecto = proyecto
        elif ruta is None:
            self._proyecto = None
        if ruta is not None:
            self._ruta = ruta or None
        self.arbol.set_proyecto(self._proyecto or "")
        if not self._ruta or not os.path.isfile(self._ruta):
            self.editor.setPlainText(
                t("(mapeo.txt does not exist — press Regenerate)"))
            self.lbl_estado.setText(t("mapeo.txt not found"))
            return
        with open(self._ruta, encoding="utf-8", errors="replace") as f:
            self.editor.setPlainText(f.read())
        self.lbl_estado.setText(self._ruta)

    def _editar_tarea(self, linea):
        if not self._proyecto:
            return
        from . import rutas as _rutas
        plan = _rutas.proyecto_archivo(self._proyecto, "plan.md")
        abrir_editor_tarea(self, plan, linea, self.arbol.set_proyecto_actual)

    def _regenerar(self):
        if not self._ruta:
            return
        dir_proy = self._proyecto or os.path.dirname(self._ruta)
        try:
            mapeo.generar(dir_proy, self._ruta)
        except OSError as e:
            self.lbl_estado.setText(t("Error: {msg}", msg=str(e)[:120]))
            return
        self.cargar()
        self.lbl_estado.setText(
            t("mapeo.txt regenerated ({ruta})", ruta=self._ruta))


class PanelRevision(QWidget):
    """Panel to review the diff before committing: shows diff, Approve/Reject buttons."""

    aprobado = Signal()
    rechazado = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ruta_proyecto = None
        self._archivo_diff = None
        self._archivo_senal = None

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        # Header
        h = QHBoxLayout()
        h.setSpacing(8)
        self.lbl_titulo = QLabel(t("⏸ Pending review"))
        _fuente_ui(self.lbl_titulo)
        self.lbl_titulo.setStyleSheet("font-weight: 600; font-size: 13px;")
        h.addWidget(self.lbl_titulo)
        h.addStretch()
        self.lbl_tarea = _LabelMuted("")
        h.addWidget(self.lbl_tarea)
        v.addLayout(h)

        # Diff viewer
        self.txt_diff = QPlainTextEdit()
        self.txt_diff.setReadOnly(True)
        _fuente_monospace(self.txt_diff)
        v.addWidget(self.txt_diff, 1)

        # Buttons
        h = QHBoxLayout()
        h.setSpacing(8)
        self.b_aprobar = _BtnPrimary(t("✓ Approve and commit"))
        self.b_aprobar.clicked.connect(self._emitir_aprobado)
        self.b_rechazar = _BtnDanger(t("✗ Reject and retry"))
        self.b_rechazar.clicked.connect(self._pedir_motivo_rechazo)
        h.addWidget(self.b_aprobar)
        h.addWidget(self.b_rechazar)
        v.addLayout(h)

        self.setVisible(False)

    def mostrar_revision(self, ruta_proyecto, tarea, archivo_diff, archivo_senal):
        self._ruta_proyecto = ruta_proyecto
        self._archivo_diff = archivo_diff
        self._archivo_senal = archivo_senal
        self.lbl_tarea.setText(t("Task: {tarea}", tarea=tarea))
        try:
            with open(archivo_diff, encoding="utf-8") as f:
                self.txt_diff.setPlainText(f.read())
        except OSError:
            self.txt_diff.setPlainText(t("(could not read the diff)"))
        self.setVisible(True)

    def ocultar(self):
        self.setVisible(False)
        self._archivo_diff = None
        self._archivo_senal = None

    def _emitir_aprobado(self):
        if self._archivo_senal:
            _escribir_privado(self._archivo_senal, "APPROVE\n# origen=gui\n")
        self.aprobado.emit()
        self.ocultar()

    def _pedir_motivo_rechazo(self):
        motivo, ok = QInputDialog.getMultiLineText(
            self, t("Rejection reason"),
            t("Explain what the agent must fix (it will be injected into "
              "the next attempt):"))
        if ok and motivo.strip():
            if self._archivo_senal:
                _escribir_privado(
                    self._archivo_senal,
                    f"REJECT\n{motivo.strip()}\n# origen=gui\n")
            self.rechazado.emit(motivo.strip())
            self.ocultar()


class PanelEjecucion(QWidget):
    """Launch options, loop control and live output."""

    iniciar = Signal()
    detener = Signal()
    gate = Signal()
    modelos_modificados = Signal()
    refrescar_modelos = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)

        # Internal scroll: the options readjust (and can scroll) if
        # the window is short; with enough height they span the full width.
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        contenido = QWidget()
        contenido.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        scroll.setWidget(contenido)

        # ===== COCKPIT: fixed header (status, progress, pipeline, buttons) =====
        self.b_iniciar = _BtnPrimary(t("▶ Start loop"))
        self.b_iniciar.clicked.connect(self.iniciar)
        self.b_detener = _BtnDanger(t("■ Stop"))
        self.b_detener.clicked.connect(self.detener)
        self.b_detener.setEnabled(False)
        self.b_gate = _BtnGhost(t("Run gate"))
        self.b_gate.setToolTip(t("Run the project's checks now, without an agent"))
        self.b_gate.clicked.connect(self.gate)
        self.cabina = CabinaLoop((self.b_iniciar, self.b_detener, self.b_gate))
        self.pipeline = self.cabina.pipeline

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(8)
        raiz.addWidget(self.cabina)
        raiz.addWidget(scroll, 1)

        v = QVBoxLayout(contenido)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)

        # ===== ZONE 1: LAUNCH OPTIONS =====
        grupo = QGroupBox(t("Launch options"))
        g = QGridLayout(grupo)
        g.setSpacing(8)
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        g.setContentsMargins(12, 12, 12, 12)

        def add_field(row, label_text, widget, placeholder=""):
            lbl = QLabel(label_text)
            _fuente_ui(lbl)
            g.addWidget(lbl, row, 0)
            if placeholder:
                widget.setPlaceholderText(placeholder)
            g.addWidget(widget, row, 1)

        def _llenar_combo_agente(cmb_cli):
            """Fills the combo with whatever is on the machine right now.

            An agent installed but WITHOUT A SESSION is shown marked and
            disabled: choosing it would abort the loop on the first iteration.
            """
            operativo = modelos.agentes_operativos()
            detectados = modelos.agentes_instalados()
            previo = cmb_cli.currentData()
            cmb_cli.blockSignals(True)
            cmb_cli.clear()
            if operativo:
                cmb_cli.addItem(
                    t("auto → {agente}", agente=operativo[0]), "auto")
                for a in detectados:
                    sin_sesion = modelos.sesion_agente(a) is False
                    etiqueta = (t("{agente} (no login)", agente=a)
                                if sin_sesion else a)
                    cmb_cli.addItem(etiqueta, a)
                    idx = cmb_cli.count() - 1
                    if sin_sesion:
                        # Disable only the item: the combo remains
                        # usable, but that agent cannot be chosen.
                        cmb_cli.model().item(idx).setEnabled(False)
                        cmb_cli.setItemData(
                            idx, t("{agente}: installed but no session started",
                                   agente=a),
                            Qt.ToolTipRole)
                cmb_cli.setCurrentIndex(0)
            else:
                cmb_cli.addItem(t("auto (no agents with session)"), "auto")
            cmb_cli.setToolTip(t(
                "Installed: {inst}\nWith session: {ses}\n"
                "Models: choose a model supported by the selected CLI",
                inst=((", ".join(detectados)) or t("none")),
                ses=((", ".join(operativo)) or t("none"))))
            cmb_cli.blockSignals(False)
            # Respect the selection if it still exists after filling.
            if previo and previo != "auto":
                idx = cmb_cli.findData(previo)
                if idx > 0 and cmb_cli.model().item(idx).isEnabled():
                    cmb_cli.setCurrentIndex(idx)
            return cmb_cli

        def contenedor_agente(selector):
            """Agent row = CLI combo + model selector in a single widget.

            The combo only offers INSTALLED agents (plus "auto"), so it never
            lets you pick one that doesn't exist. The model selector is enabled
            for every CLI; the engine translates provider/model identifiers.
            """
            h = QHBoxLayout()
            h.setSpacing(8)
            cmb_cli = QComboBox()
            _llenar_combo_agente(cmb_cli)
            cmb_cli.setSizeAdjustPolicy(
                QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cmb_cli.setMinimumContentsLength(10)
            cmb_cli.currentIndexChanged.connect(
                lambda _i, s=selector, c=cmb_cli: _sincronizar_modelo(s, c))
            h.addWidget(cmb_cli, 0)
            h.addWidget(selector, 1)
            w = QWidget()
            w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            w.setLayout(h)
            _sincronizar_modelo(selector, cmb_cli)
            self._llenar_agente = _llenar_combo_agente
            return w, cmb_cli

        add_field(0, t("Until (HH:MM, empty = no limit):"),
                  self._crear_lineedit(cfg.LAUNCH_DEFECTO["hasta"], t("e.g. 22:00")))
        self.txt_hasta = g.itemAtPosition(0, 1).widget()

        add_field(1, t("Max iterations (0 = automatic):"),
                  self._crear_lineedit(str(cfg.LAUNCH_DEFECTO["iteraciones"])))
        self.txt_iter = g.itemAtPosition(1, 1).widget()

        self.cmb_padre = QComboBox()
        self.cmb_padre.setEditable(True)
        self.cmb_padre.setInsertPolicy(QComboBox.NoInsert)
        self.cmb_padre.setPlaceholderText(
            cfg.LAUNCH_DEFECTO["padre"] or t("base branch"))
        add_field(2, t("Parent (base branch):"), self.cmb_padre)
        self.cmb_padre.setCurrentText(cfg.LAUNCH_DEFECTO["padre"])
        self.cmb_padre.currentTextChanged.connect(self.modelos_modificados)

        w_agente, self.cmb_agente_cli = contenedor_agente(
            SelectorModelo(proveedores=PROVEEDORES_CATALOGO))
        add_field(3, t("Agent + Model (task):"), w_agente)
        self.cmb_agente = g.itemAtPosition(3, 1).widget().layout().itemAt(1).widget()
        self.cmb_agente.currentTextChanged.connect(self.modelos_modificados)
        self.cmb_agente_cli.currentTextChanged.connect(self.modelos_modificados)

        w_revisor, self.cmb_revisor_cli = contenedor_agente(
            SelectorModelo(proveedores=PROVEEDORES_CATALOGO))
        add_field(4, t("Agent + Model (reviewer):"), w_revisor)
        self.cmb_revisor = g.itemAtPosition(4, 1).widget().layout().itemAt(1).widget()
        self.cmb_revisor.currentTextChanged.connect(self.modelos_modificados)
        self.cmb_revisor_cli.currentTextChanged.connect(self.modelos_modificados)

        # Project to work on (target branch of the work; editable: allows
        # typing a branch that doesn't exist yet, NoInsert).
        self.cmb_trabajo = QComboBox()
        self.cmb_trabajo.setEditable(True)
        self.cmb_trabajo.setInsertPolicy(QComboBox.NoInsert)
        self.cmb_trabajo.setPlaceholderText(
            cfg.LAUNCH_DEFECTO["padre"] or t("work branch"))
        add_field(5, t("Project to work on (branch):"), self.cmb_trabajo)
        self.cmb_trabajo.setCurrentText(cfg.LAUNCH_DEFECTO["trabajo"])
        self.cmb_trabajo.currentTextChanged.connect(self.modelos_modificados)

        b_modelos = _BtnGhost(t("↻ Refresh models"))
        b_modelos.clicked.connect(self.refrescar_modelos)
        g.addWidget(b_modelos, 8, 0, 1, 2, Qt.AlignLeft)

        self.lbl_net = _LabelStatus("", "info")
        g.addWidget(self.lbl_net, 9, 0, 1, 2)

        self.lbl_modelos = _LabelMuted("")
        g.addWidget(self.lbl_modelos, 10, 0, 1, 2)

        self.chk_dual = QCheckBox(t(
            "Dual gate: the reviewer requires VERDICT: PASS before commit"))
        self.chk_dual.setChecked(cfg.LAUNCH_DEFECTO["dual"])
        g.addWidget(self.chk_dual, 11, 0, 1, 2)

        # Out of quota: wait for the provider's reset, and/or go on with the
        # next agent of a fallback chain (empty = none).
        cuota = QWidget()
        hc = QHBoxLayout(cuota)
        hc.setContentsMargins(0, 0, 0, 0)
        hc.setSpacing(10)
        self.chk_reanudar = QCheckBox(t("Wait for the quota and go on alone"))
        self.chk_reanudar.setToolTip(t(
            "When the quota runs out, the loop sleeps until the reset time the provider "
            "gives and goes on; if it is still out, the waits grow."))
        hc.addWidget(self.chk_reanudar)
        hc.addSpacing(18)
        hc.addWidget(QLabel(t("If it runs out, go on with:")))
        self.cmb_respaldo_cli = QComboBox()
        self.cmb_respaldo_cli.addItem(t("nobody (stop or wait)"), "")
        for agente in ("claude", "codex", "opencode"):
            self.cmb_respaldo_cli.addItem(agente, agente)
        self.cmb_respaldo_cli.setToolTip(t(
            "Fallback agent: when the task agent is out of quota the run goes on at once "
            "with this one, which gets the half-done work."))
        hc.addWidget(self.cmb_respaldo_cli)
        self.txt_respaldo_modelo = QLineEdit()
        self.txt_respaldo_modelo.setPlaceholderText(t("model (empty = the agent's)"))
        self.txt_respaldo_modelo.setMaximumWidth(260)
        hc.addWidget(self.txt_respaldo_modelo)
        hc.addStretch()
        self.cmb_respaldo_cli.currentIndexChanged.connect(
            lambda _i: self.txt_respaldo_modelo.setEnabled(bool(self.cmb_respaldo_cli.currentData())))
        self.txt_respaldo_modelo.setEnabled(False)
        g.addWidget(cuota, 12, 0, 1, 2)

        add_field(13, t("Max budget (USD, 0 = no limit):"),
                  self._crear_lineedit(str(cfg.LAUNCH_DEFECTO["costo_max"])))
        self.txt_costo_max = g.itemAtPosition(13, 1).widget()

        add_field(14, t("Estimated cost per task (USD):"),
                  self._crear_lineedit(str(cfg.LAUNCH_DEFECTO["costo_iter"])))
        self.txt_costo_iter = g.itemAtPosition(14, 1).widget()

        self.chk_push = QCheckBox(t("--push at the end"))
        self.chk_push.setChecked(cfg.LAUNCH_DEFECTO["push"])
        g.addWidget(self.chk_push, 15, 0, 1, 2)

        self.chk_revision_manual = QCheckBox(t(
            "Review diff manually before each commit (pauses the loop)"))
        self.chk_revision_manual.setChecked(False)
        g.addWidget(self.chk_revision_manual, 16, 0, 1, 2)

        self.chk_aislar = QCheckBox(t("Isolate agents and gate (sandbox, closed network)"))
        self.chk_aislar.setToolTip(t(
            "bubblewrap on Linux, or Podman/Docker with an image: only the repo copy is "
            "mounted, the rest of your home is hidden and the network only reaches the "
            "model provider and the package registries."))
        g.addWidget(self.chk_aislar, 17, 0, 1, 2)
        self.txt_red_permitida = QLineEdit()
        self.txt_red_permitida.setPlaceholderText(t(
            "package registries (default) — comma-separated hosts, *.domain allowed"))
        self.txt_red_permitida.setToolTip(t(
            "Hosts the isolated agents and gate may reach besides the model provider. "
            "Empty = the default package registries (npm, PyPI, crates.io, Go, GitHub)."))
        g.addWidget(QLabel(t("Isolated network:")), 18, 0)
        g.addWidget(self.txt_red_permitida, 18, 1)

        self.spin_agentes = QSpinBox()
        self.spin_agentes.setRange(1, 8)
        self.spin_agentes.setValue(1)
        self.spin_agentes.setToolTip(t(
            "Experimental: ready tasks run at once, each in its own copy. 1 = in a row "
            "(as always). Plans without depende: always run in a row."))
        g.addWidget(QLabel(t("Agents at once (experimental):")), 19, 0)
        g.addWidget(self.spin_agentes, 19, 1)
        self.cmb_compilacion = QComboBox()
        self.cmb_compilacion.addItem(t("shared build dir"), "compartida")
        self.cmb_compilacion.addItem(t("build dir per lane"), "propia")
        g.addWidget(QLabel(t("Builds:")), 20, 0)
        g.addWidget(self.cmb_compilacion, 20, 1)
        self.txt_grupo = QLineEdit()
        self.txt_grupo.setPlaceholderText(t("empty = working alone"))
        self.txt_grupo.setToolTip(t(
            "Group work: your GitHub user. Dédalo skips tasks with another responsable: and "
            "reserves a free one in main (pull, commit, push) before starting it."))
        g.addWidget(QLabel(t("GitHub user (group work):")), 21, 0)
        g.addWidget(self.txt_grupo, 21, 1)
        self.chk_modo_pr = QCheckBox(t("PR mode: open a pull request per task and wait for its CI"))
        g.addWidget(self.chk_modo_pr, 22, 0, 1, 2)
        self.b_escenarios = QPushButton(t("🔒 Hidden test scenarios…"))
        self.b_escenarios.setToolTip(t(
            "Acceptance scripts the agents never see; the gate only tells them how many "
            "failed. They live in .dedalo/escenarios of your folder."))
        self.b_escenarios.clicked.connect(self._abrir_escenarios)
        g.addWidget(self.b_escenarios, 24, 0, 1, 2)

        # Fields as wide as what they hold, not the whole window: a time, a
        # count or a price in a 1400 px box was hard to scan.
        for campo, ancho in ((self.txt_hasta, 130), (self.txt_iter, 130),
                             (self.txt_costo_max, 150), (self.txt_costo_iter, 150),
                             (self.cmb_padre, 360), (self.cmb_trabajo, 360),
                             (self.spin_agentes, 130), (self.cmb_compilacion, 260),
                             (self.txt_grupo, 360), (self.txt_red_permitida, 560),
                             (w_agente, 900), (w_revisor, 900)):
            campo.setMaximumWidth(ancho)
            g.setAlignment(campo, Qt.AlignLeft | Qt.AlignVCenter)
        # Labels take what they need; the field column takes the rest.
        g.setColumnStretch(0, 0)
        g.setColumnStretch(1, 1)

        # Expert mode (Settings): these rows stay hidden until it is on, or
        # until the project already uses one of them.
        self._filas_avanzadas = []
        for fila in (14, 17, 18, 19, 20, 21, 22, 24):
            for col in (0, 1):
                item = g.itemAtPosition(fila, col)
                if item and item.widget() and item.widget() not in self._filas_avanzadas:
                    self._filas_avanzadas.append(item.widget())
        self._experto = False
        self.lbl_experto = QLabel(t("More options (parallel agents, isolation, group work, PR "
                                    "mode…) in Settings → Expert mode."))
        self.lbl_experto.setWordWrap(True)
        self.lbl_experto.setProperty("secondary", True)
        g.addWidget(self.lbl_experto, 23, 0, 1, 2)
        self._mostrar_avanzados(False)


        v.addWidget(grupo)

        # ===== TASKS: agent and weight per task, written into plan.md =====
        from .lista_tareas import ListaTareas
        grupo_tareas = QGroupBox(t("Tasks"))
        vt = QVBoxLayout(grupo_tareas)
        self.lista_tareas = ListaTareas()
        self.lista_tareas.setMinimumHeight(220)
        vt.addWidget(self.lista_tareas)
        v.addWidget(grupo_tareas)

        # ===== GATE TEMPLATES (the start/stop buttons live in the cockpit) =====
        h_ctrl = QHBoxLayout()
        h_ctrl.setSpacing(8)
        h_ctrl.addWidget(QLabel(t("Gate templates:")))
        self.cmb_gate_templates = QComboBox()
        self.cmb_gate_templates.setEditable(True)
        self.cmb_gate_templates.setInsertPolicy(QComboBox.NoInsert)
        self.cmb_gate_templates.setToolTip(
            t("Comma-separated list of gate templates (web, python, rust, go, etc.). "
              "History saves last 5 per project."))
        # Apply on selection (activated) or when editing finishes (Enter/focus
        # out) -- NOT on currentTextChanged: that fires per keystroke and would
        # reinstall templates and rebuild the combo while the user is typing.
        self.cmb_gate_templates.activated.connect(
            lambda _i: self._cambiar_gate_templates(
                self.cmb_gate_templates.currentText()))
        self.cmb_gate_templates.lineEdit().editingFinished.connect(
            lambda: self._cambiar_gate_templates(
                self.cmb_gate_templates.currentText()))
        h_ctrl.addWidget(self.cmb_gate_templates, 1)
        self.b_gate_auto = _BtnGhost(t("Auto-detect"))
        self.b_gate_auto.setToolTip(t("Detect stacks from project files and apply templates"))
        self.b_gate_auto.clicked.connect(self._auto_detect_gate_templates)
        h_ctrl.addWidget(self.b_gate_auto)
        self.b_gate_edit = _BtnGhost(t("Edit templates…"))
        self.b_gate_edit.setToolTip(t("Open checklist to pick templates"))
        self.b_gate_edit.clicked.connect(self._editar_gate_templates)
        h_ctrl.addWidget(self.b_gate_edit)
        h_ctrl.addStretch()
        v.addLayout(h_ctrl)

        # Diff review panel (hidden by default)
        self.panel_revision = PanelRevision()
        self.panel_revision.setVisible(False)
        v.addWidget(self.panel_revision)

    def _crear_lineedit(self, texto, placeholder=""):
        le = QLineEdit(texto)
        le.setPlaceholderText(placeholder)
        _fuente_ui(le)
        return le

    def actualizar_ramas(self, ruta):
        """Fills the 'Padre' and 'Proyecto a trabajar' combos with the repo's
        real branches (git).

        Keeps the current selection; also allows typing a branch that doesn't
        exist yet (NoInsert). On any git failure it leaves the combos as they
        were.
        """
        if not ruta:
            return
        for cmb in (self.cmb_padre, self.cmb_trabajo):
            actual = cmb.currentText()
            ramas = []
            try:
                out = subprocess.run(
                    ["git", "-C", ruta, "for-each-ref",
                     "--format=%(refname:short)", "refs/heads"],
                    capture_output=True, text=True, timeout=6)
                if out.returncode == 0:
                    ramas = [r for r in out.stdout.splitlines() if r.strip()]
            except (OSError, subprocess.SubprocessError):
                ramas = []
            cmb.blockSignals(True)
            cmb.clear()
            cmb.addItems(ramas)
            if actual:
                cmb.setCurrentText(actual)
            cmb.blockSignals(False)

    # -------- Gate templates --------

    def _cargar_gate_templates(self, ruta):
        """Populates the combo with current selection + history."""
        if not ruta:
            self.cmb_gate_templates.blockSignals(True)
            self.cmb_gate_templates.clear()
            self.cmb_gate_templates.blockSignals(False)
            return
        # No marker (older install): show what the gate really runs instead
        # of claiming `python`.
        sel = (plantillas.plantillas_de(ruta)
               or plantillas.plantillas_instaladas(ruta))
        texto = ",".join(sel) if sel else t("default (python/backend)")
        # Load history from QSettings (per project)
        from PySide6.QtCore import QSettings
        settings = QSettings("dedalo", "panel")
        key = f"gate_history/{ruta}"
        historial = settings.value(key, [])
        if isinstance(historial, str):
            historial = [historial]
        # Build combo items: current selection first, then history
        items = [texto] + [h for h in historial if h != texto][:4]
        self.cmb_gate_templates.blockSignals(True)
        self.cmb_gate_templates.clear()
        self.cmb_gate_templates.addItems(items)
        self.cmb_gate_templates.setCurrentIndex(0)
        self.cmb_gate_templates.blockSignals(False)

    def _guardar_en_historial(self, ruta, texto):
        """Saves selection to history (max 5 per project)."""
        from PySide6.QtCore import QSettings
        settings = QSettings("dedalo", "panel")
        key = f"gate_history/{ruta}"
        historial = settings.value(key, [])
        if isinstance(historial, str):
            historial = [historial]
        if texto in historial:
            historial.remove(texto)
        historial.insert(0, texto)
        settings.setValue(key, historial[:5])

    def _cambiar_gate_templates(self, texto=None):
        """Applies a comma/space separated template list typed or selected.

        Idempotent: does nothing when the normalized selection already matches
        the installed one (so leaving the field does not rewrite files).
        """
        if not getattr(self, "_proyecto_actual", None):
            return
        texto = (texto if texto is not None
                 else self.cmb_gate_templates.currentText()) or ""
        actuales = plantillas.plantillas_de(self._proyecto_actual)
        if texto.strip().lower() == "auto":
            seleccion = plantillas.detectar_stacks(self._proyecto_actual) or ["python"]
        else:
            partes = [p.strip() for p in re.split(r"[,\s]+", texto) if p.strip()]
            disponibles = set(plantillas.disponibles())
            seleccion = [p for p in partes if p in disponibles]
        if not seleccion:
            return
        if set(seleccion) == set(actuales):
            return
        plantillas.instalar(self._proyecto_actual, seleccion)
        self._guardar_en_historial(self._proyecto_actual, ",".join(seleccion))
        self._cargar_gate_templates(self._proyecto_actual)

    def _auto_detect_gate_templates(self):
        """Detects stacks and applies them."""
        if not hasattr(self, "_proyecto_actual") or not self._proyecto_actual:
            return
        detectados = plantillas.detectar_stacks(self._proyecto_actual)
        if not detectados:
            detectados = ["python"]
        plantillas.instalar(self._proyecto_actual, detectados)
        texto = ",".join(detectados)
        self._guardar_en_historial(self._proyecto_actual, texto)
        self._cargar_gate_templates(self._proyecto_actual)

    def _editar_gate_templates(self):
        """Opens the checklist dialog with current selection pre-marked."""
        if not hasattr(self, "_proyecto_actual") or not self._proyecto_actual:
            return
        sel = plantillas.plantillas_de(self._proyecto_actual)
        dialogo = DialogoPlantillas(self, plantillas.disponibles(), pre_seleccionadas=sel)
        if dialogo.exec() == QDialog.Accepted:
            nueva = dialogo.seleccion()
            if nueva:
                plantillas.instalar(self._proyecto_actual, nueva)
            else:
                plantillas.instalar(self._proyecto_actual, ["python"])
            texto = ",".join(nueva) if nueva else "python"
            self._guardar_en_historial(self._proyecto_actual, texto)
            self._cargar_gate_templates(self._proyecto_actual)

    def cargar_proyecto(self, ruta):
        """Called by the window when a project is loaded."""
        self._proyecto_ruta = ruta or ""
        self._proyecto_actual = ruta
        self._cargar_gate_templates(ruta)
        self.lista_tareas.set_plan(rutas.proyecto_archivo(ruta, "plan.md") if ruta else "")

    # ---------- API for the window ----------

    def config(self):
        return {
            "hasta": self.txt_hasta.text().strip(),
            "padre": self.cmb_padre.currentText().strip(),
            "trabajo": self.cmb_trabajo.currentText().strip(),
            "push": self.chk_push.isChecked(),
            "iteraciones": int(_numero(self.txt_iter.text(),
                                        cfg.LAUNCH_DEFECTO["iteraciones"],
                                        int, minimo=0)),
            "agente_cli": self.cmb_agente_cli.currentData() or "auto",
            "agente": self.cmb_agente.currentText(),
            "revisor_cli": self.cmb_revisor_cli.currentData() or "auto",
            "revisor": self.cmb_revisor.currentText(),
            "dual": self.chk_dual.isChecked(),
            "reanudar_tras_cuota": self.chk_reanudar.isChecked(),
            # The window edits the first agent of the chain; the rest (set from
            # the MCP or the file) is kept as it was.
            "respaldo": ([{"agente_cli": self.cmb_respaldo_cli.currentData(),
                           "agente": self.txt_respaldo_modelo.text().strip()}]
                         + list(getattr(self, "_respaldo_resto", []))
                         if self.cmb_respaldo_cli.currentData() else []),
            "revision_manual": self.chk_revision_manual.isChecked(),
            "aislar": self.chk_aislar.isChecked(),
            "max_agentes": self.spin_agentes.value(),
            "modo_pr": self.chk_modo_pr.isChecked(),
            "grupo_usuario": re.sub(r"[^\w-]", "", self.txt_grupo.text().strip().lstrip("@")),
            "compilacion": self.cmb_compilacion.currentData() or "compartida",
            "red_permitida": lista_hosts(self.txt_red_permitida.text()),
            "costo_max": _numero(self.txt_costo_max.text(),
                                 cfg.LAUNCH_DEFECTO["costo_max"], float),
            "costo_iter": _numero(self.txt_costo_iter.text(),
                                  cfg.LAUNCH_DEFECTO["costo_iter"], float),
        }

    def aplicar_config(self, conf):
        """Fills the widgets with the project's saved configuration.

        Blocks signals so it doesn't trigger saves during loading.
        """
        c = dict(cfg.LAUNCH_DEFECTO)
        c.update(conf or {})
        previo = self.signalsBlocked()
        self.blockSignals(True)
        self.txt_hasta.setText(c.get("hasta") or "")
        self.txt_iter.setText(str(c["iteraciones"]))
        self.cmb_padre.setCurrentText(c.get("padre") or "")
        self.cmb_trabajo.setCurrentText(c.get("trabajo") or "")
        self.cmb_agente_cli.setCurrentText(
            c.get("agente_cli") or cfg.AGENTE_DEFECTO)
        self.cmb_agente.setCurrentText(c.get("agente") or "")
        self.cmb_revisor_cli.setCurrentText(
            c.get("revisor_cli") or cfg.AGENTE_DEFECTO)
        self.cmb_revisor.setCurrentText(c.get("revisor") or "")
        self.chk_dual.setChecked(bool(c.get("dual")))
        self.chk_reanudar.setChecked(bool(c.get("reanudar_tras_cuota")))
        respaldo = c.get("respaldo") or []
        primero = respaldo[0] if isinstance(respaldo, list) and respaldo and \
            isinstance(respaldo[0], dict) else {}
        self.cmb_respaldo_cli.setCurrentIndex(
            max(0, self.cmb_respaldo_cli.findData(primero.get("agente_cli", ""))))
        self.txt_respaldo_modelo.setText(str(primero.get("agente") or ""))
        self._respaldo_resto = [e for e in respaldo[1:] if isinstance(e, dict)] \
            if isinstance(respaldo, list) else []
        self.txt_respaldo_modelo.setEnabled(bool(primero.get("agente_cli")))
        self.chk_push.setChecked(bool(c.get("push")))
        self.chk_revision_manual.setChecked(bool(c.get("revision_manual")))
        self.chk_aislar.setChecked(bool(c.get("aislar")))
        usa_avanzadas = bool(c.get("aislar")
                             or int(c.get("max_agentes") or 1) > 1 or c.get("grupo_usuario")
                             or c.get("modo_pr"))
        try:
            self.spin_agentes.setValue(max(1, min(8, int(c.get("max_agentes") or 1))))
        except (TypeError, ValueError):
            self.spin_agentes.setValue(1)
        self.txt_grupo.setText(str(c.get("grupo_usuario") or ""))
        self.chk_modo_pr.setChecked(bool(c.get("modo_pr")))
        i = self.cmb_compilacion.findData(c.get("compilacion") or "compartida")
        self.cmb_compilacion.setCurrentIndex(max(0, i))
        red = c.get("red_permitida")
        self.txt_red_permitida.setText(", ".join(red) if isinstance(red, list) else "")
        self.txt_costo_max.setText(
            str(c.get("costo_max", cfg.LAUNCH_DEFECTO["costo_max"])))
        self.txt_costo_iter.setText(
            str(c.get("costo_iter", cfg.LAUNCH_DEFECTO["costo_iter"])))
        self.blockSignals(previo)

        self._mostrar_avanzados(self._experto or usa_avanzadas)

    def _abrir_escenarios(self):
        """Opens (creating it with an example) the hidden scenarios folder."""
        if not getattr(self, "_proyecto_ruta", ""):
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from . import escenarios
        QDesktopServices.openUrl(QUrl.fromLocalFile(escenarios.crear_ejemplo(self._proyecto_ruta)))

    def set_experto(self, activo):
        """Settings → Expert mode: show or hide the advanced launch options."""
        self._experto = bool(activo)
        self._mostrar_avanzados(self._experto or any(
            w.isChecked() for w in (self.chk_aislar, self.chk_modo_pr))
                                 or self.spin_agentes.value() > 1
                                 or bool(self.txt_grupo.text().strip()))

    def _mostrar_avanzados(self, visibles):
        for w in self._filas_avanzadas:
            w.setVisible(visibles)
        self.lbl_experto.setVisible(not visibles)
    def nota_net(self, ok):
        if ok is None:
            self.lbl_net.setText(t("Checking internet…"))
            self.lbl_net.setProperty("status", "info")
        elif ok:
            self.lbl_net.setText(t("🟢 Internet: OK"))
            self.lbl_net.setProperty("status", "success")
        else:
            self.lbl_net.setText(t(
                "🔴 Internet: NO CONNECTION — AI models won't respond"))
            self.lbl_net.setProperty("status", "error")
        self.lbl_net.style().unpolish(self.lbl_net)
        self.lbl_net.style().polish(self.lbl_net)

    def info_modelos(self, nmodelos, nprov):
        self.lbl_modelos.setText(
            f"{nmodelos} modelos · {nprov} proveedores de opencode cargados")
        # Auto-hide after 3 seconds
        QTimer.singleShot(3000, lambda: self.lbl_modelos.clear())

    def aplicar_modelos(self, seleccion):
        self.cmb_agente.setCurrentText(seleccion.get("tarea") or "")
        self.cmb_revisor.setCurrentText(seleccion.get("revisor") or "")
        if seleccion.get("agente_cli"):
            self.cmb_agente_cli.setCurrentText(seleccion["agente_cli"])
        if seleccion.get("revisor_cli"):
            self.cmb_revisor_cli.setCurrentText(seleccion["revisor_cli"])

    def refrescar_agentes(self):
        """Re-lists the agents (after the background session probe).

        Keeps the current selection if the agent is still usable and, if it
        isn't, leaves the combo on "auto".
        """
        for combo, modelo in ((self.cmb_agente_cli, self.cmb_agente),
                              (self.cmb_revisor_cli, self.cmb_revisor)):
            self._llenar_agente(combo)
            _sincronizar_modelo(modelo, combo)

    def modelos_seleccion(self):
        return {
            "tarea": self.cmb_agente.currentText(),
            "revisor": self.cmb_revisor.currentText(),
            "agente_cli": self.cmb_agente_cli.currentData() or "auto",
            "revisor_cli": self.cmb_revisor_cli.currentData() or "auto",
        }

    def navegador_config(self):
        """The context navigator was removed; kept so callers stay simple."""
        return {"activo": False, "modelo": ""}

    def agregar_catalogo(self, etiquetas):
        self.cmb_agente.addItems(etiquetas)
        self.cmb_revisor.addItems(etiquetas)

    def establecer_running(self, corriendo):
        self.b_iniciar.setEnabled(not corriendo)
        self.b_detener.setEnabled(corriendo)
        self.sincronizar_botones()

    def sincronizar_botones(self):
        """Only the button that makes sense is shown: Start or Stop."""
        parar = self.b_detener.isEnabled()
        self.b_detener.setVisible(parar)
        self.b_iniciar.setVisible(not parar)

    def revision_manual_activa(self):
        return self.chk_revision_manual.isChecked()


class PanelGit(QWidget):
    """Branch, git status, recent commits and visual rollback.

    The git commands run on a background thread (Trabajo).
    """

    revertir_commit = Signal(str)  # sha
    limpiar_git = Signal()  # request: ensure .gitignore + stop tracking framework

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ruta = None
        self._worker = None

        v = QVBoxLayout(self)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)

        h = QHBoxLayout()
        h.setSpacing(8)
        self.lbl_rama = QLabel("")
        _fuente_ui(self.lbl_rama)
        self.lbl_rama.setStyleSheet("font-weight: 500;")
        b_limpiar = _BtnGhost(t("🧹 Framework out of git"))
        b_limpiar.clicked.connect(self.limpiar_git.emit)
        b_limpiar.setToolTip(t(
            "Adds Dédalo's block to the project's .gitignore and stops "
            "tracking the framework files (they stay on disk)"))
        b_ref = _BtnGhost(t("Refresh"))
        b_ref.clicked.connect(lambda: self.cargar())
        # One revert action for the selected commit (also on right click),
        # instead of a «Revert» button repeated on every row.
        self.b_revertir = _BtnGhost(t("↩ Revert selected commit…"))
        self.b_revertir.setToolTip(t("Undoes the change (creates a new commit)"))
        self.b_revertir.setEnabled(False)
        self.b_revertir.clicked.connect(self._revertir_seleccionado)
        h.addWidget(self.lbl_rama)
        h.addStretch()
        h.addWidget(self.b_revertir)
        h.addWidget(b_limpiar)
        h.addWidget(b_ref)
        v.addLayout(h)

        # TreeWidget for commits with a Revert button
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([t("SHA"), t("Message"), t("Author"), t("Date")])
        self.tree.setColumnWidth(0, 90)
        self.tree.setColumnWidth(1, 640)
        self.tree.setColumnWidth(2, 160)
        self.tree.setColumnWidth(3, 120)
        self.tree.setRootIsDecorated(False)
        self.tree.itemSelectionChanged.connect(
            lambda: self.b_revertir.setEnabled(bool(self.tree.selectedItems())))
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu_commit)
        _fuente_monospace(self.tree)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionBehavior(QTreeWidget.SelectRows)
        v.addWidget(self.tree, 1)

    def _consulta_git(self):
        ruta = self._ruta
        if not ruta:
            return None

        def run(cmd):
            try:
                out = subprocess.run(cmd, cwd=ruta, capture_output=True,
                                     text=True, timeout=cfg.TIMEOUT_GIT)
                return out.stdout.strip()
            except Exception:
                return ""

        rama = run(["git", "branch", "--show-current"])
        status = run(["git", "status", "--short"])
        # All commits in the repo (last 30), from any branch, so that
        # the "revert: ..." ones created by the ↩ Revert button show up too.
        log = run([
            "git", "log", "--oneline", "--all", "-30",
            "--format=%H|%s|%an|%ad", "--date=short",
        ])

        return (rama, status, log)

    def _git_listo(self, datos):
        if not datos:
            self.tree.clear()
            self.lbl_rama.setText("")
            return
        rama, status, log = datos
        self.lbl_rama.setText(
            t("Branch: {rama}", rama=rama) if rama else t("Branch: —"))

        # Clear the tree
        self.tree.clear()

        # Parse the log and create items with a revert button
        if log:
            for linea in log.splitlines():
                if not linea.strip():
                    continue
                parts = linea.split("|", 3)
                if len(parts) < 4:
                    continue
                sha, msg, autor, fecha = parts
                item = QTreeWidgetItem([sha[:8], msg, autor, fecha])
                item.setData(0, Qt.UserRole, sha)  # full SHA in role
                item.setToolTip(1, msg)
                self.tree.addTopLevelItem(item)

        # Status in the tooltip of the first item or the label
        if status:
            self.tree.setToolTip(f"Status:\n{status}")

    def _revertir_seleccionado(self):
        items = self.tree.selectedItems()
        if items:
            self.revertir_commit.emit(items[0].data(0, Qt.UserRole))

    def _menu_commit(self, punto):
        item = self.tree.itemAt(punto)
        if not item:
            return
        from PySide6.QtWidgets import QApplication, QMenu
        self.tree.setCurrentItem(item)
        menu = QMenu(self.tree)
        sha = item.data(0, Qt.UserRole)
        copiar = menu.addAction(t("Copy SHA"))
        menu.addSeparator()
        revertir = menu.addAction(t("↩ Revert this commit…"))
        elegido = menu.exec(self.tree.viewport().mapToGlobal(punto))
        if elegido is revertir:
            self.revertir_commit.emit(sha)
        elif elegido is copiar:
            QApplication.clipboard().setText(sha)

    def cargar(self, ruta=None):
        if ruta is not None:
            self._ruta = ruta
        if not self._ruta:
            self.tree.clear()
            self.lbl_rama.setText("")
            return
        if self._worker and self._worker.isRunning():
            return
        w = Trabajo(self._consulta_git)
        w.conectar(self._git_listo)
        w.liberar(self, "_worker")
        self._worker = w
        w.start()


class PanelSeguridad(QWidget):
    """Push notifications (Telegram, Discord, WhatsApp)."""

    guardar_ajustes = Signal(dict)

    def __init__(self, seguridad, webhooks_config, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)

        # Notifications (the thermal shutdown was removed in Dédalo 3)
        self.tabs = QTabWidget()
        # A single tab only adds a header: the bar shows when there are more.
        self.tabs.tabBar().setVisible(False)
        v.addWidget(self.tabs, 1)

        # --- Notifications tab (Webhooks) ---
        self.panel_webhooks = PanelWebhooks(webhooks_config)
        self.panel_webhooks.guardado.connect(self._webhooks_guardado)
        self.tabs.addTab(self.panel_webhooks, t("🔔 Notifications"))

    def _webhooks_guardado(self, config: dict):
        """Re-emits the full signal with security + webhooks"""
        self.guardar_ajustes.emit({
            "seguridad": self.ajustes(),
            "webhooks": config,
        })

    def ajustes(self):
        return {}

    def aplicar_config(self, seguridad, webhooks=None):
        """Fills the controls with the active project's configuration."""
        if webhooks is not None:
            self.panel_webhooks.aplicar_config(webhooks)

    def _emitir_ajustes(self):
        # Only security; webhooks are emitted separately
        self.guardar_ajustes.emit({
            "seguridad": self.ajustes(),
            "webhooks": self.panel_webhooks.obtener_config(),
        })


class PanelLogs(QWidget):
    """Dedicated logs tab: Loop + Gate in a vertical splitter with headers."""

    abrir_detalle = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)

        # Main vertical splitter
        self.splitter = QSplitter(Qt.Vertical)
        self.splitter.setHandleWidth(6)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStyleSheet("""
            QSplitter::handle { background: transparent; }
            QSplitter::handle:hover { background: palette(highlight); }
        """)

        # ---- LOOP (top) ----
        self.loop_container = self._crear_panel_log(
            t("Loop output (live progress)"),
            "loop"
        )
        self.panel_loop = self.loop_container.log_widget
        self.splitter.addWidget(self.loop_container)

        # ---- GATE (bottom) ----
        self.gate_container = self._crear_panel_log(
            t("Gate output"),
            "gate"
        )
        self.panel_gate = self.gate_container.log_widget
        self.gate_container.setMaximumHeight(300)
        self.splitter.addWidget(self.gate_container)

        # Initial 70/30 proportion
        self.splitter.setSizes([500, 200])
        v.addWidget(self.splitter, 1)
        # The agent's full text lives in .dedalo/estado/iter_<run>_<n>.md.
        self.b_detalle = QPushButton(t("📄 Open the last iteration's detail"))
        self.b_detalle.clicked.connect(self.abrir_detalle.emit)
        v.addWidget(self.b_detalle, 0, Qt.AlignLeft)

    def _crear_panel_log(self, titulo, tipo):
        """Creates a container with header + log widget."""
        container = QWidget()
        container.log_widget = PanelTarea()
        container.log_widget._colores_carril = ColoresCarril(container.log_widget.document())
        _fuente_monospace(container.log_widget)
        container.log_widget.setLineWrapMode(QPlainTextEdit.NoWrap)

        layout = QVBoxLayout(container)
        layout.setSpacing(4)
        layout.setContentsMargins(0, 0, 0, 0)

        # Header (always visible, only the log_widget collapses)
        header = QHBoxLayout()
        header.setSpacing(8)
        header.setContentsMargins(0, 0, 0, 0)

        lbl = QLabel(titulo)
        _fuente_ui(lbl)
        lbl.setStyleSheet("font-weight: 600; font-size: 12px; letter-spacing: 0.04em; text-transform: uppercase; color: palette(mid);")
        header.addWidget(lbl)
        header.addStretch()

        b_limpiar = _BtnGhost(t("🗑 Clear"))
        b_limpiar.setToolTip(t("Clear output"))
        b_limpiar.clicked.connect(lambda: container.log_widget.clear())
        header.addWidget(b_limpiar)

        b_copiar = _BtnGhost(t("📋 Copy"))
        b_copiar.setToolTip(t("Copy everything to clipboard"))
        b_copiar.clicked.connect(lambda: (container.log_widget.selectAll(), container.log_widget.copy()))
        header.addWidget(b_copiar)

        b_maximizar = _BtnGhost("⛶")
        b_maximizar.setToolTip(t("Collapse/expand panel"))
        b_maximizar.setFixedWidth(28)
        b_maximizar.clicked.connect(
            lambda checked=False, _tipo=tipo: self._toggle_maximizar(_tipo))
        header.addWidget(b_maximizar)

        layout.addLayout(header)
        layout.addWidget(container.log_widget, 1)

        container.log_widget = container.log_widget
        container.tipo = tipo
        return container

    def _toggle_maximizar(self, tipo):
        """Collapses/expands only the log_widget, the header stays visible."""
        idx = 0 if tipo == "loop" else 1
        w = self.splitter.widget(idx)
        log = w.log_widget
        if log.isVisible():
            self._tam_prev = list(self.splitter.sizes())
            log.hide()
            return
        log.show()
        prev = getattr(self, "_tam_prev", None)
        if prev and sum(prev) > 0:
            self.splitter.setSizes(prev)
        else:
            total = sum(self.splitter.sizes())
            if idx == 0:
                self.splitter.setSizes([int(total * 0.7), int(total * 0.3)])
            else:
                self.splitter.setSizes([int(total * 0.3), int(total * 0.7)])
