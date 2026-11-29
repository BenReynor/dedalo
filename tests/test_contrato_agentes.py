"""Contract tests: real outputs recorded from each CLI (tests/fixtures/agentes).

If a CLI changes the wording of its quota, session or result messages, these
fail first, instead of the loop silently misreading a run.
"""

import datetime
import os
from types import SimpleNamespace

import pytest

from dedalo import loop, loop_agentes, modelos
from dedalo.codex_cli import resultado_codex

F = os.path.join(os.path.dirname(__file__), "fixtures", "agentes")


def _ruta(nombre):
    return os.path.join(F, nombre)


def _texto(nombre):
    with open(_ruta(nombre), encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("fixture", ["codex_cuota.txt", "claude_cuota.txt"])
def test_cuota_agotada_se_reconoce(fixture):
    assert loop_agentes.tokens_agotados(_ruta(fixture))


def test_hora_de_reseteo_de_cada_cli():
    ahora = datetime.datetime(2026, 11, 29, 19, 0, tzinfo=datetime.timezone.utc)
    codex = loop.segundos_hasta_reseteo(_texto("codex_cuota.txt"), ahora)
    assert codex is not None and 0 < codex <= 24 * 3600
    claude = loop.segundos_hasta_reseteo(_texto("claude_cuota.txt"), ahora)
    assert claude is not None and 0 < claude <= 24 * 3600


@pytest.mark.parametrize("fixture", ["claude_sin_sesion.txt", "opencode_sin_sesion.txt"])
def test_sesion_caducada_se_reconoce(fixture):
    assert loop_agentes._PATRON_AUTH.search(_texto(fixture))


def test_resultado_de_codex_toma_el_mensaje_final_y_los_tokens():
    texto, usage = resultado_codex(_texto("codex_eventos.jsonl"))
    assert texto.strip().endswith("VERDICT: PASS") and "FAIL" not in texto
    assert usage and usage["input_tokens"] == 1200 and usage["output_tokens"] == 80


def test_version_del_cli(monkeypatch):
    modelos._versiones.clear()
    monkeypatch.setattr(modelos, "ruta_binario", lambda a: "/bin/" + a)
    falso = lambda *a, **k: SimpleNamespace(returncode=0, stdout="codex-cli 0.172.0\n", stderr="")  # noqa: E731
    assert modelos.version_agente("codex", correr=falso) == "codex-cli 0.172.0"
    modelos._versiones.clear()
    monkeypatch.setattr(modelos, "ruta_binario", lambda a: "")
    assert modelos.version_agente("codex") == ""
