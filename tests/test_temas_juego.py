"""Dédalo 3 themes: Settings section, game themes (font, shapes, icons, fade),
minimum contrast and a smoke of every theme including the task tree."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dedalo import temas  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _luminancia(color):
    c = QColor(color)

    def canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * canal(c.red()) + 0.7152 * canal(c.green()) + 0.0722 * canal(c.blue())


def _contraste(a, b):
    la, lb = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("nombre", temas.NOMBRES)
def test_contraste_minimo_del_texto(nombre):
    """WCAG AA: body text 4.5:1 on the app and panel backgrounds."""
    c = temas._qss_variables(nombre)
    for fondo in ("bg_app", "bg_panel"):
        assert _contraste(c["text_primary"], c[fondo]) >= 4.5, (nombre, fondo)
        assert _contraste(c["text_secondary"], c[fondo]) >= 3.0, (nombre, fondo)


@pytest.mark.parametrize("nombre", list(temas.TEMAS_JUEGO))
def test_tema_de_juego_define_fuente_formas_iconos_y_animacion(nombre, app):
    forma = temas.forma_tema(nombre)
    assert forma["fuente_ui"] and {"RADIUS_SM", "RADIUS_MD", "RADIUS_LG", "RADIUS_XL"} <= set(forma)
    assert set(forma["iconos"]) >= {"plan", "ejecucion", "mapa", "ajustes"}
    assert isinstance(forma["animacion_ms"], int)
    qss = temas._qss(temas._qss_variables(nombre), forma)
    assert forma["fuente_ui"] in qss and f"border-radius: {forma['RADIUS_MD']}" in qss
    # The bundled font is really available to Qt.
    from PySide6.QtGui import QFontDatabase
    temas.registrar_fuentes()
    assert forma["fuente_ui"] in QFontDatabase.families()


def test_cuatro_temas_de_juego_y_sus_fuentes_con_licencia():
    assert len(temas.TEMAS_JUEGO) >= 4
    carpeta = os.path.join(os.path.dirname(temas.__file__), "fuentes")
    ficheros = os.listdir(carpeta)
    assert sum(f.endswith(".ttf") for f in ficheros) >= 4
    assert sum(f.startswith("OFL") for f in ficheros) >= 4


def test_temas_clasicos_no_cambian_de_forma():
    for nombre in temas.NOMBRES:
        if nombre not in temas.TEMAS_JUEGO:
            assert temas.forma_tema(nombre) == {}


@pytest.fixture
def ventana(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DEDALO_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("DEDALO_SIN_AVISO_VERSION", "1")
    monkeypatch.setenv("DEDALO_SIN_REMOTO", "1")
    from dedalo import app as app_mod
    # Background probes (agents, network) are not part of what is tested.
    for metodo in ("_cargar_modelos_en_fondo", "_sondear_sesiones_en_fondo", "_comprobar_net"):
        monkeypatch.setattr(app_mod.Ventana, metodo, lambda self: None)
    w = app_mod.Ventana()
    yield w
    w.close()
    w.deleteLater()


def test_selector_de_tema_vive_en_ajustes_y_aplica_sin_reiniciar(ventana, app):
    from dedalo.ajustes import PanelAjustes
    assert isinstance(ventana.pan_ajustes, PanelAjustes)
    assert ventana.cmb_tema is ventana.pan_ajustes.cmb_tema
    assert ventana.stack.indexOf(ventana.pan_ajustes) == ventana._claves_seccion.index("ajustes")
    ventana.cmb_tema.setCurrentText("🎮 Retro pixel")
    app.processEvents()
    assert app.styleSheet() == temas.obtener_temas()["🎮 Retro pixel"]
    assert ventana.sidebar.item(0).text().startswith("▶ ")
    # Back to a classic theme: the labels are the usual ones again.
    ventana.cmb_tema.setCurrentText("Zinc/Amber Oscuro")
    app.processEvents()
    assert ventana.sidebar.item(0).text() == "🗂 " + ventana._secciones[0][0]


@pytest.mark.parametrize("nombre", list(temas.TEMAS_JUEGO))
def test_smoke_de_cada_tema_de_juego_con_arbol(nombre, ventana, app, tmp_path):
    from dedalo.arbol import ArbolTareas
    ventana.cmb_tema.setCurrentText(nombre)
    for i in range(ventana.stack.count()):
        ventana._cambiar_seccion(i)
        app.processEvents()
    arbol = ArbolTareas()
    arbol.set_tema(nombre)
    plan = tmp_path / "plan.md"
    plan.write_text("# P\n## FASE 1\n- [x] a\n- [ ] b\n", encoding="utf-8")
    arbol.dibujar(*__import__("dedalo.arbol", fromlist=["x"]).disposicion(plan.read_text()))
    fondo = arbol.scene().backgroundBrush().color().name()
    assert fondo == QColor(temas._qss_variables(nombre)["bg_app"]).name()
    assert not ventana.grab().isNull()
