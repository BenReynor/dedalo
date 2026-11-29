#!/usr/bin/env python3
"""Tests for multi-agent support (opencode / codex / claude).

No subscription is required: fake CLIs are created in a temporary PATH and the
real template functions are exercised (auto-detection, invocation flags, abort
on missing login, and criteria judge) plus the detection of installed agents
that the GUI uses.
"""

import os
import shutil
import stat
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JUEZ = os.path.join(RAIZ, "dedalo", "plantillas_data",
                    "gate_checks", "98_criterio.sh")

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or os.name == "nt",
    reason="harness POSIX (CLIs falsos en bash): se valida en Linux")


def _extraer_funcion(texto, nombre):
    """Returns the text of `nombre() { ... }` using brace balancing."""
    inicio = texto.index(f"{nombre}() {{")
    i = texto.index("{", inicio)
    profundidad = 0
    for j in range(i, len(texto)):
        if texto[j] == "{":
            profundidad += 1
        elif texto[j] == "}":
            profundidad -= 1
            if profundidad == 0:
                return texto[inicio:j + 1]
    raise AssertionError(f"no se pudo extraer {nombre}")


# run_agente depends on ejecutar_esperando and the AGENTE_PID/PID_HIJO
# variables. Any harness that extracts it must include these pieces, or it
# will get "command not found" (rc=127) instead of the real exit code.


def _cli_falso(directorio, nombre, cuerpo):
    """Writes an executable CLI that logs its arguments and returns cuerpo."""
    ruta = os.path.join(directorio, nombre)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("#!/usr/bin/env bash\n"
                'printf "%s\\n" "$*" >> "$REG_ARGS"\n')
        f.write(cuerpo)
    os.chmod(ruta, os.stat(ruta).st_mode | stat.S_IEXEC | stat.S_IXGRP
             | stat.S_IXOTH)
    return ruta


# ---------- session state (login) ----------

def _monkey_cli(monkeypatch, modelos, tmp_path, disponibles, cuerpos):
    """Fakes `which` and each CLI's content to probe its session."""
    d = str(tmp_path)
    for nombre in disponibles:
        _cli_falso(d, nombre, cuerpos[nombre])
    monkeypatch.setattr(modelos.shutil, "which", lambda n: (
        os.path.join(d, n) if n in disponibles else None))
    monkeypatch.setenv("HOME", str(tmp_path))
    modelos.invalidar_cache()


def test_sesion_detecta_sin_login(monkeypatch, tmp_path):
    from dedalo import modelos

    _monkey_cli(monkeypatch, modelos, tmp_path, {"claude"},
                {"claude": 'echo "Not logged in · Please run /login"\n'})
    assert modelos.sesion_agente("claude") is False


def test_sesion_detecta_login_correcto(monkeypatch, tmp_path):
    from dedalo import modelos

    _monkey_cli(monkeypatch, modelos, tmp_path, {"claude"},
                {"claude": 'echo "pong"\n'})
    assert modelos.sesion_agente("claude") is True


def test_sesion_opencode_es_desconocida_sin_credenciales(monkeypatch, tmp_path):
    """`opencode auth list` always returns 0: 0 credentials is not proof
    that it does not work (the catalog's free models do not need a key)."""
    from dedalo import modelos

    _monkey_cli(monkeypatch, modelos, tmp_path, {"opencode"},
                {"opencode": 'echo "0 credentials"\n'})
    assert modelos.sesion_agente("opencode") is None


def test_sesion_opencode_con_variables_de_entorno_es_valida(monkeypatch, tmp_path):
    """Credentials via environment variables ARE a valid session.

    `opencode auth list` prints the env var names (e.g. OPENAI_API_KEY) in its
    environment section; those names must not be mistaken for the missing-login
    marker, which is what used to happen.
    """
    from dedalo import modelos

    salida = ('echo "  0 credentials"\n'
              'echo "Environment"\n'
              'echo "  OpenAI OPENAI_API_KEY"\n'
              'echo "  5 environment variables"\n')
    _monkey_cli(monkeypatch, modelos, tmp_path, {"opencode"},
                {"opencode": salida})
    assert modelos.sesion_agente("opencode") is True
    assert modelos.agentes_operativos() == ["opencode"]


def test_sesion_opencode_sin_credenciales_ni_entorno(monkeypatch, tmp_path):
    """0 credentials and 0 environment variables: there is nothing to use."""
    from dedalo import modelos

    salida = ('echo "  0 credentials"\n'
              'echo "  0 environment variables"\n')
    _monkey_cli(monkeypatch, modelos, tmp_path, {"opencode"},
                {"opencode": salida})
    assert modelos.sesion_agente("opencode") is False


