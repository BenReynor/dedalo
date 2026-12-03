#!/usr/bin/env python3
"""Tests for the portable orchestrator gate.py (port of gate.sh).

Mirror of tests/test_gate.py, but for the Python engine: it does NOT depend on
bash, so it also runs on Windows. Where the path without Git Bash matters, the
.py branch is forced by passing `bash=""` (empty string = "no bash"; `None`
means autodetect).

Verified contract (the same one loop.py consumes):
  · a check that fails -> rc != 0 and NEVER "[GATE] ✅ TODO OK";
  · a check that blows up -> rc != 0 (not a false green);
  · all OK -> rc 0 + "[GATE] ✅ TODO OK";
  · no checks or no gate_checks/ -> rc 0 with a warning;
  · with bash the .sh is preferred; without bash the .py is used.
"""

import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dedalo import gate  # noqa: E402

CHECK_FALLA = "def run(env):\n    env.fail('algo va mal')\n    return 1\n"
CHECK_OK = "def run(env):\n    env.ok('todo en orden')\n    return 0\n"
CHECK_REVIENTA = "def run(env):\n    raise RuntimeError('boom')\n"


def _escenario(tmp_path, checks):
    proyecto = tmp_path / "proyecto"
    (proyecto / "gate_checks").mkdir(parents=True)
    for nombre, cuerpo in checks.items():
        (proyecto / "gate_checks" / nombre).write_text(cuerpo, encoding="utf-8")
    return proyecto


def test_gate_falla_si_algun_check_falla(tmp_path, capsys):
    proyecto = _escenario(tmp_path, {"01_falla.py": CHECK_FALLA})
    rc = gate.correr(str(proyecto), bash="")
    salida = capsys.readouterr().out
    assert rc != 0, salida
    assert "TODO OK" not in salida, salida


def test_gate_pasa_si_todos_los_checks_pasan(tmp_path, capsys):
    proyecto = _escenario(tmp_path, {"01_ok.py": CHECK_OK})
    rc = gate.correr(str(proyecto), bash="")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "TODO OK" in salida, salida


def test_gate_check_que_revienta_no_da_verde(tmp_path, capsys):
    """A check with an exception must give rc != 0, not a silent false green."""
    proyecto = _escenario(tmp_path, {"01_boom.py": CHECK_REVIENTA})
    rc = gate.correr(str(proyecto), bash="")
    salida = capsys.readouterr().out
    assert rc != 0, salida
    assert "TODO OK" not in salida, salida


def test_gate_separa_un_check_que_falla_de_uno_que_pasa(tmp_path, capsys):
    """An early failure is not hidden behind a later check that passes."""
    proyecto = _escenario(tmp_path, {"01_falla.py": CHECK_FALLA,
                                     "02_ok.py": CHECK_OK})
    rc = gate.correr(str(proyecto), bash="")
    salida = capsys.readouterr().out
    assert rc != 0, salida
    assert "TODO OK" not in salida, salida
    assert "01_falla.py" in salida, salida


def test_gate_sin_checks_no_falla(tmp_path, capsys):
    proyecto = _escenario(tmp_path, {})
    rc = gate.correr(str(proyecto), bash="")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "se asume OK" in salida, salida


def test_gate_sin_dir_checks_avisa_y_no_falla(tmp_path, capsys):
    proyecto = tmp_path / "p"
    proyecto.mkdir()
    rc = gate.correr(str(proyecto), bash="")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "se asume OK" in salida, salida


def test_gate_check_sin_run_se_omite_avisando(tmp_path, capsys):
    proyecto = _escenario(tmp_path, {"01_x.py": "x = 1\n"})
    rc = gate.correr(str(proyecto), bash="")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "sin función run()" in salida, salida


@pytest.mark.skipif(shutil.which("bash") is None, reason="sin bash")
def test_prefiere_sh_con_bash_y_py_sin_bash(tmp_path, capsys):
    """With bash the .sh check wins; without bash the .py with the same prefix is used."""
    proyecto = _escenario(tmp_path, {"01_x.py": CHECK_FALLA})
    (proyecto / "gate_checks" / "01_x.sh").write_text(
        'ok "sh gana"\n', encoding="utf-8")
    # With bash -> the .sh runs (green even though the .py would fail).
    assert gate.correr(str(proyecto), bash=shutil.which("bash")) == 0
    capsys.readouterr()
    # Without bash -> the .py runs (red).
    assert gate.correr(str(proyecto), bash="") != 0


