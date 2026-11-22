"""Quota messages must not be mistaken for a missing login (ARGUS 2026-11-22)."""
import datetime

from dedalo import loop_agentes
from dedalo.loop import segundos_hasta_reseteo


def _escribir(tmp_path, nombre, texto):
    ruta = tmp_path / nombre
    ruta.write_text(texto, encoding="utf-8")
    return str(ruta)


def test_limite_de_5_horas_de_claude_no_es_falta_de_login(tmp_path):
    err = _escribir(tmp_path, "out.err",
                    "You've hit your 5-hour limit · resets 6:20am (America/Lima)\n"
                    "Please run /login\n")
    out = _escribir(tmp_path, "out", "")
    assert not loop_agentes.sin_autenticacion(err, out, True)
    assert loop_agentes.tokens_agotados(err)


def test_login_real_sigue_detectandose(tmp_path):
    err = _escribir(tmp_path, "out.err", "Invalid API key · Please run /login\n")
    out = _escribir(tmp_path, "out", "")
    assert loop_agentes.sin_autenticacion(err, out, True)


def test_hora_de_reintento_de_codex():
    # Codex gives a local time without a zone.
    ahora = datetime.datetime(2026, 11, 22, 13, 0).astimezone()
    texto = "You've hit your usage limit. Upgrade to Pro or try again at 2:02 PM."
    segundos = segundos_hasta_reseteo(texto, ahora)
    assert segundos is not None
    assert abs(segundos - 62 * 60) < 1


def test_formato_de_claude_sigue_funcionando():
    ahora = datetime.datetime(2026, 11, 22, 5, 0, tzinfo=datetime.timezone.utc)
    assert segundos_hasta_reseteo("resets 6:20am (UTC)", ahora) == 80 * 60


def test_security_md_se_permite_si_la_tarea_lo_pide():
    from dedalo.loop import archivos_protegidos
    assert "SECURITY.md" in archivos_protegidos("Mejorar la UI", "tests de la vista")
    libre = archivos_protegidos("Documentación de seguridad", "SECURITY.md en la raíz")
    assert "SECURITY.md" not in libre and ".env" in libre
