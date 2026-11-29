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


PLAN_GRUPO = """# PLAN

## FASE 1
- [ ] uno
  id: uno
- [ ] dos
  id: dos
- [ ] tres
  id: tres
  depende: uno
- [ ] de beto
  id: suya
  responsable: beto
"""


def _dos_clones(tmp_path, plan):
    origen = tmp_path / "origen.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origen))
    clones = []
    for nombre in ("ana", "beto"):
        c = tmp_path / nombre
        _git(tmp_path, "clone", "-q", str(origen), str(c))
        _git(c, "config", "user.email", f"{nombre}@x")
        _git(c, "config", "user.name", nombre)
        clones.append(c)
    (clones[0] / "plan.md").write_text(plan, encoding="utf-8")
    _git(clones[0], "add", "-A")
    _git(clones[0], "commit", "-q", "-m", "base")
    _git(clones[0], "push", "-q", "origin", "main")
    _git(clones[1], "pull", "-q", "origin", "main")
    return clones


def test_reparto_con_push_rechazado_y_dependencia_entre_personas(tmp_path):
    ana, beto = _dos_clones(tmp_path, PLAN_GRUPO)
    asignadas = []
    gh = lambda repo, issue, user: asignadas.append((issue, user))  # noqa: E731
    # Ana takes «uno»: reserved in main.
    titulo, nota = grupo.tomar_tarea(str(ana), PLAN_GRUPO, "ana", gh=gh)
    assert (titulo, nota) == ("uno", "reservada en main")
    remoto = grupo.plan_remoto(str(beto))
    assert "- [ ] uno\n  id: uno\n  responsable: ana" in remoto
    # Beto still has the old plan locally: «uno» is not offered (taken in main),
    # «dos» is free; «tres» waits for «uno» to be done in main; his own task too.
    opciones = grupo.candidatas(PLAN_GRUPO, remoto, "beto")
    assert [t for t, _ in opciones] == ["dos", "de beto"]
    titulo, _nota = grupo.tomar_tarea(str(beto), PLAN_GRUPO, "beto", gh=gh)
    assert titulo == "dos"
    # Ana finishes «uno» and pushes it; now Beto may start «tres».
    _git(ana, "pull", "-q", "--no-rebase", "origin", "main")
    plan_ana = (ana / "plan.md").read_text(encoding="utf-8").replace("- [ ] uno", "- [x] uno")
    (ana / "plan.md").write_text(plan_ana, encoding="utf-8")
    _git(ana, "commit", "-q", "-am", "uno hecha")
    _git(ana, "push", "-q", "origin", "main")
    opciones = grupo.candidatas(PLAN_GRUPO, grupo.plan_remoto(str(beto)), "beto")
    assert "tres" in [t for t, _ in opciones]


def test_push_rechazado_vuelve_a_mirar_el_plan(tmp_path, monkeypatch):
    ana, beto = _dos_clones(tmp_path, PLAN_GRUPO)
    reales = grupo.reservar
    llamadas = []

    def reservar(repo, titulo, usuario, *a, **k):
        llamadas.append(titulo)
        if len(llamadas) == 1:
            # Ana pushes her reservation of «uno» just before Beto's push.
            assert reales(str(ana), "uno", "ana")
            return reales(repo, titulo, usuario, *a, **k)  # rejected: stale base
        return reales(repo, titulo, usuario, *a, **k)
    monkeypatch.setattr(grupo, "reservar", reservar)
    titulo, _nota = grupo.tomar_tarea(str(beto), PLAN_GRUPO, "beto")
    assert llamadas[0] == "uno" and titulo == "dos"


def test_issue_enlazada_se_asigna_en_github(tmp_path):
    plan = PLAN_GRUPO.replace("  id: uno\n", "  id: uno\n  issue: #12\n")
    ana, _beto = _dos_clones(tmp_path, plan)
    asignadas = []
    assert grupo.reservar(str(ana), "uno", "ana",
                          gh=lambda repo, issue, user: asignadas.append((issue, user)))
    assert asignadas == [("12", "ana")]


def test_el_motor_toma_la_tarea_del_grupo(tmp_path):
    from types import SimpleNamespace

    from dedalo import loop
    ana, _beto = _dos_clones(tmp_path, PLAN_GRUPO)
    cfg = SimpleNamespace(proyecto=str(ana), plan_md=str(ana / "plan.md"),
                          log=str(tmp_path / "log"), grupo_usuario="ana", grupo_rama="main")
    assert loop.siguiente_tarea(cfg) == "uno"
    assert "- [ ] uno\n  id: uno\n  responsable: ana" in (ana / "plan.md").read_text()
    assert "GRUPO: «uno» para ana (reservada en main)" in (tmp_path / "log").read_text()
