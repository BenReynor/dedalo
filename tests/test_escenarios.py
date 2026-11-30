"""Hidden test scenarios: the gate runs them, the agent only gets counts."""

import os

import pytest

from dedalo import escenarios, gate


def _proyecto(tmp_path):
    p = tmp_path / "p"
    (p / ".dedalo" / "scripts" / "gate_checks").mkdir(parents=True)
    (p / ".dedalo" / "estado").mkdir()
    chk = p / ".dedalo" / "scripts" / "gate_checks" / "01_ok.py"
    chk.write_text("def run(env):\n    env.ok('ok')\n    return 0\n", encoding="utf-8")
    (p / "plan.md").write_text("# P\n- [ ] t\n", encoding="utf-8")
    esc = p / ".dedalo" / "escenarios"
    esc.mkdir()
    return p, esc


def test_el_gate_solo_cuenta_los_escenarios(tmp_path, monkeypatch, capsys):
    p, esc = _proyecto(tmp_path)
    (esc / "acepta_pagos.py").write_text("import sys; print('SECRETO_DEL_ESCENARIO'); sys.exit(1)\n",
                                         encoding="utf-8")
    (esc / "login.py").write_text("print('ok')\n", encoding="utf-8")
    monkeypatch.delenv("DEDALO_GATE_AGENTE", raising=False)
    monkeypatch.setenv("DEDALO_GATE_FINAL", "1")  # untagged: the run's final gate
    assert gate.correr(str(p)) != 0
    salida = capsys.readouterr().out
    assert "escenarios ocultos: 1 de 2 fallaron" in salida
    assert "acepta_pagos" not in salida and "SECRETO_DEL_ESCENARIO" not in salida
    registro = (p / ".dedalo" / "estado" / "escenarios_ultimo.log").read_text(encoding="utf-8")
    assert "acepta_pagos.py: FALLÓ" in registro and "SECRETO_DEL_ESCENARIO" in registro