def test_sesion_timeout_es_desconocida(monkeypatch, tmp_path):
    from dedalo import modelos

    _monkey_cli(monkeypatch, modelos, tmp_path, {"claude"},
                {"claude": "sleep 30\n"})
    modelos.SONDA_SESION["claude"] = (["-p", "ping"], 1)
    try:
        assert modelos.sesion_agente("claude") is None
    finally:
        modelos.SONDA_SESION["claude"] = (
            ["-p", "--output-format", "text", "ping"], 20)


def test_sesion_se_cachea(monkeypatch, tmp_path):
    from dedalo import modelos

    _monkey_cli(monkeypatch, modelos, tmp_path, {"claude"},
                {"claude": 'echo "Not logged in"\n'})
    assert modelos.sesion_agente("claude") is False
    # Second call: it does not launch the CLI again (False would be cached).
    modelos.shutil.which = lambda n: (_ for _ in ()).throw(
        AssertionError("no debe volver a sondear"))
    assert modelos.sesion_agente("claude") is False


def test_agentes_operativos_excluye_sin_login(monkeypatch, tmp_path):
    """The agent without a session is detected but not offered for work."""
    from dedalo import modelos

    _monkey_cli(monkeypatch, modelos, tmp_path, {"opencode", "claude"},
                {"opencode": 'echo "0 credentials"\n',
                 "claude": 'echo "Not logged in · Please run /login"\n'})
    assert modelos.agentes_instalados() == ["opencode", "claude"]
    assert modelos.agentes_operativos() == ["opencode"]
    assert modelos.agente_por_defecto() == "opencode"


def test_agentes_operativos_con_dos_con_sesion(monkeypatch, tmp_path):
    from dedalo import modelos

    _monkey_cli(monkeypatch, modelos, tmp_path, {"codex", "claude"},
                {"codex": 'echo "pong"\n', "claude": 'echo "pong"\n'})
    assert modelos.agentes_operativos() == ["codex", "claude"]


def test_agentes_operativos_ignora_no_instalado(monkeypatch, tmp_path):
    from dedalo import modelos

    _monkey_cli(monkeypatch, modelos, tmp_path, {"claude"},
                {"claude": 'echo "Not logged in"\n'})
    assert modelos.agentes_operativos() == []
    assert modelos.agente_por_defecto() == ""


def test_estado_agentes_tecnifica(monkeypatch, tmp_path):
    from dedalo import modelos

    _monkey_cli(monkeypatch, modelos, tmp_path, {"claude"},
                {"claude": 'echo "Not logged in"\n'})
    por_nombre = {e["nombre"]: e for e in modelos.estado_agentes()}
    assert por_nombre["opencode"]["instalado"] is False
    assert por_nombre["codex"]["instalado"] is False
    assert por_nombre["claude"]["instalado"] is True
    assert por_nombre["claude"]["sesion"] is False
    assert por_nombre["claude"]["ruta"].endswith("claude")


# ---------- detection of installed agents (Python / GUI) ----------

def test_agentes_instalados_respeta_preferencia(tmp_path):
    from dedalo import modelos

    d = str(tmp_path)
    _cli_falso(d, "claude", "exit 0\n")
    _cli_falso(d, "codex", "exit 0\n")

    # Only codex and claude exist: opencode must NOT win even though it is first
    # in the preference list. HOME isolated so the test machine's
    # ~/.opencode/bin fallback does not leak in.
    monkey = pytest.MonkeyPatch()
    monkey.setattr(modelos.shutil, "which", lambda n: (
        os.path.join(d, n) if n in ("codex", "claude") else None))
    monkey.setenv("HOME", str(tmp_path))
    try:
        assert modelos.agentes_instalados() == ["codex", "claude"]
        assert modelos.agente_por_defecto() == "codex"
        assert modelos.ruta_binario("opencode") == ""
        assert modelos.agentes_instalados(preferidos=("claude", "codex")) == [
            "claude", "codex"]
    finally:
        monkey.undo()


def test_agentes_instalados_vacio_no_inventa(tmp_path):
    from dedalo import modelos

    monkey = pytest.MonkeyPatch()
    monkey.setattr(modelos.shutil, "which", lambda n: None)
    monkey.setenv("HOME", str(tmp_path))
    try:
        assert modelos.agentes_instalados() == []
        assert modelos.agente_por_defecto() == ""
    finally:
        monkey.undo()


def test_ruta_binario_usa_fallback_dot_dir(tmp_path):
    """Installed at ~/.codex/bin/codex and outside PATH: it must resolve."""
    from dedalo import modelos

    d = tmp_path / ".codex" / "bin"
    d.mkdir(parents=True)
    binario = d / "codex"
    binario.write_text("#!/usr/bin/env bash\nexit 0\n")
    binario.chmod(0o755)

    monkey = pytest.MonkeyPatch()
    monkey.setattr(modelos.shutil, "which", lambda n: None)
    monkey.setenv("HOME", str(tmp_path))
    try:
        assert modelos.ruta_binario("codex") == str(binario)
        assert modelos.ruta_binario("claude") == ""
    finally:
        monkey.undo()


