"""Blocked tasks get one retry with the reason as hint; impossible tasks are warned."""
import json
from types import SimpleNamespace

from dedalo import loop
from dedalo.plan import avisos_intocables, ensayo


def _cfg(tmp_path, plan, environ=None):
    (tmp_path / "plan.md").write_text(plan, encoding="utf-8")
    (tmp_path / ".dedalo" / "estado").mkdir(parents=True)
    return SimpleNamespace(proyecto=str(tmp_path), plan_md=str(tmp_path / "plan.md"),
                           log=str(tmp_path / "progreso.log"), environ=environ or {},
                           para_reintentar={}, reintentadas=set())


def test_reintenta_una_vez_con_pista(tmp_path):
    cfg = _cfg(tmp_path, "- [x] a\n- [B] b\n  criterio: algo\n- [B] c\n")
    cfg.para_reintentar = {"b": ("juez: falta el selector", "dedalo/bloqueadas/r/t2")}
    assert loop.reintentar_bloqueadas(cfg) == 1
    plan = (tmp_path / "plan.md").read_text(encoding="utf-8")
    assert "- [ ] b\n  criterio: algo\n" in plan and "- [B] c" in plan
    pista = loop.tomar_pista(cfg.proyecto, "b")
    assert "falta el selector" in pista and "dedalo/bloqueadas/r/t2" in pista
    assert cfg.reintentadas == {"b"} and cfg.para_reintentar == {}
    # Nothing left to retry: the loop then ends normally.
    assert loop.reintentar_bloqueadas(cfg) == 0


def test_se_puede_desactivar_y_no_toca_otras_lineas(tmp_path):
    cfg = _cfg(tmp_path, "- [B] b\n", {"REINTENTAR_BLOQUEADAS": "0"})
    cfg.para_reintentar = {"b": ("x", "")}
    assert loop.reintentar_bloqueadas(cfg) == 0
    assert (tmp_path / "plan.md").read_text(encoding="utf-8") == "- [B] b\n"
    assert not loop.desbloquear(cfg.plan_md, "otra")


def test_pista_conserva_las_del_usuario(tmp_path):
    cfg = _cfg(tmp_path, "- [B] b\n")
    loop.poner_pista(cfg.proyecto, "otra", "del usuario")
    loop.poner_pista(cfg.proyecto, "b", "automática")
    with open(tmp_path / ".dedalo" / "estado" / loop.PISTAS, encoding="utf-8") as f:
        assert len(json.load(f)) == 2


def test_aviso_de_tareas_que_piden_archivos_protegidos():
    plan = ("- [ ] AppImage\n  criterio: el workflow de build genera el AppImage\n"
            "- [x] Hecha\n  criterio: toca .github/workflows/x.yml\n"
            "- [ ] Docs\n  criterio: README y progreso.log explicados\n"
            "- [ ] Propio\n  criterio: cambia config/secreto.toml\n")
    avisos = avisos_intocables(plan)
    assert len(avisos) == 1 and "AppImage" in avisos[0] and "«workflow»" in avisos[0]
    assert len(avisos_intocables(plan, ["config/secreto.toml"])) == 2
    assert ensayo(plan)["avisos"] == avisos
