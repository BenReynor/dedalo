"""Newer-release notice: newer, same, network error, once a day, opt-out."""

from dedalo import versiones


def _aislar(tmp_path, monkeypatch):
    monkeypatch.setattr(versiones.cfg, "CONFIG_DIR", str(tmp_path))


def test_avisa_de_una_version_mas_nueva(tmp_path, monkeypatch):
    _aislar(tmp_path, monkeypatch)
    resp = {"tag_name": "v3.0.0", "body": "Notas", "html_url": "https://x/r"}
    aviso = versiones.comprobar("2.2.1", pedir=lambda: resp, ahora=1000)
    assert aviso == {"version": "3.0.0", "notas": "Notas", "url": "https://x/r"}


def test_misma_version_no_avisa_y_error_de_red_no_molesta(tmp_path, monkeypatch):
    _aislar(tmp_path, monkeypatch)
    assert versiones.comprobar("2.2.1", pedir=lambda: {"tag_name": "v2.2.1"}, ahora=1) is None

    def falla():
        raise OSError("sin red")
    assert versiones.comprobar("2.2.1", pedir=falla, ahora=10 * versiones.UN_DIA) is None


def test_como_mucho_una_vez_al_dia_y_desactivable(tmp_path, monkeypatch):
    _aislar(tmp_path, monkeypatch)
    llamadas = []

    def pedir():
        llamadas.append(1)
        return {"tag_name": "v9.0.0"}
    versiones.comprobar("2.2.1", pedir=pedir, ahora=0)
    versiones.comprobar("2.2.1", pedir=pedir, ahora=3600)
    assert len(llamadas) == 1
    assert versiones.comprobar("2.2.1", pedir=pedir, ahora=0, activo=False) is None
