"""Quota messages must not be mistaken for a missing login (ARGUS 2026-11-22)."""
import datetime
import os

import pytest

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


def test_commit_con_rutas_versionadas_que_ahora_estan_ignoradas(tmp_path):
    """POS #160: captures were tracked, then added to .gitignore and regenerated."""
    import subprocess

    from dedalo import loop_git

    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (tmp_path / "caps").mkdir()
    (tmp_path / "caps" / "a.png").write_text("1")
    (tmp_path / "caps" / "b.png").write_text("1")
    (tmp_path / "app.txt").write_text("1")
    git("add", ".")
    git("commit", "-qm", "init")
    (tmp_path / ".gitignore").write_text("caps/\n")
    git("add", ".gitignore")
    git("commit", "-qm", "ignore")
    (tmp_path / "caps" / "a.png").write_text("2")
    (tmp_path / "caps" / "b.png").unlink()
    (tmp_path / "caps" / "nueva.png").write_text("3")
    (tmp_path / "app.txt").write_text("2")
    (tmp_path / "nuevo.txt").write_text("n")
    rc = loop_git.commit_tarea(str(tmp_path), [
        "caps/a.png", "caps/b.png", "caps/nueva.png", "app.txt", "nuevo.txt"],
        "dedalo: tarea", "cuerpo")
    assert rc == 0, loop_git.ULTIMO_ERROR
    assert loop_git.OMITIDAS_IGNORADAS == ["caps/nueva.png"]
    hecho = subprocess.run(["git", "show", "--name-status", "--format=", "HEAD"],
                           cwd=tmp_path, capture_output=True, text=True).stdout
    assert "M\tcaps/a.png" in hecho and "D\tcaps/b.png" in hecho
    assert "M\tapp.txt" in hecho and "A\tnuevo.txt" in hecho
    assert "nueva.png" not in hecho


def test_detecta_muerte_por_memoria_del_proyecto():
    from dedalo.loop import murio_por_memoria
    journal = ("dedalo-ARGUS-386179-1795299920.scope: systemd-oomd killed 27 "
               "process(es) in this unit.\n"
               "dedalo-ARGUS-386179-1795299920.scope: Failed with result 'oom-kill'.\n")
    assert murio_por_memoria("ARGUS", lambda: journal)
    assert not murio_por_memoria("POS-Minimarket", lambda: journal)
    assert not murio_por_memoria("ARGUS", lambda: "")


def test_sin_espacio_no_se_culpa_a_la_tarea():
    from dedalo.loop import sin_espacio
    assert sin_espacio("cp: error: No space left on device", ["/tmp"])
    assert sin_espacio("", ["/tmp"], libre=lambda r: 10)
    assert not sin_espacio("", ["/tmp"], libre=lambda r: 10**12)
    assert not sin_espacio("[GATE] ✗ [rust] cargo test falló", ["/tmp"], libre=lambda r: 10)


# --- opencode deja `opencode serve --service` encendido sin --standalone ---

@pytest.mark.skipif(os.name == "nt", reason="the fake agent is a POSIX script")
def test_standalone_se_añade_solo_si_opencode_lo_admite(tmp_path):
    from dedalo import loop_agentes as la
    from tests.test_loop_agentes import _opencode_falso
    nuevo = str(_opencode_falso(tmp_path / "nuevo", standalone=True))
    viejo = str(_opencode_falso(tmp_path / "viejo", standalone=False))
    assert la.flags_standalone(nuevo) == ["--standalone"]
    assert la.flags_standalone(viejo) == []


@pytest.mark.skipif(os.name == "nt", reason="the fake agent is a POSIX script")
def test_run_y_debug_config_usan_standalone(tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace

    from dedalo import loop_agentes as la
    from tests.test_loop_agentes import _opencode_falso
    binario = str(_opencode_falso(tmp_path, standalone=True))
    cfg = SimpleNamespace(proyecto=str(tmp_path), environ={})
    argv = la._argv_opencode(binario, cfg, "build", "", "hola")
    assert argv[:3] == [binario, "run", "--standalone"]
    llamadas = []
    real = subprocess.run

    def espia(cmd, *a, **k):
        llamadas.append(cmd)
        return real(cmd, *a, **k)

    monkeypatch.setattr(la.subprocess, "run", espia)
    la._MCP_OPENCODE.clear()
    la.mcp_de_opencode(binario, str(tmp_path))
    assert [binario, "debug", "config", "--standalone"] in llamadas


def test_el_path_del_baseline_verde_va_primero(tmp_path):
    """ARGUS 2026-11-28: a launch from another session found another node."""
    import os
    from types import SimpleNamespace

    from dedalo import loop, rutas
    bueno, malo = tmp_path / "nvm" / "bin", tmp_path / "usr" / "bin"
    bueno.mkdir(parents=True)
    malo.mkdir(parents=True)
    proyecto = tmp_path / "p"
    os.makedirs(rutas.dir_estado(str(proyecto)), exist_ok=True)
    assert loop.path_del_baseline({"PATH": str(malo)}, str(proyecto)) == {"PATH": str(malo)}
    cfg = SimpleNamespace(proyecto=str(proyecto),
                          environ={"PATH": os.pathsep.join([str(bueno), str(malo)])})
    loop.guardar_path_del_baseline(cfg)
    env = loop.path_del_baseline({"PATH": os.pathsep.join([str(malo), "/extra"])}, str(proyecto))
    assert env["PATH"].split(os.pathsep) == [str(bueno), str(malo), "/extra"]


def test_tras_muerte_por_memoria_relanza_una_sola_vez():
    """ARGUS 2026-11-28: three OOM kills left the loop stopped until noticed."""
    from types import SimpleNamespace

    from dedalo import mcp_server
    mcp_server._REINTENTOS_MEMORIA.clear()
    relanzados = []
    oom = lambda nombre, unidad="": unidad == "dedalo-p-1-2"  # noqa: E731
    muerto = SimpleNamespace(returncode=-9)
    assert mcp_server._unidad_de(["--user", "--unit=dedalo-p-1-2", "x"]) == "dedalo-p-1-2"
    assert mcp_server._tras_muerte("p", muerto, "dedalo-p-1-2", relanzados.append,
                                   murio=oom, ahora=10_000)
    # a second kill within two hours does not relaunch again
    assert not mcp_server._tras_muerte("p", muerto, "dedalo-p-1-2", relanzados.append,
                                       murio=oom, ahora=10_100)
    # a normal exit or another unit never relaunches
    assert not mcp_server._tras_muerte("p", SimpleNamespace(returncode=0), "dedalo-p-1-2",
                                       relanzados.append, murio=oom, ahora=99_999)
    assert not mcp_server._tras_muerte("q", muerto, "dedalo-q-3-4", relanzados.append,
                                       murio=oom, ahora=99_999)
    assert relanzados == ["p"]


def test_murio_por_memoria_con_unidad_exacta():
    from dedalo import loop
    journal = "dedalo-p-1-2.scope: Failed with result 'oom-kill'.\n"
    assert loop.murio_por_memoria("p", leer_journal=lambda: journal, unidad="dedalo-p-1-2")
    assert not loop.murio_por_memoria("p", leer_journal=lambda: journal, unidad="dedalo-p-9-9")


def test_el_prompt_permite_contexto_solo_si_la_tarea_lo_pide():
    import inspect

    from dedalo import loop_ejecutor
    fuente = inspect.getsource(loop_ejecutor)
    assert '_m.pide_contexto(st.tarea, st.criterio) else "CONTEXTO.md, "' in fuente
