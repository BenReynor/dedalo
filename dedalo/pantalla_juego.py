"""Game screen (game mode only): the task tree as the project's home.

A top bar shows the plan's progress as experience, the quota as energy (when
known), the cost as coins and who is working now. The agents appear as
characters (one, or a party), and clicking a task in the tree «equips» it:
agent, model and weight are written under the task in plan.md (`agente:`,
`modelo:`, `peso:`), the same keys the Run task list uses.
"""

import re

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from . import grafo, metricas, rutas
from .arbol import ArbolTareas, tarea_en_curso
from .i18n import t
from .lista_tareas import poner_clave
from .plan import AGENTES, PESOS, claves_de

PERSONAJE = {"claude": "🧙", "codex": "🤖", "opencode": "🦊", "gemini": "✨", "auto": "🎲"}


def datos_hud(ruta):
    """{hechas, total, nivel, energia (0-100 or None), reseteo, monedas, trabajando}."""
    plan = rutas.proyecto_archivo(ruta, "plan.md")
    try:
        with open(plan, encoding="utf-8") as f:
            texto = f.read()
    except OSError:
        texto = ""
    tareas, _ = grafo.leer(texto)
    hechas = sum(x["estado"] == "hecha" for x in tareas)
    fases = {}
    for x in tareas:
        fases.setdefault(x["fase"], []).append(x["estado"] == "hecha")
    nivel = 1 + sum(all(v) for v in fases.values() if v)
    coste = metricas.coste_acumulado(ruta, plan, rutas.log(ruta))
    monedas = coste["total"]["costo_usd"]
    energia, reseteo = None, ""
    try:
        with open(rutas.log(ruta), encoding="utf-8", errors="replace") as f:
            cola = f.read()[-8000:]
    except OSError:
        cola = ""
    if cola:
        ultima_espera = cola.rfind("ESPERANDO CUOTA")
        despues = cola[ultima_espera:] if ultima_espera >= 0 else ""
        if ultima_espera >= 0 and "== Iteración" not in despues[20:]:
            energia = 0
            m = re.search(r"se reanuda a las (\d{1,2}:\d{2})", despues)
            reseteo = m.group(1) if m else ""
        else:
            energia = 100
    return {"hechas": hechas, "total": len(tareas), "nivel": nivel, "energia": energia,
            "reseteo": reseteo, "monedas": monedas if isinstance(monedas, float) else None,
            "trabajando": tarea_en_curso(ruta)}


def grupo_de(lanzamiento):
    """[(rol, cli, modelo)] of the distinct agents of a launch config."""
    lanz = lanzamiento or {}
    miembros = []
    for rol, cli, modelo in (("hero", lanz.get("agente_cli", "auto"), lanz.get("agente", "")),
                             ("guardian", lanz.get("revisor_cli", "auto"), lanz.get("revisor", ""))):
        cli = cli or "auto"
        if not any(m[1] == cli and m[2] == modelo for m in miembros):
            miembros.append((rol, cli, modelo))
    return miembros


class DialogoEquipar(QDialog):
    """Equip a task: agent, model and weight (empty = automatic)."""

    def __init__(self, titulo, claves, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("Equip: {tarea}", tarea=titulo[:60]))
        form = QFormLayout(self)
        # Labels centred on their field, not stuck to its top edge.
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.cmb_agente = QComboBox()
        self.cmb_agente.addItems([f"{PERSONAJE.get(a, '•')} {a}" for a in AGENTES])
        actual = claves.get("agente", "auto")
        if actual in AGENTES:
            self.cmb_agente.setCurrentIndex(AGENTES.index(actual))
        self.txt_modelo = QLineEdit(claves.get("modelo", ""))
        self.txt_modelo.setPlaceholderText(t("automatic"))
        self.cmb_peso = QComboBox()
        self.cmb_peso.addItems(["auto", *PESOS])
        if claves.get("peso") in PESOS:
            self.cmb_peso.setCurrentText(claves["peso"])
        form.addRow(t("Character (agent):"), self.cmb_agente)
        form.addRow(t("Weapon (model):"), self.txt_modelo)
        form.addRow(t("Weight:"), self.cmb_peso)
        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        form.addRow(botones)

    def valores(self):
        agente = AGENTES[self.cmb_agente.currentIndex()]
        peso = self.cmb_peso.currentText()
        return {"agente": "" if agente == "auto" else agente,
                "modelo": self.txt_modelo.text().strip(),
                "peso": "" if peso == "auto" else peso}


def equipar(ruta_plan, linea, valores):
    """Writes the equipment keys under the task on `linea` of plan.md."""
    with open(ruta_plan, encoding="utf-8") as f:
        texto = f.read()
    for clave in ("agente", "modelo", "peso"):
        texto = poner_clave(texto, linea, clave, valores.get(clave, ""))
    with open(ruta_plan, "w", encoding="utf-8") as f:
        f.write(texto)


