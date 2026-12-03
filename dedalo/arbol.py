"""Task graph of the Map section: a live view of how the plan advances.

Drawn from plan.md (`depende:`, `peso:`, `agente:`/`modelo:`, `criterio:`) and
the latest run in progreso.log. Tasks are nodes; a dependency is a curved
arrow, so branches that meet in one task are visible ("two go up into one").
Plans without dependencies run in file order: one column per phase, joined by
a dashed «then» arrow. Hovering a node tells its phase, state, what it waits
for and unlocks, and which agent/model will run it; clicking it highlights its
chain (what it needs and what it opens). States: locked by its dependencies,
available, in progress (animated), done, blocked [B] and for a person [M].
"""

import html
import json
import os
import re

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

from . import grafo, rutas, temas
from .i18n import t

ANCHO, ALTO, SEP_X, SEP_Y = 250, 66, 90, 18
CABECERA = 40  # room above the columns for the phase / step captions
COLORES = {
    "hecha": "#16a34a", "disponible": "#2563eb", "en_curso": "#f59e0b",
    "bloqueada": "#dc2626", "manual": "#7c3aed", "esperando": "#6b7280",
}
ETIQUETAS = {
    "hecha": "✔", "disponible": "▶", "en_curso": "⏳", "bloqueada": "⛔",
    "manual": "👤", "esperando": "🔒",
}


def _nombres_estado():
    return {
        "hecha": t("Done"), "disponible": t("Ready to start"), "en_curso": t("In progress"),
        "bloqueada": t("Blocked"), "manual": t("For a person"),
        "esperando": t("Waiting for its dependencies"),
    }


def _detalles(texto):
    """{line: {peso, agente, modelo, criterio}} of every task in plan.md."""
    lineas = texto.splitlines()
    out = {}
    for i, linea in enumerate(lineas):
        if not re.match(r"^- \[.\] ", linea):
            continue
        d = {}
        for sig in lineas[i + 1:i + 12]:
            if not sig.strip():
                continue
            if not re.match(r"[ \t]", sig) or re.match(r"^\s*- \[.\] ", sig):
                break
            m = re.match(r"^[ \t]+(peso|agente|modelo|criterio):[ \t]*(.*?)\s*$", sig)
            if m:
                d[m.group(1)] = m.group(2)
        out[i + 1] = d
    return out


def disposicion(texto, en_curso=""):
    """Nodes [{id, titulo, estado, col, fila, fase, linea, depende, peso, agente,
    modelo, criterio}] and edges [(de, a)] for the graph.

    `en_curso` is a title or a collection of titles (several lanes at once)."""
    curso = {en_curso} if isinstance(en_curso, str) else set(en_curso or ())
    v = grafo.validar(texto)
    tareas = v["tareas"]
    por_id = {x["id"]: x for x in tareas}
    detalles = _detalles(texto)
    con_deps = grafo.con_dependencias(texto) and not v["errores"]
    if con_deps:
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
            estado = "en_curso" if x["titulo"] in curso else ("disponible" if listo else "esperando")
        det = detalles.get(x.get("linea"), {})
        nodos.append({"id": x["id"], "titulo": x["titulo"], "estado": estado, "col": col,
                      "fila": filas.get(col, 0), "fase": x.get("fase", ""),
                      "linea": x.get("linea", 0),
                      "depende": [d for d in v["necesita"].get(x["id"], ()) if d in por_id],
                      "peso": det.get("peso", ""), "agente": det.get("agente", ""),
                      "modelo": det.get("modelo", ""), "criterio": det.get("criterio", "")})
        filas[col] = filas.get(col, 0) + 1
    return nodos, sorted(set(aristas))


def tarea_en_curso(ruta_proyecto):
    """Title of the task the latest run is working on, or ""."""
    titulos = tareas_en_curso(ruta_proyecto)
    return titulos[0] if titulos else ""