# ---------- auto-detection in bash ----------


# ---------- invocation per CLI ----------


# ---------- authentication ----------


# ---------- corroboration: was there work in the iteration? ----------


# ---------- versatile criteria judge ----------

def _harness_juez(tmp_path, cuerpo, veredicto, extra_env=None):
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    _cli_falso(str(d), "claude", cuerpo)
    (tmp_path / "juez.sh").write_text(
        _leer_juez(), encoding="utf-8")
    env = {"PATH": f"{d}:/usr/bin:/bin", "HOME": str(tmp_path),
           "CRITERIO": "existe la función f()",
           "AGENTE_JUEZ": "claude",
           "CLI_CLAUDE": str(d / "claude"),
           "REG_ARGS": str(tmp_path / "args"),
           "TIMEOUT_JUEZ": "15"}
    env.update(extra_env or {})
    return subprocess.run(
        ["bash", str(tmp_path / "juez.sh")],
        capture_output=True, text=True, timeout=30, env=env), veredicto


def _leer_juez():
    with open(JUEZ, encoding="utf-8") as f:
        return f.read()


def test_juez_con_claude_acepta_veredicto(tmp_path):
    r, _ = _harness_juez(
        tmp_path,
        'echo \'{"met": true, "reason": "la función existe"}\'\n', True)
    assert r.returncode == 0, r.stderr
    assert "juez: agente=claude" in r.stdout
    assert "MODELO_JUEZ no aplica a claude" in r.stdout
    assert "criterio cumplido" in r.stdout
    args = (tmp_path / "args").read_text()
    assert "-p" in args
    assert "--model" not in args


def test_juez_con_claude_rechaza_veredicto(tmp_path):
    r, _ = _harness_juez(
        tmp_path,
        'echo \'{"met": false, "reason": "falta la función"}\'\n', False)
    assert r.returncode != 0, r.stdout
    assert "NO cumplido" in r.stdout


def test_juez_omitido_si_falla_el_cli(tmp_path):
    """The judge never blocks: if the CLI fails, it exits 0 with a warning."""
    r, _ = _harness_juez(tmp_path, "exit 3\n", None)
    assert r.returncode == 0, r.stdout
    assert "se omite" in r.stdout


def test_juez_auto_sigue_al_agente_de_tarea(tmp_path):
    r, _ = _harness_juez(
        tmp_path,
        'echo \'{"met": true, "reason": "ok"}\'\n', True,
        extra_env={"AGENTE_JUEZ": "auto", "AGENTE_TAREA": "claude"})
    assert "juez: agente=claude" in r.stdout


def test_juez_envia_agente_que_evalua(tmp_path):
    """The judge's prompt must reach the CLI with the criteria inside."""
    r, _ = _harness_juez(
        tmp_path,
        'printf "%s\\n" "$*" > "$REG_ARGS"\n'
        'echo \'{"met": true, "reason": "ok"}\'\n', True)
    assert r.returncode == 0, r.stderr
    args = (tmp_path / "args").read_text()
    assert "JUEZ" in args
    assert "existe la función f()" in args


def test_juez_sin_agentes_omitido(tmp_path):
    """With no CLI available the judge is skipped without breaking the gate."""
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    (tmp_path / "juez.sh").write_text(_leer_juez(), encoding="utf-8")
    r = subprocess.run(
        ["bash", str(tmp_path / "juez.sh")],
        capture_output=True, text=True, timeout=30,
        env={"PATH": f"{d}:/usr/bin:/bin", "HOME": str(tmp_path),
             "CRITERIO": "existe la función f()", "AGENTE_JUEZ": "claude",
             "CLI_CLAUDE": str(d / "no-existe")})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no disponible" in r.stdout


def test_juez_sin_criterio_omitido(tmp_path):
    (tmp_path / "juez.sh").write_text(_leer_juez(), encoding="utf-8")
    r = subprocess.run(
        ["bash", str(tmp_path / "juez.sh")],
        capture_output=True, text=True, timeout=30,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "sin CRITERIO" in r.stdout


def test_configuracion_expone_agentes_conocidos():
    from dedalo import configuracion as cfg

    assert "auto" in cfg.AGENTES_DISPONIBLES
    assert set(cfg.AGENTES_CONOCIDOS) == {"opencode", "codex", "claude"}
    assert cfg.AGENTE_DEFECTO == "auto"


