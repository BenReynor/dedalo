"""Executor interface: structured result of one task."""

from types import SimpleNamespace

from dedalo import ejecutor


def _st(**k):
    base = {"tarea": "T", "hecho": 0, "costo_iter": "0.12", "fallos_gate": [], "nuevos": []}
    return SimpleNamespace(**{**base, **k})


def test_tarea_hecha():
    st = _st()

    def falso(cfg, s):
        s.hecho, s.nuevos = 1, ["b.py", "a.py"]
        return None
    r = ejecutor.ejecutar(SimpleNamespace(ultimo_motivo=None), st, falso)
    assert (r.estado, r.coste, r.archivos, r.rc, r.motivo) == ("hecha", "0.12", ["a.py", "b.py"],
                                                               None, "")


def test_tarea_bloqueada_con_motivo_e_informe():
    st = _st(fallos_gate=["[GATE] ✗ 05_tests"])
    cfg = SimpleNamespace(ultimo_motivo={"tipo": "gate", "motivo": "tests rojos"})
    r = ejecutor.ejecutar(cfg, st, lambda c, s: None)
    assert r.estado == "bloqueada" and r.motivo == "tests rojos" and "05_tests" in r.informe


def test_run_abortado():
    r = ejecutor.ejecutar(SimpleNamespace(), _st(), lambda c, s: 11)
    assert r.estado == "abortada" and r.rc == 11