def test_el_gate_del_agente_no_los_corre(tmp_path, monkeypatch, capsys):
    p, esc = _proyecto(tmp_path)
    (esc / "falla.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    monkeypatch.setenv("DEDALO_GATE_AGENTE", "1")
    monkeypatch.setenv("DEDALO_GATE_FINAL", "1")
    assert gate.correr(str(p)) == 0
    assert "escenarios" not in capsys.readouterr().out


def test_todos_en_verde_y_ejemplo_ignorado(tmp_path, monkeypatch, capsys):
    p, esc = _proyecto(tmp_path)
    escenarios.crear_ejemplo(str(p))  # _ejemplo.sh is never run
    (esc / "ok.py").write_text("pass\n", encoding="utf-8")
    monkeypatch.delenv("DEDALO_GATE_AGENTE", raising=False)
    monkeypatch.setenv("DEDALO_GATE_FINAL", "1")
    assert gate.correr(str(p)) == 0
    assert "escenarios ocultos: 1/1" in capsys.readouterr().out


def test_carpeta_protegida_y_fuera_del_mapa():
    from dedalo import loop, mapeo
    assert ".dedalo/escenarios/" in loop.PROTEGIDOS_DEFECTO
    assert ".dedalo" in mapeo.IGNORADOS


def test_el_sandbox_del_gate_los_ve_y_el_del_agente_no(tmp_path):
    from dedalo import aislamiento as ai
    if os.name == "nt":
        pytest.skip("POSIX paths")
    esc = tmp_path / "esc"
    esc.mkdir()
    a = ai.Aislamiento.__new__(ai.Aislamiento)
    a.herramienta, a.copia, a.home, a.dir_red = "bwrap", str(tmp_path), str(tmp_path / "h"), "/r"
    a.solo_lectura = []
    agente, _ = a.envolver(["x"], {})
    gate_argv, _ = a.envolver(["x"], {}, lectura=[str(esc)])
    assert str(esc) not in " ".join(agente)
    assert f"--ro-bind {esc} {esc}" in " ".join(gate_argv)


@pytest.mark.skipif(os.name == "nt", reason="bash fake agent")
def test_una_tarea_que_no_cumple_un_escenario_no_se_commitea(tmp_path, monkeypatch):
    from unittest import mock

    import dedalo.net
    from dedalo import loop as _loop
    from tests.test_e2e_loop_python import _entorno, _git
    p = tmp_path / "proyecto"
    p.mkdir()
    for args in (("init", "-q", "-b", "master"), ("config", "user.email", "t@t"),
                 ("config", "user.name", "T")):
        _git(*args, cwd=p)
    (p / ".gitignore").write_text(".dedalo/\n", encoding="utf-8")
    (p / "plan.md").write_text("# PLAN\n\n- [ ] t1: crear modulo\n      criterio: existe\n",
                               encoding="utf-8")
    checks = p / ".dedalo" / "scripts" / "gate_checks"
    checks.mkdir(parents=True)
    (checks / "01_x.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    (checks / "01_x.sh").chmod(0o755)
    (p / ".dedalo" / "estado").mkdir()
    esc = p / ".dedalo" / "escenarios"
    esc.mkdir()
    # Acceptance the agent never sees: the module must print «hola».
    (esc / "saluda.py").write_text(
        "# tarea: crear modulo\n"
        "import subprocess, sys\n"
        "r = subprocess.run([sys.executable, 'src/nuevo.py'], capture_output=True, text=True)\n"
        "sys.exit(0 if 'hola' in r.stdout else 1)\n", encoding="utf-8")
    _git("add", "-A", cwd=p)
    _git("commit", "-q", "-m", "base", cwd=p)
    bin_ = tmp_path / "bin" / "opencode"
    bin_.parent.mkdir()
    bin_.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = "debug" ]; then echo "{}"; exit 0; fi\n'
        'if [ "$1" = "session" ]; then echo "[]"; exit 0; fi\n'
        'echo "$*" >> "$PROMPTS"\n'
        "mkdir -p src\nprintf 'print(\"adios\")\\n' > src/nuevo.py\n"
        'echo \'{"usage":{"input_tokens":1,"output_tokens":1}}\'\n', encoding="utf-8")
    bin_.chmod(0o755)
    for k, v in {**_entorno(bin_), "MAX_REINTENTOS": "2",
                 "PROMPTS": str(tmp_path / "prompts")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(p)
    with mock.patch.object(dedalo.net, "hay_internet", lambda: True):
        _loop.main([str(p / "plan.md")])
    plan = (p / "plan.md").read_text(encoding="utf-8")
    assert "- [B] t1" in plan
    prompts = (tmp_path / "prompts").read_text(encoding="utf-8")
    assert "escenarios ocultos: 1 de 1 fallaron" in prompts  # the agent got the count
    assert "saluda" not in prompts and "hola" not in prompts  # never the scenario itself


def test_cada_escenario_aplica_a_su_tarea_su_fase_o_al_final(tmp_path):
    p, esc = _proyecto(tmp_path)
    (esc / "a.py").write_text("# tarea: login\npass\n", encoding="utf-8")
    (esc / "b.py").write_text("# fase: FASE 2\npass\n", encoding="utf-8")
    (esc / "c.py").write_text("pass\n", encoding="utf-8")
    nombres = lambda rutas: sorted(os.path.basename(r) for r in rutas)  # noqa: E731
    assert nombres(escenarios.aplicables(str(p))) == []  # baseline: none
    assert nombres(escenarios.aplicables(str(p), "Pantalla de login", "pantalla",
                                         "FASE 1 — Base")) == ["a.py"]
    assert nombres(escenarios.aplicables(str(p), "Otra", "otra", "FASE 2 — Pagos")) == ["b.py"]
    assert nombres(escenarios.aplicables(str(p), "Otra", "login", "")) == ["a.py"]  # by id
    assert nombres(escenarios.aplicables(str(p), final=True)) == ["c.py"]


def test_el_baseline_no_corre_escenarios(tmp_path, monkeypatch, capsys):
    p, esc = _proyecto(tmp_path)
    (esc / "falla.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    for var in ("DEDALO_GATE_AGENTE", "DEDALO_TAREA_ACTUAL", "DEDALO_GATE_FINAL"):
        monkeypatch.delenv(var, raising=False)
    assert gate.correr(str(p)) == 0