def tareas_en_curso(ruta_proyecto):
    """Titles being worked on now (one per open lane), newest run only."""
    try:
        with open(rutas.log(ruta_proyecto), encoding="utf-8", errors="replace") as f:
            texto = f.read()[-40000:]
    except OSError:
        return []
    inicio = texto.rfind("== DEDALO INICIADO")
    run = texto[inicio:] if inicio >= 0 else texto
    try:
        from .carriles import en_curso_del_log
        abiertas = [c["tarea"] for c in en_curso_del_log(run)]
    except Exception:  # noqa: BLE001 - a log we cannot read is "nothing running"
        abiertas = []
    if abiertas:
        return abiertas
    if re.search(r"== DEDALO FINALIZADO|ABORTADO:", run[run.rfind("== Iteración"):]):
        return []
    m = re.findall(r"== Iteración \d+: (.*?) \(rama", run)
    return m[-1:] if m else []


def _conf_lanzamiento(ruta_proyecto):
    """The project's launch options (agent/model per role and per weight)."""
    try:
        from . import proyectos
        # cargar() is already {name: {ruta, …}}.
        for nombre, info in (proyectos.cargar() or {}).items():
            if isinstance(info, dict) and os.path.normpath(info.get("ruta", "")) == \
                    os.path.normpath(ruta_proyecto):
                conf = proyectos.leer_config_proyecto(nombre) or {}
                return dict(conf.get("lanzamiento") or {})
    except Exception:  # noqa: BLE001 - no registry: the graph still draws
        pass
    return {}


def agente_de(nodo, conf):
    """(agent CLI, model) that will run this task: its own keys, then its
    weight's mapping (`pesos`), then the project's task agent."""
    pesos = conf.get("pesos") or {}
    if isinstance(pesos, str):
        try:
            pesos = json.loads(pesos)
        except ValueError:
            pesos = {}
    por_peso = pesos.get(nodo.get("peso", "")) or {}
    cli = nodo.get("agente") or por_peso.get("agente_cli") or conf.get("agente_cli") or "auto"
    modelo = nodo.get("modelo") or por_peso.get("agente") or conf.get("agente") or ""
    return cli, modelo


def orden_en_columnas(nodos, aristas):
    """Rows inside each column ordered by their parents' rows (fewer crossings)."""
    padres = {}
    for de, a in aristas:
        padres.setdefault(a, []).append(de)
    fila = {n["id"]: n["fila"] for n in nodos}
    for col in sorted({n["col"] for n in nodos}):
        de_col = [n for n in nodos if n["col"] == col]
        if col > 0 and aristas:
            def peso(n):
                ps = [fila[p] for p in padres.get(n["id"], []) if p in fila]
                return sum(ps) / len(ps) if ps else fila[n["id"]]
            de_col.sort(key=lambda n: (peso(n), n["fila"]))
            for i, n in enumerate(de_col):
                fila[n["id"]] = i
    return fila