class PanelJuego(QWidget):
    """Home screen of a project in game mode."""

    ir_a_ejecutar = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ruta = ""
        self.lanzamiento = {}
        raiz = QVBoxLayout(self)

        hud = QFrame()
        hud.setObjectName("hud_juego")
        fila = QHBoxLayout(hud)
        self.lbl_nivel = QLabel()
        self.lbl_nivel.setProperty("heading", True)
        self.bar_xp = QProgressBar()
        self.bar_xp.setFormat("XP %v/%m")
        self.bar_energia = QProgressBar()
        self.bar_energia.setRange(0, 100)
        self.lbl_monedas = QLabel()
        self.lbl_trabajando = QLabel()
        for etiqueta, w in ((None, self.lbl_nivel), ("⭐", self.bar_xp), ("⚡", self.bar_energia),
                            (None, self.lbl_monedas), (None, self.lbl_trabajando)):
            if etiqueta:
                fila.addWidget(QLabel(etiqueta))
            fila.addWidget(w, 2 if isinstance(w, QProgressBar) else 0)
        raiz.addWidget(hud)

        self.caja_grupo = QHBoxLayout()
        self.lbl_grupo = QLabel()
        raiz.addWidget(self.lbl_grupo)
        raiz.addLayout(self.caja_grupo)

        self.arbol = ArbolTareas()
        self.arbol.tarea_pulsada.connect(self._equipar)
        raiz.addWidget(self.arbol, 1)
        ayuda = QLabel(t("Click a task to equip it (agent, model, weight)."))
        ayuda.setProperty("secondary", True)
        raiz.addWidget(ayuda)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refrescar)
        self._timer.start(3000)

    def set_proyecto(self, ruta, lanzamiento=None):
        self.ruta = ruta or ""
        self.lanzamiento = dict(lanzamiento or {})
        self.arbol.set_proyecto(self.ruta)
        self.refrescar()

    def set_tema(self, nombre):
        self.arbol.set_tema(nombre)

    def refrescar(self):
        if not self.ruta or not self.isVisible() and self.lbl_nivel.text():
            return
        d = datos_hud(self.ruta)
        self.lbl_nivel.setText(t("Lv. {n}", n=d["nivel"]))
        self.bar_xp.setRange(0, max(d["total"], 1))
        self.bar_xp.setValue(d["hechas"])
        if d["energia"] is None:
            self.bar_energia.setValue(100)
            self.bar_energia.setFormat(t("energy: unknown"))
        elif d["energia"] == 0:
            self.bar_energia.setValue(0)
            self.bar_energia.setFormat(t("recharging until {hora}", hora=d["reseteo"] or "?"))
        else:
            self.bar_energia.setValue(d["energia"])
            self.bar_energia.setFormat(t("energy %p%"))
        self.lbl_monedas.setText(f"🪙 {d['monedas']:.2f} $" if d["monedas"] is not None
                                 else "🪙 —")
        self.lbl_trabajando.setText(t("⚔ now: {tarea}", tarea=d["trabajando"][:40])
                                    if d["trabajando"] else t("💤 resting"))
        self._pintar_grupo()

    def _pintar_grupo(self):
        miembros = grupo_de(self.lanzamiento)
        if miembros == getattr(self, "_grupo_pintado", None):
            return
        self._grupo_pintado = miembros
        while self.caja_grupo.count():
            w = self.caja_grupo.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        self.lbl_grupo.setText(t("Your character") if len(miembros) == 1 else t("Your party"))
        roles = {"hero": t("hero (does the task)"), "guardian": t("guardian (reviews)")}
        for rol, cli, modelo in miembros:
            tarjeta = QLabel(f"{PERSONAJE.get(cli, '•')}  {cli}\n{roles[rol]}"
                             + (f"\n🗡 {modelo}" if modelo else ""))
            tarjeta.setFrameShape(QFrame.StyledPanel)
            tarjeta.setAlignment(Qt.AlignCenter)
            self.caja_grupo.addWidget(tarjeta)
        self.caja_grupo.addStretch()

    def _equipar(self, tid):
        plan = rutas.proyecto_archivo(self.ruta, "plan.md")
        try:
            with open(plan, encoding="utf-8") as f:
                texto = f.read()
        except OSError:
            return
        tarea = next((x for x in grafo.leer(texto)[0] if x["id"] == tid), None)
        if not tarea:
            return
        dialogo = DialogoEquipar(tarea["titulo"], claves_de(texto.split("\n"), tarea["linea"] - 1), self)
        if dialogo.exec() == QDialog.Accepted:
            equipar(plan, tarea["linea"], dialogo.valores())
            self.arbol.set_proyecto(self.ruta)
