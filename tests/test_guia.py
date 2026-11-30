"""The step-by-step guide: same sections in both languages, in the GUI and
over the MCP."""

import os

import pytest

from dedalo import ayuda


def test_las_dos_guias_tienen_las_mismas_secciones():
    es = [n for n, _t, _c in ayuda.secciones(ayuda.texto_guia("es"))]
    en = [n for n, _t, _c in ayuda.secciones(ayuda.texto_guia("en"))]
    assert es == en and len(es) >= 8


def test_seccion_por_numero_por_palabras_e_indice():
    indice = ayuda.seccion("")
    assert "1. La idea en una frase" in indice and "4." in indice
    assert ayuda.seccion("4").startswith("## 4. El plan")
    assert ayuda.seccion("gate").startswith("## 5.")
    assert "Secciones:" in ayuda.seccion("xyzzy")
    assert ayuda.seccion("plan", "en").startswith("## 4. The plan")


def test_la_guia_por_mcp():
    pytest.importorskip("mcp")
    import asyncio

    from dedalo import mcp_server as m
    assert "## 6." in m.guia("6")
    assert "guia" in m.MANUAL

    async def _ver(server):
        tools = [x.name for x in await server.list_tools()]
        recursos = [str(r.uri) for r in await server.list_resources()]
        return tools, recursos
    tools, recursos = asyncio.run(_ver(m.servidor()))
    assert "guia" in tools and "dedalo://guia" in recursos


def test_la_guia_en_la_gui(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from dedalo import app as app_mod
    for metodo in ("_cargar_modelos_en_fondo", "_sondear_sesiones_en_fondo", "_comprobar_net"):
        monkeypatch.setattr(app_mod.Ventana, metodo, lambda self: None)
    w = app_mod.Ventana()
    try:
        indice = w._claves_seccion.index("guia")
        w._cambiar_seccion(indice)
        assert w.stack.currentWidget() is w.pan_guia
        w.pan_guia.indice.setCurrentRow(4)
        assert "4." in w.pan_guia.texto.toPlainText()[:80]
    finally:
        w.close()
        w.deleteLater()
