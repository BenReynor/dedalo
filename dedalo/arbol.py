"""Task tree of the Map section: tasks as nodes joined by their dependencies.

Drawn from plan.md only (`depende:`, no new keys). Plans without dependencies
are shown as one column per phase. States at a glance: locked by its
dependencies, available, in progress, done, blocked [B] and for a person [M].
"""

import os
import re

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

from . import grafo, rutas, temas
from .i18n import t

ANCHO, ALTO, SEP_X, SEP_Y = 230, 54, 70, 22
COLORES = {
    "hecha": "#16a34a", "disponible": "#2563eb", "en_curso": "#f59e0b",
    "bloqueada": "#dc2626", "manual": "#7c3aed", "esperando": "#6b7280",
}
ETIQUETAS = {
    "hecha": "✔", "disponible": "▶", "en_curso": "⏳", "bloqueada": "⛔",
    "manual": "👤", "esperando": "🔒",
}


def disposicion(texto, en_curso=""):
    """[{id, titulo, estado, col, fila}] and edges [(de, a)] for the tree."""
    v = grafo.validar(texto)
    tareas = v["tareas"]
    por_id = {x["id"]: x for x in tareas}
    if grafo.con_dependencias(texto) and not v["errores"]:
        columna = {x["id"]: v["pisos"].get(x["id"], 0) for x in tareas}
        aristas = [(d, x["id"]) for x in tareas for d in x["depende"] if d in por_id]
    else:
        fases = []
        for x in tareas:
            if x["fase"] not in fases:
                fases.append(x["fase"])
        columna = {x["id"]: fases.index(x["fase"]) for x in tareas}
        aristas = []
    filas, nodos = {}, []
    for x in tareas:
        col = columna[x["id"]]
        estado = x["estado"]
        if estado == "pendiente":
            listo = all(por_id[d]["estado"] == "hecha" for d in v["necesita"].get(x["id"], ()))
            estado = "en_curso" if x["titulo"] == en_curso else ("disponible" if listo else "esperando")
        nodos.append({"id": x["id"], "titulo": x["titulo"], "estado": estado, "col": col,
                      "fila": filas.get(col, 0)})
        filas[col] = filas.get(col, 0) + 1
    return nodos, sorted(set(aristas))


def tarea_en_curso(ruta_proyecto):
    """Title of the task the latest run is working on, or ""."""
    try:
        with open(rutas.log(ruta_proyecto), encoding="utf-8", errors="replace") as f:
            texto = f.read()[-20000:]
    except OSError:
        return ""
    if re.search(r"== DEDALO FINALIZADO|ABORTADO:", texto[texto.rfind("== Iteración"):]):
        return ""
    m = re.findall(r"== Iteración \d+: (.*?) \(rama", texto)
    return m[-1] if m else ""


class ArbolTareas(QGraphicsView):
    """Zoomable, draggable view of the task tree; refreshes on its own.

    `tarea_pulsada(id)` fires on a click (not a drag) on a task."""

    tarea_pulsada = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.proyecto = ""
        self._firma = None
        self._tema = ""
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refrescar)
        self._timer.start(2000)

    def set_tema(self, nombre):
        """Draws with the theme's background, text, font and state colours."""
        self._tema = nombre or ""
        self._firma = None
        self.refrescar()

    def _estilo(self):
        if not self._tema:
            return dict(COLORES), None, None, "#9ca3af", ""
        c = temas._qss_variables(self._tema)
        colores = dict(COLORES, hecha=c["status_success"], disponible=c["action_primary"],
                       en_curso=c["status_warning"], bloqueada=c["status_error"],
                       esperando=c["text_tertiary"])
        fuente = temas.forma_tema(self._tema).get("fuente_ui", "")
        return colores, QColor(c["bg_app"]), QColor(c["text_primary"]), c["text_tertiary"], fuente

    def set_proyecto(self, ruta):
        self.proyecto = ruta or ""
        self._firma = None
        self.refrescar()

    def mousePressEvent(self, evento):  # noqa: N802 - Qt API
        self._pulsado_en = evento.position().toPoint()
        super().mousePressEvent(evento)

    def mouseReleaseEvent(self, evento):  # noqa: N802 - Qt API
        super().mouseReleaseEvent(evento)
        inicio = getattr(self, "_pulsado_en", None)
        punto = evento.position().toPoint()
        if inicio is None or (punto - inicio).manhattanLength() > 6:
            return  # it was a drag
        for item in self.items(punto):
            tid = item.data(0)
            if tid:
                self.tarea_pulsada.emit(str(tid))
                return

    def wheelEvent(self, evento):  # noqa: N802 - Qt API
        factor = 1.15 if evento.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)

    def refrescar(self):
        plan = rutas.proyecto_archivo(self.proyecto, "plan.md") if self.proyecto else ""
        try:
            with open(plan, encoding="utf-8") as f:
                texto = f.read()
            mtime = os.path.getmtime(plan)
        except OSError:
            texto, mtime = "", 0
        en_curso = tarea_en_curso(self.proyecto) if self.proyecto else ""
        firma = (mtime, en_curso)
        if firma == self._firma:
            return
        self._firma = firma
        self.dibujar(*disposicion(texto, en_curso))

    def dibujar(self, nodos, aristas):
        escena = self.scene()
        escena.clear()
        colores, fondo_escena, color_texto, color_linea, familia = self._estilo()
        escena.setBackgroundBrush(QBrush(fondo_escena) if fondo_escena else QBrush())
        if not nodos:
            vacio = escena.addText(t("No tasks in plan.md yet"))
            if color_texto:
                vacio.setDefaultTextColor(color_texto)
            return
        pos = {n["id"]: QPointF(n["col"] * (ANCHO + SEP_X), n["fila"] * (ALTO + SEP_Y))
               for n in nodos}
        estado = {n["id"]: n["estado"] for n in nodos}
        for de, a in aristas:
            if de in pos and a in pos:
                hecha = estado.get(de) == "hecha"
                pen = QPen(QColor(colores["hecha"] if hecha else color_linea), 3 if hecha else 1.5)
                p1 = pos[de] + QPointF(ANCHO, ALTO / 2)
                p2 = pos[a] + QPointF(0, ALTO / 2)
                escena.addLine(p1.x(), p1.y(), p2.x(), p2.y(), pen)
        fuente = QFont(familia) if familia else QFont()
        fuente.setPointSize(7 if familia == "Press Start 2P" else 9)
        for n in nodos:
            color = QColor(colores[n["estado"]])
            fondo = QColor(color)
            fondo.setAlpha(40 if n["estado"] == "esperando" else 70)
            rect = QRectF(pos[n["id"]], pos[n["id"]] + QPointF(ANCHO, ALTO))
            caja = escena.addRect(rect, QPen(color, 2.5 if n["estado"] == "en_curso" else 1.5),
                                  QBrush(fondo))
            caja.setData(0, n["id"])
            texto = n["titulo"] if len(n["titulo"]) <= 34 else n["titulo"][:33] + "…"
            item = escena.addText(f"{ETIQUETAS[n['estado']]} {texto}", fuente)
            item.setPos(rect.topLeft() + QPointF(6, 6))
            if color_texto:
                item.setDefaultTextColor(color_texto)
            item.setTextWidth(ANCHO - 12)
            item.setToolTip(f"{n['titulo']}\n{n['id']} · {n['estado']}")
            item.setData(0, n["id"])
        self.setSceneRect(escena.itemsBoundingRect().adjusted(-20, -20, 20, 20))
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
