"""Changes by delta against ESPEC.md (OpenSpec style)."""

import json
import os

import pytest

from dedalo import cambios

ESPEC = """# Especificación

## Acceso
### Requisito: Login
Se entra con email y contraseña.

### Requisito: Login solo con email
No hay otras formas de entrar.

## Datos
### Requisito: Exportar CSV
El panel exporta un CSV.
"""

CAMBIO = """# Cambio: login-google — Entrar con Google

## Por qué
Los usuarios piden entrar sin crear contraseña.

## AÑADIDO
### Requisito: Login con Google
Se puede entrar con una cuenta de Google.

## MODIFICADO
### Requisito: Login
Se entra con email y contraseña o con Google.

## ELIMINADO
### Requisito: Login solo con email

## Tareas
- [ ] Botón «Entrar con Google»
  criterio: el botón inicia el flujo OAuth; test en tests/test_google.py
"""


def _proyecto(tmp_path):
    (tmp_path / "ESPEC.md").write_text(ESPEC, encoding="utf-8")
    (tmp_path / "plan.md").write_text("# PLAN\n\n## FASE 1\n- [x] base\n", encoding="utf-8")
    ruta = cambios.nuevo(str(tmp_path), "login-google", "Entrar con Google")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(CAMBIO)
    return tmp_path


def test_plantilla_y_ids():
    assert "## AÑADIDO" in cambios.PLANTILLA and "## Tareas" in cambios.PLANTILLA
    with pytest.raises(ValueError):
        cambios.nuevo("/tmp", "Con Espacios")


def test_validar_contra_la_especificacion(tmp_path):
    p = _proyecto(tmp_path)
    assert cambios.validar(str(p), "login-google") == []
    malo = CAMBIO.replace("### Requisito: Login\nSe entra", "### Requisito: Logn\nSe entra")
    malo = malo.replace("### Requisito: Login con Google", "### Requisito: Exportar CSV")
    with open(cambios.ruta_cambio(str(p), "login-google"), "w", encoding="utf-8") as f:
        f.write(malo)
    errores = cambios.validar(str(p), "login-google")
    assert any("Logn" in e for e in errores) and any("Exportar CSV" in e for e in errores)
    assert cambios.validar(str(p), "no-existe")


def test_aplicar_y_archivar_fusiona_el_delta(tmp_path):
    p = _proyecto(tmp_path)
    assert cambios.aplicar(str(p), "login-google") == 1
    plan = (p / "plan.md").read_text(encoding="utf-8")
    assert "## CAMBIO login-google — Entrar con Google | cambio: login-google" in plan
    assert "- [ ] Botón «Entrar con Google»" in plan
    with pytest.raises(ValueError):
        cambios.aplicar(str(p), "login-google")  # not twice
    with pytest.raises(ValueError):
        cambios.archivar(str(p), "login-google")  # tasks not done yet
    assert cambios.listar(str(p))[0]["estado"] == "en plan"
    (p / "plan.md").write_text(plan.replace("- [ ] Botón", "- [x] Botón"), encoding="utf-8")
    assert cambios.listar(str(p))[0]["estado"] == "terminado"
    destino = cambios.archivar(str(p), "login-google")
    espec = (p / "ESPEC.md").read_text(encoding="utf-8")
    assert "### Requisito: Login con Google" in espec
    assert "o con Google" in espec and "Login solo con email" not in espec
    assert "Exportar CSV" in espec  # untouched requirements stay
    assert os.path.isfile(os.path.join(destino, "cambio.md"))
    assert cambios.listar(str(p)) == []


def test_contexto_para_el_prompt(tmp_path):
    p = _proyecto(tmp_path)
    texto = cambios.contexto_para_prompt(str(p), "## CAMBIO login-google — x | cambio: login-google")
    assert "Login con Google" in texto and "[ELIMINADO] Requisito: Login solo con email" in texto
    assert cambios.contexto_para_prompt(str(p), "## FASE 1") == ""


def test_cambios_por_mcp(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from dedalo import mcp_server as m
    p = _proyecto(tmp_path)
    monkeypatch.setattr(m.proyectos, "cargar", lambda: {"p1": {"ruta": str(p)}})
    monkeypatch.setattr(m.loops_estado, "RUTA", str(tmp_path / "loops.json"))
    assert json.loads(m.cambios("p1"))["cambios"][0]["id"] == "login-google"
    assert json.loads(m.cambios("p1", "validar", "login-google"))["valido"] is True
    assert json.loads(m.cambios("p1", "aplicar", "login-google"))["tareas"] == 1
    creado = json.loads(m.cambios("p1", "nuevo", "otro", ""))
    assert creado["creado"].endswith("cambio.md")
    assert "error" in json.loads(m.cambios("p1", "archivar", "login-google"))


@pytest.mark.skipif(os.name == "nt", reason="bash fake agent")
def test_un_run_hace_el_cambio_y_lo_archiva(tmp_path, monkeypatch):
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
    _proyecto(p)
    cambios.aplicar(str(p), "login-google")
    checks = p / ".dedalo" / "scripts" / "gate_checks"
    checks.mkdir(parents=True)
    (checks / "01_x.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    (checks / "01_x.sh").chmod(0o755)
    (p / ".dedalo" / "estado").mkdir()
    _git("add", "-A", cwd=p)
    _git("commit", "-q", "-m", "base", cwd=p)
    bin_ = tmp_path / "bin" / "opencode"
    bin_.parent.mkdir()
    bin_.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = "debug" ]; then echo "{}"; exit 0; fi\n'
        'if [ "$1" = "session" ]; then echo "[]"; exit 0; fi\n'
        'echo "$*" >> "$PROMPTS"\n'
        'mkdir -p src\necho x > "src/g_$(date +%s%N).txt"\n'
        'echo \'{"usage":{"input_tokens":1,"output_tokens":1}}\'\n', encoding="utf-8")
    bin_.chmod(0o755)
    for k, v in {**_entorno(bin_), "MAX_ITER": "3", "PROMPTS": str(tmp_path / "prompts")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(p)
    with mock.patch.object(dedalo.net, "hay_internet", lambda: True):
        rc = _loop.main([str(p / "plan.md")])
    log = (p / ".dedalo" / "estado" / "progreso.log").read_text(encoding="utf-8")
    assert rc == 0, log[-2000:]
    assert "CAMBIO «login-google»" in (tmp_path / "prompts").read_text(encoding="utf-8")
    assert "CAMBIOS archivados en ESPEC.md: login-google" in log
    assert "### Requisito: Login con Google" in (p / "ESPEC.md").read_text(encoding="utf-8")
    assert not (p / "cambios" / "login-google").exists()


def test_dialogo_de_cambios(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from dedalo.dialogo_cambios import DialogoCambios
    p = _proyecto(tmp_path)
    avisos = []
    d = DialogoCambios(str(p), al_cambiar_plan=lambda: avisos.append(1))
    assert d.lista.count() == 1 and "login-google" in d.lista.item(0).text()
    d._validar()
    assert d.resultado.text().startswith("✓")
    d._aplicar()
    assert avisos == [1] and "en plan" in d.lista.item(0).text()
    d._archivar()
    assert d.resultado.text().startswith("✗")  # tasks not done yet
