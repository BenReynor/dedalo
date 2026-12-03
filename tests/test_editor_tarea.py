"""Task editor: what it reads, what it writes back and what it refuses."""
import os

import pytest

from dedalo import editor_tarea as ed

PLAN = """# P
## FASE 1
- [ ] Base del proyecto
  peso: ligero
  criterio: existe el esqueleto
    y corre un test.
- [ ] API
  depende: base-del-proyecto
  criterio: rutas con tests.
- [x] Otra
"""


def test_lee_claves_y_criterio_de_varias_lineas():
    tarea = ed.leer_tarea(PLAN, 3)
    assert tarea["titulo"] == "Base del proyecto" and tarea["marca"] == " "
    assert tarea["claves"] == {"peso": "ligero"}
    assert tarea["criterio"] == "existe el esqueleto y corre un test."


def test_aplicar_escribe_claves_estado_y_criterio_sin_tocar_lo_demas():
    nuevo = ed.aplicar(PLAN, 3, {"marca": "M", "peso": "pesado", "agente": "codex",
                                 "modelo": "openai/sol", "gate": "pytest", "zona": "",
                                 "criterio": "otro criterio. Lo no especificado NO es motivo de rechazo."})
    lineas = nuevo.split("\n")
    assert lineas[2] == "- [M] Base del proyecto"
    assert "  peso: pesado" in lineas and "  agente: codex" in lineas
    assert "  gate: pytest" in lineas and "    y corre un test." not in lineas
    assert "  criterio: otro criterio. Lo no especificado NO es motivo de rechazo." in lineas
    assert nuevo.split("- [ ] API")[1] == PLAN.split("- [ ] API")[1]  # the rest is untouched


def test_cambiar_el_titulo_conserva_el_id_que_usan_otras():
    nuevo = ed.aplicar(PLAN, 3, {"titulo": "Esqueleto"}, ids_anteriores={"base-del-proyecto"})
    assert "- [ ] Esqueleto\n  id: base-del-proyecto" in nuevo or "  id: base-del-proyecto" in nuevo
    from dedalo import grafo
    assert not grafo.validar(nuevo)["errores"]


@pytest.fixture
def plan(tmp_path):
    ruta = tmp_path / "plan.md"
    ruta.write_text(PLAN, encoding="utf-8")
    return ruta


def test_dialogo_guarda_y_rechaza_un_ciclo(app, plan, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox
    avisos = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: avisos.append(a[2]))
    d = ed.DialogoTarea(str(plan), 3, str(plan.parent), {"agente_cli": "codex"})
    # API already depends on Base: it is not offered (it would be a cycle).
    ofrecidas = [d.lst_depende.item(i).data(Qt.UserRole) for i in range(d.lst_depende.count())]
    assert "api" not in ofrecidas and "otra" in ofrecidas
    d.txt_titulo.setText("")
    d.guardar()
    assert avisos and plan.read_text(encoding="utf-8") == PLAN
    d2 = ed.DialogoTarea(str(plan), 3, str(plan.parent), {})
    d2.cmb_peso.setCurrentIndex(d2.cmb_peso.findData("normal"))
    guardados = []
    d2.guardado.connect(guardados.append)
    d2.guardar()
    assert guardados and "  peso: normal" in plan.read_text(encoding="utf-8")
    assert os.path.exists(plan)