class ArbolTareas(QGraphicsView):
    """Zoomable, draggable live graph of the plan; refreshes on its own.

    `tarea_pulsada(id)` fires on a click (not a drag) on a task."""

    tarea_pulsada = Signal(str)
    tarea_editar = Signal(int)  # plan.md line of the task double-clicked

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.TextAntialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setViewportUpdateMode(QGraphicsView.BoundingRectViewportUpdate)
        self.proyecto = ""
        self._firma = None
        self._tema = ""
        self._conf = {}
        self._seleccion = ""
        self._ultimo = ([], [])
        self._animados = []  # (item, kind) redrawn by the pulse timer
        self._fase_anim = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refrescar)
        self._timer.start(2000)
        self._pulso = QTimer(self)
        self._pulso.timeout.connect(self._latir)
        self._pulso.start(90)

    # ----- data -----

    def set_tema(self, nombre):
        """Draws with the theme's background, text, font and state colours."""
        self._tema = nombre or ""
        self._firma = None
        self.refrescar()

    def _estilo(self):
        if not self._tema:
            return dict(COLORES), None, None, "#9ca3af", "", "#1f2937", "#9ca3af"
        c = temas._qss_variables(self._tema)
        # «Ready» must not share the accent with «in progress» (amber themes).
        colores = dict(COLORES, hecha=c["status_success"], disponible=c["status_info"],
                       en_curso=c["status_warning"], bloqueada=c["status_error"],
                       esperando=c["text_tertiary"])
        fuente = temas.forma_tema(self._tema).get("fuente_ui", "")
        return (colores, QColor(c["bg_app"]), QColor(c["text_primary"]), c["text_tertiary"],
                fuente, c["bg_panel"], c["text_secondary"])

    def set_proyecto(self, ruta):
        self.proyecto = ruta or ""
        self._conf = _conf_lanzamiento(self.proyecto) if self.proyecto else {}
        self._firma = None
        self._seleccion = ""
        self.refrescar()

    def set_proyecto_actual(self):
        """Redraws now (after an edit) keeping the project and selection."""
        self._firma = None
        self.refrescar()

    def refrescar(self):
        plan = rutas.proyecto_archivo(self.proyecto, "plan.md") if self.proyecto else ""
        try:
            with open(plan, encoding="utf-8") as f:
                texto = f.read()
            mtime = os.path.getmtime(plan)
        except OSError:
            texto, mtime = "", 0
        en_curso = tuple(tareas_en_curso(self.proyecto)) if self.proyecto else ()
        firma = (mtime, en_curso, self._seleccion)
        if firma == self._firma:
            return
        self._firma = firma
        self.dibujar(*disposicion(texto, en_curso))

    # ----- interaction -----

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
                self._seleccion = "" if self._seleccion == str(tid) else str(tid)
                self.dibujar(*self._ultimo)
                self.tarea_pulsada.emit(str(tid))
                return
        if self._seleccion:  # a click on empty space clears the highlight
            self._seleccion = ""
            self.dibujar(*self._ultimo)

    def mouseDoubleClickEvent(self, evento):  # noqa: N802 - Qt API
        punto = evento.position().toPoint()
        lineas = {n["id"]: n.get("linea", 0) for n in self._ultimo[0]}
        for item in self.items(punto):
            tid = item.data(0)
            if tid and lineas.get(str(tid)):
                self.tarea_editar.emit(int(lineas[str(tid)]))
                return
        super().mouseDoubleClickEvent(evento)

    def wheelEvent(self, evento):  # noqa: N802 - Qt API
        factor = 1.15 if evento.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)

    def ajustar(self):
        """Fits the whole graph in the view."""
        rect = self.scene().itemsBoundingRect()
        if not rect.isNull():
            self.fitInView(rect, Qt.KeepAspectRatio)

    def acercar(self, factor=1.2):
        self.scale(factor, factor)

    def _latir(self):
        """In-progress tasks pulse; edges into them flow."""
        if not self._animados:
            return
        self._fase_anim = (self._fase_anim + 1) % 40
        for item, tipo in self._animados:
            pen = item.pen()
            if tipo == "borde":
                pen.setWidthF(2.0 + 1.6 * abs(20 - self._fase_anim) / 20)
            else:
                pen.setDashOffset(-self._fase_anim * 0.6)
            item.setPen(pen)

    # ----- drawing -----

    def _cadena(self, aristas):
        """Ids related to the selected task: everything it needs and opens."""
        sel = self._seleccion
        if not sel:
            return set()
        arriba, abajo = {}, {}
        for de, a in aristas:
            arriba.setdefault(a, set()).add(de)
            abajo.setdefault(de, set()).add(a)
        visto = {sel}
        for vecinos in (arriba, abajo):
            pila = [sel]
            while pila:
                n = pila.pop()
                for m in vecinos.get(n, ()):
                    if m not in visto:
                        visto.add(m)
                        pila.append(m)
        return visto

    def _tooltip(self, n, titulos, abre):
        nombres = _nombres_estado()
        cli, modelo = agente_de(n, self._conf)
        escalado = self._conf.get("modelo_escalado", "")
        filas = [f"<b>{html.escape(n['titulo'])}</b>"]
        if n.get("fase"):
            filas.append(f"{t('Phase')}: {html.escape(n['fase'])}")
        filas.append(f"{t('State')}: {nombres.get(n['estado'], n['estado'])}")
        if n.get("depende"):
            filas.append(f"{t('Needs')}: "
                         + html.escape(", ".join(titulos.get(d, d) for d in n["depende"])))
        if abre:
            filas.append(f"{t('Unlocks')}: " + html.escape(", ".join(abre)))
        if n.get("peso"):
            filas.append(f"{t('Weight')}: {html.escape(n['peso'])}")
        quien = f"{cli} · {modelo}" if modelo else cli
        if n["estado"] != "hecha":
            filas.append(f"{t('Will use')}: {html.escape(quien)}")
            if escalado:
                filas.append(f"{t('If it resists')}: {html.escape(escalado)}")
        if n.get("criterio"):
            crit = n["criterio"] if len(n["criterio"]) <= 320 else n["criterio"][:320] + "…"
            filas.append(f"<i>{html.escape(crit)}</i>")
        filas.append(f"<span style='color:gray'>{html.escape(n['id'])} · "
                     f"{t('line')} {n.get('linea', 0)} · {t('double click to edit')}</span>")
        return "<div style='max-width:420px'>" + "<br>".join(filas) + "</div>"

    def dibujar(self, nodos, aristas):
        self._ultimo = (nodos, aristas)
        self._animados = []
        escena = self.scene()
        escena.clear()
        (colores, fondo_escena, color_texto, color_linea, familia, fondo_nodo,
         color_sub) = self._estilo()
        escena.setBackgroundBrush(QBrush(fondo_escena) if fondo_escena else QBrush())
        if not nodos:
            vacio = escena.addText(t("No tasks in plan.md yet"))
            if color_texto:
                vacio.setDefaultTextColor(color_texto)
            return
        fila = orden_en_columnas(nodos, aristas)
        altura_col = {}
        for n in nodos:
            altura_col[n["col"]] = altura_col.get(n["col"], 0) + 1
        alto_max = max(altura_col.values())

        centrar = bool(aristas)

        def punto(n):
            # Graph: short columns centred against the tallest one, so the
            # branches read as a tree. File order: columns start at the top.
            desfase = (alto_max - altura_col[n["col"]]) * (ALTO + SEP_Y) / 2 if centrar else 0
            return QPointF(n["col"] * (ANCHO + SEP_X),
                           CABECERA + desfase + fila[n["id"]] * (ALTO + SEP_Y))

        pos = {n["id"]: punto(n) for n in nodos}
        estado = {n["id"]: n["estado"] for n in nodos}
        titulos = {n["id"]: n["titulo"] for n in nodos}
        abre = {}
        for de, a in aristas:
            abre.setdefault(de, []).append(titulos.get(a, a))
        cadena = self._cadena(aristas)
        fuente = QFont(familia) if familia else QFont()
        pequena = 7 if familia == "Press Start 2P" else 9
        fuente.setPointSize(pequena)
        fuente_sub = QFont(fuente)
        fuente_sub.setPointSize(max(6, pequena - 1))
        fuente_cab = QFont(fuente)
        fuente_cab.setBold(True)

        # Column captions: the phase (plans in file order) or the step.
        columnas = sorted(altura_col)
        con_deps = bool(aristas)
        for col in columnas:
            if con_deps:
                rotulo = t("Step {n}", n=col + 1)
            else:
                rotulo = next((n["fase"] for n in nodos if n["col"] == col and n["fase"]), "")
            hechas = sum(1 for n in nodos if n["col"] == col and n["estado"] == "hecha")
            completo = f"{rotulo}  ·  {hechas}/{altura_col[col]}" if rotulo else f"{hechas}/{altura_col[col]}"
            corto = rotulo if len(rotulo) <= 30 else rotulo[:29] + "…"
            cab = escena.addText(f"{corto}  ·  {hechas}/{altura_col[col]}" if rotulo else completo,
                                 fuente_cab)
            cab.setToolTip(completo)
            cab.setDefaultTextColor(QColor(color_sub))
            cab.setTextWidth(ANCHO)
            cab.setPos(col * (ANCHO + SEP_X), 0)
            if not con_deps and col + 1 in altura_col:
                # File order: this phase, then the next one.
                y = 12
                x1 = col * (ANCHO + SEP_X) + ANCHO + 8
                x2 = (col + 1) * (ANCHO + SEP_X) - 8
                lapiz = QPen(QColor(color_linea), 1.5, Qt.DashLine)
                escena.addLine(x1, y, x2, y, lapiz)
                self._flecha(escena, QPointF(x2, y), QPointF(1, 0), QColor(color_linea))

        # Edges: curves from a task to the ones it unlocks.
        for de, a in aristas:
            if de not in pos or a not in pos:
                continue
            hecha = estado.get(de) == "hecha"
            fluye = estado.get(a) == "en_curso"
            color = QColor(colores["hecha"] if hecha else
                           (colores["en_curso"] if fluye else color_linea))
            if cadena and not ({de, a} <= cadena):
                color.setAlpha(45)
            lapiz = QPen(color, 2.6 if hecha else 1.6)
            if fluye:
                lapiz.setStyle(Qt.DashLine)
            p1 = pos[de] + QPointF(ANCHO, ALTO / 2)
            p2 = pos[a] + QPointF(-6, ALTO / 2)
            ruta = QPainterPath(p1)
            medio = (p2.x() - p1.x()) / 2
            ruta.cubicTo(p1 + QPointF(medio, 0), p2 - QPointF(medio, 0), p2)
            linea = escena.addPath(ruta, lapiz)
            linea.setZValue(-1)
            if fluye:
                self._animados.append((linea, "flujo"))
            self._flecha(escena, p2, QPointF(1, 0), color)

        # Nodes.
        for n in nodos:
            color = QColor(colores[n["estado"]])
            atenuado = bool(cadena) and n["id"] not in cadena
            fondo = QColor(fondo_nodo)
            tinte = QColor(color)
            tinte.setAlpha(28 if n["estado"] == "esperando" else 55)
            rect = QRectF(pos[n["id"]], pos[n["id"]] + QPointF(ANCHO, ALTO))
            ruta = QPainterPath()
            ruta.addRoundedRect(rect, 8, 8)
            borde = QColor(color)
            if atenuado:
                borde.setAlpha(60)
                fondo.setAlpha(110)
                tinte.setAlpha(15)
            grosor = 3.0 if n["id"] == self._seleccion else (
                2.4 if n["estado"] == "en_curso" else 1.3)
            caja = escena.addPath(ruta, QPen(borde, grosor), QBrush(fondo))
            caja.setData(0, n["id"])
            capa = escena.addPath(ruta, QPen(Qt.NoPen), QBrush(tinte))
            capa.setData(0, n["id"])
            barra = QPainterPath()
            barra.addRoundedRect(QRectF(rect.topLeft(), QPointF(rect.left() + 6, rect.bottom())),
                                 3, 3)
            escena.addPath(barra, QPen(Qt.NoPen), QBrush(borde)).setData(0, n["id"])
            if n["estado"] == "en_curso":
                self._animados.append((caja, "borde"))
            titulo = n["titulo"] if len(n["titulo"]) <= 60 else n["titulo"][:59] + "…"
            texto = escena.addText(f"{ETIQUETAS[n['estado']]} {titulo}", fuente)
            texto.setPos(rect.topLeft() + QPointF(12, 3))
            texto.setTextWidth(ANCHO - 18)
            if color_texto:
                c_txt = QColor(color_texto)
                if atenuado:
                    c_txt.setAlpha(90)
                texto.setDefaultTextColor(c_txt)
            cli, modelo = agente_de(n, self._conf)
            # What will run it; a done task shows only its weight (the model
            # configured now need not be the one that did it).
            quien = "" if n["estado"] == "hecha" else (modelo or cli)
            partes = [p for p in (n.get("peso") and f"⚖ {n['peso']}", quien) if p]
            sub = escena.addText("  ·  ".join(partes), fuente_sub)
            sub.setPos(QPointF(rect.left() + 12, rect.bottom() - 20))
            c_sub = QColor(color_sub)
            if atenuado:
                c_sub.setAlpha(80)
            sub.setDefaultTextColor(c_sub)
            consejo = self._tooltip(n, titulos, abre.get(n["id"], []))
            for item in (caja, capa, texto, sub):
                item.setToolTip(consejo)
                item.setData(0, n["id"])
        self.setSceneRect(escena.itemsBoundingRect().adjusted(-24, -24, 24, 24))
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)

    @staticmethod
    def _flecha(escena, punta, direccion, color):
        """Small arrowhead at `punta` pointing along `direccion` (unit x/y)."""
        atras = QPointF(punta.x() - 9 * direccion.x(), punta.y() - 9 * direccion.y())
        lado = QPointF(-direccion.y() * 5, direccion.x() * 5)
        triangulo = QPolygonF([punta, atras + lado, atras - lado])
        escena.addPolygon(triangulo, QPen(color, 1), QBrush(color)).setZValue(-0.5)