def test_env_django_define_db_check_por_defecto(tmp_path):
    """Django backend (manage.py): DB_CHECK takes the pg_isready from _env.sh.

    Regression: the Django branch called `_db_por_defecto`, which did not
    exist, and blew up with NameError. It only activates with manage.py, which
    is why no test covered it until now."""
    from dedalo import gate_env
    proyecto = tmp_path / "p"
    (proyecto / "Backend").mkdir(parents=True)
    (proyecto / "Backend" / "manage.py").write_text("", encoding="utf-8")
    env = gate_env.detectar(str(proyecto),
                            environ={"PY_BACKEND": "/usr/bin/python3"})
    assert env.db_check is not None
    assert "pg_isready" in env.db_check.shell


def _proyecto_django(tmp_path):
    proyecto = tmp_path / "p"
    (proyecto / "Backend").mkdir(parents=True)
    (proyecto / "Backend" / "manage.py").write_text("", encoding="utf-8")
    return proyecto


def test_es_local_detecta_hosts_locales():
    from dedalo.gate_env import _es_local
    assert _es_local("http://localhost:8000")
    assert _es_local("http://127.0.0.1:8000/api/token/")
    assert _es_local("http://0.0.0.0:8000")
    assert not _es_local("https://miservidor.com")
    assert not _es_local("http://10.0.0.5:8000")
    assert not _es_local("")


def test_credenciales_dev_solo_para_localhost(tmp_path):
    """admin/admin123 is a development scaffold: NEVER to a remote host."""
    from dedalo import gate_env
    proyecto = _proyecto_django(tmp_path)

    local = gate_env.detectar(str(proyecto), environ={
        "PY_BACKEND": "/usr/bin/python3",
        "SERVE_URL": "http://localhost:8000"})
    assert local.usuario == "admin" and local.clave == "admin123"

    remoto = gate_env.detectar(str(proyecto), environ={
        "PY_BACKEND": "/usr/bin/python3",
        "SERVE_URL": "https://produccion.example.com",
        "TOKEN_URL": "https://produccion.example.com/api/token/"})
    assert remoto.usuario == "" and remoto.clave == ""


def test_credenciales_explicitas_se_respetan(tmp_path):
    from dedalo import gate_env
    proyecto = _proyecto_django(tmp_path)
    env = gate_env.detectar(str(proyecto), environ={
        "PY_BACKEND": "/usr/bin/python3",
        "SERVE_URL": "https://produccion.example.com",
        "USUARIO": "ana", "CLAVE": "secreta"})
    assert env.usuario == "ana" and env.clave == "secreta"


def test_entorno_detener_limpia_el_grupo_lanzado(tmp_path):
    """The backend check may only stop the group it started itself."""
    from dedalo import gate_env

    env = gate_env.Entorno(
        proyecto=str(tmp_path), backend_dir=str(tmp_path), frontend_dir="",
        py_backend=sys.executable, py_frontend="", db_check=None,
        migrate_check=None, test_cmd=None,
        serve_cmd=gate_env.Comando(
            argv=[sys.executable, "-c", "import time; time.sleep(60)"]),
        serve_url="", token_url="", usuario="", clave="", endpoints=[])
    proc = env.lanzar(env.serve_cmd)
    assert proc is not None and proc.poll() is None
    assert env.detener(proc, espera=1) is True
    assert proc.poll() is not None


@pytest.mark.skipif(not shutil.which("bash") or os.name == "nt",
                    reason='requires bash; Windows forbids `"` in file names')
def test_sh_con_comillas_y_dolar_en_la_ruta(tmp_path, capsys):
    """Quotes or `$(...)` in the project path must not break out of bash -c."""
    proyecto = tmp_path / 'p "x" $(touch PWNED)'
    (proyecto / "gate_checks").mkdir(parents=True)
    (proyecto / "gate_checks" / "01_x.sh").write_text(
        'ok "ruta $PROYECTO"\n', encoding="utf-8")
    assert gate.correr(str(proyecto), bash=shutil.which("bash")) == 0
    assert str(proyecto) in capsys.readouterr().out
    assert not any(p.name == "PWNED" for p in tmp_path.rglob("PWNED"))


