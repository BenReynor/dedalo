"""Optional game mode: game vocabulary on screen and simple achievements.

Off by default. It only changes what the interface shows (labels, buttons,
tabs, the sidebar): plan.md, the engine and the MCP keep their words. The
achievements are computed from plan.md and metrics.jsonl and stored locally
(~/.config/dedalo/logros.json); they never affect the engine.
"""

import json
import os
import re
import time

from . import configuracion, grafo

VOCABULARIO = {
    "es": {
        "tarea": "misión", "tareas": "misiones", "gate": "prueba", "gates": "pruebas",
        "bloqueada": "derrotada", "bloqueadas": "derrotadas", "hecha": "superada",
        "hechas": "superadas", "iteración": "ronda", "iteraciones": "rondas",
        "revisor": "guardián", "lecciones": "saber", "plan": "misiones",
    },
    "en": {
        "task": "quest", "tasks": "quests", "gate": "trial", "gates": "trials",
        "blocked": "defeated", "done": "cleared", "iteration": "round",
        "iterations": "rounds", "reviewer": "guardian", "lessons": "lore", "plan": "quests",
    },
}

LOGROS = {
    "primera_mision": ("🥇", "First quest", "Primera misión"),
    "diez_misiones": ("🔟", "Ten quests cleared", "Diez misiones superadas"),
    "fase_completada": ("🏁", "Phase completed", "Fase completada"),
    "fase_perfecta": ("💎", "A phase without failures", "Una fase sin fallos"),
    "plan_completado": ("👑", "Whole plan completed", "Plan entero completado"),
}


def _patron(lengua):
    palabras = sorted(VOCABULARIO[lengua], key=len, reverse=True)
    return re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, palabras)) + r")(?![\w.])",
                      re.IGNORECASE)


_PATRONES = {k: _patron(k) for k in VOCABULARIO}


def vocabulario(texto, lengua="es"):
    """`texto` with the game words, keeping the case of each word."""
    tabla = VOCABULARIO.get(lengua, VOCABULARIO["en"])
    patron = _PATRONES.get(lengua, _PATRONES["en"])

    def cambiar(m):
        palabra = m.group(0)
        nueva = tabla[palabra.lower()]
        if palabra.isupper() and len(palabra) > 1:
            return nueva.upper()
        if palabra[0].isupper():
            return nueva[0].upper() + nueva[1:]
        return nueva
    return patron.sub(cambiar, texto or "")


# ---------- on screen ----------

def _textos(widget):
    """(getter, setter) pairs for the visible texts of `widget`."""
    from PySide6.QtWidgets import (
        QAbstractButton,
        QGroupBox,
        QLabel,
        QListWidget,
        QTabBar,
    )
    if isinstance(widget, QLabel):
        return [(widget.text, widget.setText)]
    if isinstance(widget, QAbstractButton):
        return [(widget.text, widget.setText)]
    if isinstance(widget, QGroupBox):
        return [(widget.title, widget.setTitle)]
    if isinstance(widget, QTabBar):
        return [((lambda i=i: widget.tabText(i)), (lambda s, i=i: widget.setTabText(i, s)))
                for i in range(widget.count())]
    if isinstance(widget, QListWidget) and widget.objectName() == "sidebar":
        return [(widget.item(i).text, widget.item(i).setText) for i in range(widget.count())]
    return []


class Vocabulario:
    """Applies (or undoes) the game vocabulary over a window's widgets.

    Remembers each original text, so labels the app rewrites later are
    picked up on the next pass and switching off restores everything.
    """

    def __init__(self, raiz, lengua="es"):
        self.raiz = raiz
        self.lengua = lengua
        self._vistos = {}  # (id widget, n) -> (original, aplicado)

    def _pares(self):
        from PySide6.QtWidgets import QWidget
        for w in [self.raiz, *self.raiz.findChildren(QWidget)]:
            for n, (leer, poner) in enumerate(_textos(w)):
                yield (id(w), n), leer, poner

    def aplicar(self):
        for clave, leer, poner in self._pares():
            actual = leer()
            original, aplicado = self._vistos.get(clave, (None, None))
            if actual != aplicado:
                original = actual
            nuevo = vocabulario(original, self.lengua)
            self._vistos[clave] = (original, nuevo)
            if nuevo != actual:
                poner(nuevo)

    def quitar(self):
        for clave, leer, poner in self._pares():
            original, aplicado = self._vistos.get(clave, (None, None))
            if original is not None and leer() == aplicado and aplicado != original:
                poner(original)
        self._vistos.clear()


# ---------- achievements ----------

def _intentos_por_tarea(lineas_metricas):
    cuenta = {}
    for linea in lineas_metricas:
        try:
            m = json.loads(linea)
        except ValueError:
            continue
        if m.get("tipo") or not m.get("tarea"):
            continue  # prompt/gate/revision lines are not agent attempts
        cuenta[m["tarea"]] = cuenta.get(m["tarea"], 0) + 1
    return cuenta


def evaluar(texto_plan, lineas_metricas=()):
    """Ids of the achievements the project has earned (from plan.md + metrics)."""
    tareas, _fases = grafo.leer(texto_plan or "")
    hechas = [x for x in tareas if x["estado"] == "hecha"]
    logros = set()
    if hechas:
        logros.add("primera_mision")
    if len(hechas) >= 10:
        logros.add("diez_misiones")
    if tareas and len(hechas) == len(tareas):
        logros.add("plan_completado")
    intentos = _intentos_por_tarea(lineas_metricas)
    por_fase = {}
    for x in tareas:
        por_fase.setdefault(x["fase"], []).append(x)
    for lista in por_fase.values():
        if lista and all(x["estado"] == "hecha" for x in lista):
            logros.add("fase_completada")
            if all(intentos.get(x["titulo"], 1) <= 1 for x in lista):
                logros.add("fase_perfecta")
    return logros


def _ruta():
    return os.path.join(configuracion.CONFIG_DIR, "logros.json")


def leer():
    try:
        with open(_ruta(), encoding="utf-8") as f:
            return dict(json.load(f))
    except (OSError, ValueError):
        return {}


def registrar(proyecto, ganados, ahora=None):
    """Stores the new achievements of `proyecto`; returns the ids just unlocked."""
    datos = leer()
    propios = dict(datos.get(proyecto, {}))
    nuevos = sorted(set(ganados) - set(propios))
    if not nuevos:
        return []
    fecha = time.strftime("%Y-%m-%d", time.localtime(ahora))
    for logro in nuevos:
        propios[logro] = fecha
    datos[proyecto] = propios
    os.makedirs(os.path.dirname(_ruta()), exist_ok=True)
    tmp = _ruta() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _ruta())
    return nuevos


def nombre_logro(logro, lengua="es"):
    icono, en, es = LOGROS[logro]
    return f"{icono} {es if lengua == 'es' else en}"
