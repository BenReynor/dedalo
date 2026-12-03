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
    """Visible texts outside the game screen (that one only shows in game mode)."""
    from PySide6.QtWidgets import QAbstractButton

    def fuera(x):
        return not w.pan_juego.isAncestorOf(x)
    return ([w.sidebar.item(i).text() for i in range(w.sidebar.count())]
            + [x.text() for x in w.findChildren(QLabel) if fuera(x)]
            + [x.text() for x in w.findChildren(QAbstractButton) if fuera(x)])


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
    assert ventana.sidebar.item(ventana._orden.index(0)).text() == plan
    ventana.pan_ajustes.chk_juego.setChecked(False)
    app.processEvents()
    assert _textos(ventana) == antes


def test_datos_del_hud_desde_plan_metricas_y_log(tmp_path):
    from dedalo import pantalla_juego
    (tmp_path / ".dedalo" / "estado").mkdir(parents=True)
    (tmp_path / "plan.md").write_text(PLAN, encoding="utf-8")
    (tmp_path / ".dedalo" / "estado" / "metrics.jsonl").write_text(
        json.dumps({"tarea": "a", "costo_usd": 0.25, "tokens_in": 10, "tokens_out": 5}) + "\n",
        encoding="utf-8")
    log = tmp_path / ".dedalo" / "estado" / "progreso.log"
    log.write_text("== Iteración 4: d (rama x)\n", encoding="utf-8")
    d = pantalla_juego.datos_hud(str(tmp_path))
    assert (d["hechas"], d["total"], d["nivel"]) == (3, 4, 2)
    assert d["monedas"] == 0.25 and d["energia"] == 100 and d["trabajando"] == "d"
    log.write_text(log.read_text() + "ESPERANDO CUOTA: se reanuda a las 14:30\n", encoding="utf-8")
    d = pantalla_juego.datos_hud(str(tmp_path))
    assert d["energia"] == 0 and d["reseteo"] == "14:30"


def test_un_agente_es_un_personaje_y_varios_un_grupo():
    from dedalo.pantalla_juego import grupo_de
    assert len(grupo_de({"agente_cli": "claude", "revisor_cli": "claude"})) == 1
    assert [m[1] for m in grupo_de({"agente_cli": "claude", "revisor_cli": "codex"})] == \
        ["claude", "codex"]


def test_equipar_una_tarea_escribe_sus_claves_en_el_plan(tmp_path):
    from dedalo.pantalla_juego import equipar
    plan = tmp_path / "plan.md"
    plan.write_text("# P\n## F\n- [ ] a\n  criterio: x\n- [ ] b\n", encoding="utf-8")
    equipar(str(plan), 3, {"agente": "codex", "modelo": "gpt-5", "peso": "pesado"})
    texto = plan.read_text(encoding="utf-8")
    assert "  agente: codex" in texto and "  modelo: gpt-5" in texto and "  peso: pesado" in texto
    assert texto.index("peso: pesado") < texto.index("- [ ] b")
    equipar(str(plan), 3, {"agente": "", "modelo": "", "peso": ""})
    assert plan.read_text(encoding="utf-8") == "# P\n## F\n- [ ] a\n  criterio: x\n- [ ] b\n"


def test_modo_juego_reordena_el_menu_y_los_atajos_siguen(ventana, app):
    normal = [ventana.sidebar.item(i).text() for i in range(ventana.sidebar.count())]
    ventana.pan_ajustes.chk_juego.setChecked(True)
    app.processEvents()
    assert ventana.stack.currentWidget() is ventana.pan_juego
    assert ventana.sidebar.count() == len(normal) + 1
    # Ctrl+1 is still Plan, wherever it sits in the game menu.
    ventana._cambiar_seccion(0)
    assert ventana.stack.currentWidget() is ventana.pan_plan
    assert ventana._orden[ventana.sidebar.currentRow()] == 0
    ventana.pan_ajustes.chk_juego.setChecked(False)
    app.processEvents()
    assert [ventana.sidebar.item(i).text() for i in range(ventana.sidebar.count())] == normal


def test_modo_experto_muestra_las_opciones_avanzadas(ventana, app):
    pe = ventana.pan_ejec
    ventana.pan_ajustes.chk_experto.setChecked(False)
    assert pe.chk_aislar.isHidden() and pe.spin_agentes.isHidden() and not pe.lbl_experto.isHidden()
    assert not pe.chk_revision_manual.isHidden()  # the basics stay
    ventana.pan_ajustes.chk_experto.setChecked(True)
    assert not pe.chk_aislar.isHidden() and not pe.chk_modo_pr.isHidden()
    ventana.pan_ajustes.chk_experto.setChecked(False)
    # A project that already uses an advanced option keeps it visible.
    pe.aplicar_config({"aislar": True})
    assert not pe.chk_aislar.isHidden()


def test_el_lanzamiento_del_proyecto_gana_a_la_seleccion_global_de_modelos(app, tmp_path,
                                                                           monkeypatch):
    """ARGUS ended up with an image model: the window showed the last model
    picked in ANY project (global selection) and saved it into this project's
    launch options. The launch options set by the MCP/CLI must win."""
    from dedalo import proyectos
    monkeypatch.setenv("DEDALO_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(configuracion, "CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(configuracion, "REGISTRO", str(tmp_path / "cfg" / "proyectos.json"))
    monkeypatch.setenv("DEDALO_SIN_AVISO_VERSION", "1")
    monkeypatch.setenv("DEDALO_SIN_REMOTO", "1")
    repo = tmp_path / "p"
    repo.mkdir()
    (repo / "plan.md").write_text("- [ ] a\n", encoding="utf-8")
    proyectos.guardar({"P": {"ruta": str(repo)}}, modelos={"tarea": "openai/otro-proyecto",
                                                          "revisor": "openai/otro-revisor"})
    cfg = {"lanzamiento": {"agente_cli": "claude", "agente": "anthropic/sonnet",
                           "revisor_cli": "claude", "revisor": "anthropic/haiku"}}
    proyectos.guardar_config_proyecto(proyectos.cargar(), "P", cfg)
    from dedalo import app as app_mod
    for metodo in ("_cargar_modelos_en_fondo", "_sondear_sesiones_en_fondo", "_comprobar_net"):
        monkeypatch.setattr(app_mod.Ventana, metodo, lambda self: None)
    w = app_mod.Ventana()
    try:
        w.cmb.setCurrentText("P")
        app.processEvents()
        assert w._sel_modelos["tarea"] == "anthropic/sonnet"
        assert w._sel_modelos["revisor"] == "anthropic/haiku"
        w._guardar_config_proyecto()
        lanz = proyectos.leer_config_proyecto("P")["lanzamiento"]
        assert lanz["agente"] == "anthropic/sonnet" and lanz["revisor"] == "anthropic/haiku"
    finally:
        w.close()
        w.deleteLater()