def test_juez_recibe_los_checks_que_ya_pasaron(tmp_path, capsys, monkeypatch):
    """The read-only judge rejected a criterio over "tsc/cargo test pass" right
    after the gate ran them green: it must see the earlier results."""
    monkeypatch.delenv("GATE_CHECKS_OK", raising=False)
    juez = ("import os\n\ndef run(env):\n"
            "    print('VISTO OK=' + os.environ.get('GATE_CHECKS_OK', ''))\n"
            "    print('VISTO FALLO=' + os.environ.get('GATE_CHECKS_FALLO', ''))\n"
            "    return 0\n")
    proyecto = _escenario(tmp_path, {"01_ok.py": CHECK_OK, "02_falla.py": CHECK_FALLA,
                                     "98_criterio.py": juez})
    gate.correr(str(proyecto), bash="")
    salida = capsys.readouterr().out
    assert "VISTO OK=01_ok.py" in salida
    assert "VISTO FALLO=02_falla.py" in salida


def test_prompt_del_juez_no_rechaza_por_lo_que_el_criterio_no_pide(tmp_path):
    """On ARGUS (2026-11-28) judges and reviewers blocked finished tasks over
    edge cases the criterion never mentioned: both prompts now say so."""
    import importlib.util
    from types import SimpleNamespace
    ruta = os.path.join(os.path.dirname(gate.__file__), "plantillas_data",
                        "gate_checks", "98_criterio.py")
    spec = importlib.util.spec_from_file_location("criterio98", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    prompt = mod._prompt(SimpleNamespace(proyecto=str(tmp_path)), "hace X")
    assert "no pide NO es motivo" in prompt
    with open(ruta.replace(".py", ".sh"), encoding="utf-8") as f:
        assert "no pide NO es motivo" in f.read()


def test_el_gate_del_agente_omite_al_juez(tmp_path, capsys, monkeypatch):
    """The agent runs .dedalo/estado/gate inside its sandbox: the judge there
    gave a misleading "no verdict"; the loop's own gate still runs it."""
    juez = "def run(env):\n    print('JUEZ CORRIDO')\n    return 0\n"
    proyecto = _escenario(tmp_path, {"01_ok.py": CHECK_OK, "98_criterio.py": juez})
    monkeypatch.setenv("DEDALO_GATE_AGENTE", "1")
    assert gate.correr(str(proyecto), bash="") == 0
    salida = capsys.readouterr().out
    assert "JUEZ CORRIDO" not in salida and "98_criterio omitido" in salida
    monkeypatch.delenv("DEDALO_GATE_AGENTE")
    gate.correr(str(proyecto), bash="")
    assert "JUEZ CORRIDO" in capsys.readouterr().out


def test_el_lanzador_del_agente_marca_su_gate(tmp_path):
    from types import SimpleNamespace

    from dedalo import loop
    if os.name == "nt":
        pytest.skip("sin lanzador en Windows")
    (tmp_path / ".dedalo").mkdir()
    rel = loop._lanzador_gate(SimpleNamespace(proyecto=str(tmp_path)))
    assert "DEDALO_GATE_AGENTE=1" in (tmp_path / rel).read_text(encoding="utf-8")


def test_gate_sh_a_mano_corre_el_mismo_gate_que_el_loop(tmp_path):
    """gate.sh by hand only ran the bash checks; the loop also runs the .py
    ones. With the loop's launcher present, gate.sh delegates to it."""
    bash = shutil.which("bash")
    if not bash or os.name == "nt":
        pytest.skip("sin bash")
    plantilla = os.path.join(os.path.dirname(gate.__file__), "plantillas_data", "gate.sh")
    scripts = tmp_path / ".dedalo" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "gate.sh").write_text(open(plantilla, encoding="utf-8").read(), encoding="utf-8")
    (scripts / "gate_checks").mkdir()
    (scripts / "gate_checks" / "01_x.py").write_text(CHECK_OK, encoding="utf-8")
    estado = tmp_path / ".dedalo" / "estado"
    estado.mkdir()
    (estado / "gate").write_text("#!/bin/sh\necho LANZADOR \"$@\"\n", encoding="utf-8")
    (estado / "gate").chmod(0o755)
    import subprocess
    p = subprocess.run([bash, str(scripts / "gate.sh"), "--solo", "01"],
                       capture_output=True, text=True)
    assert p.stdout.strip() == "LANZADOR --solo 01"
    (estado / "gate").unlink()
    p = subprocess.run([bash, str(scripts / "gate.sh")], capture_output=True, text=True)
    assert "checks .py que este script no ejecuta" in p.stdout


