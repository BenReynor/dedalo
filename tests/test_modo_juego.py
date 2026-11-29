"""Optional game mode: vocabulary on screen and achievements (Dédalo 3)."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from dedalo import configuracion, modo_juego  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_vocabulario_cambia_las_palabras_y_respeta_mayusculas():
    assert modo_juego.vocabulario("Tarea bloqueada: login", "es") == "Misión derrotada: login"
    assert modo_juego.vocabulario("TAREAS hechas y gate", "es") == "MISIONES superadas y prueba"
    assert modo_juego.vocabulario("Blocked task", "en") == "Defeated quest"
    # Whole words only, and file names are left alone.
    assert modo_juego.vocabulario("tareas_nuevas.md y gate.sh", "es") == "tareas_nuevas.md y gate.sh"
    assert modo_juego.vocabulario("planificar", "es") == "planificar"


def test_vocabulario_en_pantalla_se_aplica_y_se_quita(app):
    raiz = QWidget()
    caja = QVBoxLayout(raiz)
    etiqueta, boton, editor = QLabel("Tarea en curso"), QPushButton("Correr gate"), QPlainTextEdit()
    editor.setPlainText("- [ ] una tarea")
    for w in (etiqueta, boton, editor):
        caja.addWidget(w)
    v = modo_juego.Vocabulario(raiz, "es")
    v.aplicar()
    assert etiqueta.text() == "Misión en curso" and boton.text() == "Correr prueba"
    assert editor.toPlainText() == "- [ ] una tarea"  # editors (plan.md) never change
    # A label the app rewrites meanwhile is picked up on the next pass.
    etiqueta.setText("Tarea bloqueada")
    v.aplicar()
    assert etiqueta.text() == "Misión derrotada"
    v.quitar()
    assert etiqueta.text() == "Tarea bloqueada" and boton.text() == "Correr gate"


PLAN = """# PLAN
## FASE 1
- [x] a
- [x] b
## FASE 2
- [x] c
- [ ] d
"""


def test_logros_desde_el_plan_y_las_metricas():
    ganados = modo_juego.evaluar(PLAN, [])
    assert {"primera_mision", "fase_completada", "fase_perfecta"} <= ganados
    assert "plan_completado" not in ganados and "diez_misiones" not in ganados
    # Two attempts on «a»: the phase is completed, but not without failures.
    lineas = [json.dumps({"tarea": "a", "rc": 1}), json.dumps({"tarea": "a", "rc": 0}),
              json.dumps({"tipo": "gate", "tarea": "b"})]
    ganados = modo_juego.evaluar(PLAN, lineas)
    assert "fase_completada" in ganados and "fase_perfecta" not in ganados
    assert "plan_completado" in modo_juego.evaluar(PLAN.replace("- [ ] d", "- [x] d"))


def test_logros_se_guardan_en_local_una_sola_vez(tmp_path, monkeypatch):
    monkeypatch.setattr(configuracion, "CONFIG_DIR", str(tmp_path))
    assert modo_juego.registrar("p", {"primera_mision"}) == ["primera_mision"]
    assert modo_juego.registrar("p", {"primera_mision"}) == []
    assert modo_juego.registrar("otro", {"primera_mision"}) == ["primera_mision"]
    datos = json.loads((tmp_path / "logros.json").read_text(encoding="utf-8"))
    assert set(datos) == {"p", "otro"}


@pytest.fixture
def ventana(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DEDALO_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(configuracion, "CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("DEDALO_SIN_AVISO_VERSION", "1")
    monkeypatch.setenv("DEDALO_SIN_REMOTO", "1")
    from dedalo import app as app_mod
    for metodo in ("_cargar_modelos_en_fondo", "_sondear_sesiones_en_fondo", "_comprobar_net"):
        monkeypatch.setattr(app_mod.Ventana, metodo, lambda self: None)
    w = app_mod.Ventana()
    w.pan_ajustes.chk_juego.setChecked(False)
    yield w
    w.pan_ajustes.chk_juego.setChecked(False)
    w.close()
    w.deleteLater()


def _textos(w):
    from PySide6.QtWidgets import QAbstractButton
    return ([w.sidebar.item(i).text() for i in range(w.sidebar.count())]
            + [x.text() for x in w.findChildren(QLabel)]
            + [x.text() for x in w.findChildren(QAbstractButton)])


def test_con_el_modo_apagado_la_interfaz_no_cambia(ventana, app):
    antes = _textos(ventana)
    ventana._tick_modo_juego()
    app.processEvents()
    assert _textos(ventana) == antes


def test_activar_y_desactivar_el_modo_juego(ventana, app):
    from dedalo.i18n import idioma
    antes = _textos(ventana)
    ventana.pan_ajustes.chk_juego.setChecked(True)
    app.processEvents()
    plan = "Misiones" if idioma() == "es" else "Quests"
    assert ventana.sidebar.item(0).text() == plan
    ventana.pan_ajustes.chk_juego.setChecked(False)
    app.processEvents()
    assert _textos(ventana) == antes
