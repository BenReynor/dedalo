"""Group work: shared plan.md / lecciones.md merge without avoidable
conflicts between two clones of the same repo."""

import subprocess

from dedalo import grupo

PLAN = "# PLAN\n\n## FASE 1\n- [ ] uno\n  criterio: a\n- [ ] dos\n  criterio: b\n- [ ] tres\n"


def test_fusion_de_marcas_y_tareas_nuevas():
    nuestro = PLAN.replace("- [ ] uno", "- [x] uno")
    suyo = PLAN.replace("- [ ] dos", "- [x] dos").replace(
        "- [ ] tres\n", "- [ ] tres\n- [ ] cuatro\n  criterio: d\n")
    res = grupo.fusionar(PLAN, nuestro, suyo)
    assert "- [x] uno" in res and "- [x] dos" in res and "- [ ] tres" in res
    assert "- [ ] cuatro\n  criterio: d" in res
    assert "<<<<<<<" not in res


def test_ambos_cambian_la_misma_tarea_gana_la_marca_mas_alta():
    nuestro = PLAN.replace("- [ ] dos\n  criterio: b", "- [B] dos\n  criterio: b\n  peso: pesado")
    suyo = PLAN.replace("- [ ] dos\n  criterio: b", "- [x] dos\n  criterio: b\n  agente: codex")
    res = grupo.fusionar(PLAN, nuestro, suyo)
    assert "- [x] dos\n  criterio: b\n  peso: pesado\n  agente: codex" in res


def test_tarea_nueva_en_cada_lado_se_conservan_las_dos():
    nuestro = PLAN + "- [ ] mia\n"
    suyo = PLAN + "- [ ] suya\n"
    res = grupo.fusionar(PLAN, nuestro, suyo)
    assert "- [ ] mia" in res and "- [ ] suya" in res


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def test_dos_clones_sin_conflictos(tmp_path):
    origen = tmp_path / "origen.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origen))
    a = tmp_path / "a"
    _git(tmp_path, "clone", "-q", str(origen), str(a))
    for c in ("user.email", "user.name"):
        _git(a, "config", c, "a@a")
    (a / "plan.md").write_text(PLAN, encoding="utf-8")
    (a / "lecciones.md").write_text("# Lecciones\n", encoding="utf-8")
    (a / ".gitignore").write_text(".dedalo/\n", encoding="utf-8")
    grupo.preparar(str(a))
    _git(a, "add", "-A")
    _git(a, "commit", "-q", "-m", "base")
    _git(a, "push", "-q", "origin", "main")
    b = tmp_path / "b"
    _git(tmp_path, "clone", "-q", str(origen), str(b))
    for c in ("user.email", "user.name"):
        _git(b, "config", c, "b@b")
    grupo.preparar(str(b))  # each person registers the driver in their clone
    # A finishes «uno» and learns something; pushes.
    (a / "plan.md").write_text(PLAN.replace("- [ ] uno", "- [x] uno"), encoding="utf-8")
    (a / "lecciones.md").write_text("# Lecciones\n- de A\n", encoding="utf-8")
    _git(a, "commit", "-q", "-am", "A")
    _git(a, "push", "-q", "origin", "main")
    # B finishes «dos», adds a task and a lesson, then pulls.
    (b / "plan.md").write_text(PLAN.replace("- [ ] dos", "- [x] dos") + "- [ ] cuatro\n",
                               encoding="utf-8")
    (b / "lecciones.md").write_text("# Lecciones\n- de B\n", encoding="utf-8")
    _git(b, "commit", "-q", "-am", "B")
    _git(b, "pull", "-q", "--no-rebase", "origin", "main")
    plan = (b / "plan.md").read_text(encoding="utf-8")
    lecciones = (b / "lecciones.md").read_text(encoding="utf-8")
    assert "- [x] uno" in plan and "- [x] dos" in plan and "- [ ] cuatro" in plan
    assert "- de A" in lecciones and "- de B" in lecciones
    assert "<<<<<<<" not in plan + lecciones
    # Local things never travel: .dedalo/ stays out of the repo.
    assert ".dedalo" not in _git(b, "ls-files").stdout