def test_gate_de_tarea_selecciona_checks_mas_juez_y_extra(tmp_path, capsys, monkeypatch):
    juez = "def run(env):\n    print('JUEZ')\n    return 0\n"
    rust = "def run(env):\n    print('RUST')\n    return 0\n"
    proyecto = _escenario(tmp_path, {"01_ok.py": CHECK_OK, "03_test_rust.py": rust,
                                     "98_criterio.py": juez})
    monkeypatch.setenv("DEDALO_GATE_SELECCION", "rust")
    monkeypatch.setenv("DEDALO_GATE_EXTRA", "false")
    assert gate.correr(str(proyecto), bash="") != 0
    salida = capsys.readouterr().out
    assert "checks de esta tarea: 03_test_rust, 98_criterio" in salida
    assert "RUST" in salida and "JUEZ" in salida and "✗ gate+: false" in salida
    assert gate.nombres_sin_check(str(proyecto), "rust, i18n") == ["i18n"]


def _modulo_juez():
    import importlib.util
    ruta = os.path.join(os.path.dirname(__file__), "..", "dedalo", "plantillas_data",
                        "gate_checks", "98_criterio.py")
    spec = importlib.util.spec_from_file_location("criterio98b", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_juez_ignora_el_ejemplo_del_prompt_que_codex_repite():
    """codex exec echoes the prompt after its answer: the prompt's sample
    {"met": false, "reason": "<qué falta…>"} must not become the verdict."""
    mod = _modulo_juez()
    prompt = ('Responde con JSON:\n{"met": true, "reason": "<por qué se cumple, máx 120 caracteres>"}   o\n'
              '{"met": false, "reason": "<qué falta, máx 120 caracteres>"}')
    respuesta = '{"met": true, "reason": "el comando /antirol tiene persona y motivo"}'
    salida = respuesta + "\nuser\n" + prompt.replace("\n", "\n ") + "\n"  # echo, not verbatim
    assert mod._veredicto(salida, prompt) == ("true", "el comando /antirol tiene persona y motivo")
    # Only the echoed example, no answer: no verdict (it is retried, never a rejection).
    assert mod._veredicto("user\n" + prompt.replace("\n", "\n "), prompt)[0] == ""


def test_juez_sin_veredicto_real_se_repite_una_vez(tmp_path, monkeypatch, capsys):
    mod = _modulo_juez()
    llamadas = []

    def invocar(agente, cli, prompt, modelo, timeout, proyecto):
        llamadas.append(1)
        if len(llamadas) == 1:  # first call: only the echoed example
            return 'user\n {"met": false, "reason": "<qué falta, máx 120 caracteres>"}', 0
        return '{"met": true, "reason": "cumple"}', 0

    monkeypatch.setenv("CRITERIO", "algo")
    monkeypatch.setattr(mod, "_invocar", invocar)
    monkeypatch.setattr(mod, "_elegir_agente", lambda: "codex")
    monkeypatch.setattr(mod.shutil, "which", lambda c: "/bin/" + c)

    class Env:
        proyecto = str(tmp_path)
        fallos = []

        def fail(self, m):
            self.fallos.append(m)

        def aviso(self, m):
            pass

    monkeypatch.setattr(mod, "_prompt", lambda env, c: "PROMPT")
    env = Env()
    assert mod.run(env) == 0 and len(llamadas) == 2 and not env.fallos
    assert "criterio cumplido — cumple" in capsys.readouterr().out
