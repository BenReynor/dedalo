"""Dédalo without a screen: dedalo run / estado / gate."""

import json
import os
import subprocess
import sys

import pytest

from dedalo import cli, consentimiento, proyectos


def _proyecto(tmp_path):
    p = tmp_path / "p"
    (p / ".dedalo" / "scripts" / "gate_checks").mkdir(parents=True)
    (p / ".dedalo" / "estado").mkdir()
    (p / "plan.md").write_text("# P\n- [x] a\n- [ ] b\n", encoding="utf-8")
    chk = p / ".dedalo" / "scripts" / "gate_checks" / "01_ok.py"
    chk.write_text("def run(env):\n    env.ok('ok')\n    return 0\n", encoding="utf-8")
    return p


def test_estado_por_ruta(tmp_path, capsys):
    p = _proyecto(tmp_path)
    assert cli.main(["estado", str(p)]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert datos["tareas"] == {"hecha": 1, "pendiente": 1}


def test_estado_por_nombre_registrado(tmp_path, capsys):
    p = _proyecto(tmp_path)
    proyectos.guardar({"mio": {"ruta": str(p)}})
    assert cli.main(["estado", "mio"]) == 0
    assert json.loads(capsys.readouterr().out)["proyecto"] == "mio"


def test_sin_consentimiento_no_corre_el_gate(tmp_path, monkeypatch):
    p = _proyecto(tmp_path)
    monkeypatch.delenv("DEDALO_GATE_CONSENT", raising=False)
    assert cli.main(["gate", str(p)]) == 2
    assert not consentimiento.concedido(str(p))
    assert cli.main(["gate", str(p), "--confiar-gate"]) == 0


def test_run_sin_agentes_falla_con_codigo_2(tmp_path, monkeypatch):
    from dedalo import modelos
    p = _proyecto(tmp_path)
    monkeypatch.setattr(modelos, "agentes_operativos", lambda *a, **k: [])
    assert cli.main(["run", str(p), "--confiar-gate", "--hasta", ""]) == 2


def test_sin_plan_avisa(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(["estado", str(tmp_path)])


def test_python_m_dedalo_run_pasa_al_modo_sin_pantalla(tmp_path):
    p = _proyecto(tmp_path)
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen",
           "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(cli.__file__)))}
    r = subprocess.run([sys.executable, "-m", "dedalo", "estado", str(p)], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and '"pendiente": 1' in r.stdout


@pytest.mark.skipif(os.name == "nt", reason="bash fake agent")
def test_dedalo_run_completo_con_agente_falso(tmp_path, monkeypatch):
    from dedalo import modelos, net
    from tests.test_mcp_punta_a_punta import AGENTE
    if not net._probar():
        pytest.skip("the engine checks internet on start")
    p = tmp_path / "p"
    p.mkdir()
    for args in (["init", "-q", "-b", "master"], ["config", "user.email", "t@t"],
                 ["config", "user.name", "T"]):
        subprocess.run(["git", *args], cwd=p, check=True)
    (p / ".gitignore").write_text(".dedalo/\n", encoding="utf-8")
    (p / "plan.md").write_text("# PLAN\n\n- [ ] Modulo B\n  criterio: existe un archivo\n",
                               encoding="utf-8")
    checks = p / ".dedalo" / "scripts" / "gate_checks"
    checks.mkdir(parents=True)
    (checks / "01_ok.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    (checks / "01_ok.sh").chmod(0o755)
    (p / ".dedalo" / "estado").mkdir()
    subprocess.run(["git", "add", "-A"], cwd=p, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=p, check=True)
    agente = tmp_path / "bin" / "opencode"
    agente.parent.mkdir()
    agente.write_text(AGENTE, encoding="utf-8")
    agente.chmod(0o755)
    monkeypatch.setenv("PATH", f"{agente.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CLI_OPENCODE", str(agente))
    monkeypatch.setattr(modelos, "agentes_operativos", lambda *a, **k: ["opencode"])
    rc = cli.main(["run", str(p), "--agente", "opencode", "--revisor", "opencode",
                   "--hasta", "", "--iteraciones", "3", "--confiar-gate"])
    assert rc == 0
    assert "- [x] Modulo B" in (p / "plan.md").read_text(encoding="utf-8")


def test_gate_usa_el_venv_del_proyecto(tmp_path, monkeypatch):
    """`dedalo gate` by hand puts the project's .venv first, like the loop."""
    p = _proyecto(tmp_path)
    venv = p / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    venv.mkdir(parents=True)
    monkeypatch.setenv("PATH", os.pathsep.join(["/usr/bin", str(venv)]))
    vistos = {}

    def run_falso(argv, cwd=None, env=None):
        vistos["env"] = env
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(cli.subprocess, "run", run_falso)
    assert cli.main(["gate", str(p), "--confiar-gate"]) == 0
    assert vistos["env"]["PATH"].split(os.pathsep)[0] == str(venv)
    assert vistos["env"]["VIRTUAL_ENV"] == str(venv.parent)
