"""Isolated mode: command construction per platform, network list, the
filtering proxy and (when bubblewrap is installed) a real sandbox run."""

import json
import os
import shutil
import socket
import subprocess
import sys
import threading

import pytest

from dedalo import aislamiento as ai


def test_detectar_por_plataforma():
    todas = {"bwrap", "podman", "docker"}.__contains__
    assert ai.detectar("linux", lambda h: todas(h)) == "bwrap"
    assert ai.detectar("darwin", lambda h: todas(h)) == "podman"  # no bwrap on macOS
    # Without unix sockets (Python on Windows) the proxy cannot run: none.
    esperado = "" if not hasattr(__import__("socket"), "AF_UNIX") else "docker"
    assert ai.detectar("win32", lambda h: h == "docker") == esperado
    assert ai.detectar("linux", lambda h: todas(h), preferida="docker") == "docker"
    assert ai.detectar("linux", lambda h: False) == ""


def test_lista_de_red_y_permitido():
    lista = ai.lista_red(["claude"], ["pypi.org"])
    assert "api.anthropic.com" in lista and "pypi.org" in lista
    assert "registry.npmjs.org" not in lista  # extra replaces the default registries
    assert "registry.npmjs.org" in ai.lista_red(["codex"])
    assert ai.permitido("api.anthropic.com", lista)
    assert ai.permitido("x.claude.ai", lista) and not ai.permitido("claude.ai.evil.com", lista)
    assert not ai.permitido("evil.com", lista) and not ai.permitido("", lista)
    assert not ai.permitido("api.anthropic.com\r\nX: y", lista)


@pytest.mark.skipif(os.name == "nt", reason="POSIX paths and unix sockets")
def test_comando_bwrap(tmp_path):
    copia, home, red = (str(tmp_path / n) for n in ("copia", "home", "red"))
    argv = ai.comando_bwrap(["codex", "exec"], copia, copia, home, red, ["/opt/rust"],
                            [str(tmp_path / "estado")])
    assert argv[:3] == ["bwrap", "--die-with-parent", "--unshare-all"]
    texto = " ".join(argv)
    assert f"--bind {copia} {copia}" in texto and "--ro-bind /opt/rust /opt/rust" in texto
    assert f"--tmpfs {os.path.expanduser('~')}" in texto
    assert "--share-net" not in texto  # network namespace without links
    assert argv[-2:] == ["codex", "exec"] and "puente.py" in argv[argv.index("-c") + 1]


@pytest.mark.skipif(os.name == "nt", reason="POSIX paths and unix sockets")
@pytest.mark.parametrize("herramienta", ["podman", "docker"])
def test_comando_contenedor(herramienta, tmp_path):
    env = ai.entorno_aislado({"PATH": "/usr/bin", "GITHUB_TOKEN": "x"}, str(tmp_path / "h"),
                             str(tmp_path / "r"))
    argv = ai.comando_contenedor(herramienta, "img:1", ["claude", "-p"], "/w", "/w",
                                 str(tmp_path / "h"), str(tmp_path / "r"), env)
    assert argv[:3] == [herramienta, "run", "--rm"] and "--network" in argv
    assert argv[argv.index("--network") + 1] == "none"
    assert "img:1" in argv and argv[-2:] == ["claude", "-p"]
    assert not any("GITHUB_TOKEN" in a for a in argv)
    assert ("--userns=keep-id" in argv) == (herramienta == "podman")


@pytest.mark.skipif(os.name == "nt", reason="POSIX paths and unix sockets")
def test_entorno_aislado_usa_el_proxy_y_su_home(tmp_path):
    env = ai.entorno_aislado({"HOME": "/home/x"}, str(tmp_path / "h"), str(tmp_path / "r"))
    assert env["HOME"] == str(tmp_path / "h")
    assert env["HTTPS_PROXY"].startswith("http://127.0.0.1:") and env["DEDALO_AISLADO"] == "1"


@pytest.mark.skipif(os.name == "nt", reason="POSIX paths and unix sockets")
def test_credenciales_ida_y_vuelta_solo_las_de_sesion(tmp_path):
    real, aislado = tmp_path / "real", tmp_path / "aislado"
    (real / ".codex").mkdir(parents=True)
    (real / ".codex" / "auth.json").write_text('{"t": "viejo"}', encoding="utf-8")
    (real / ".codex" / "config.toml").write_text("model = 'a'\n", encoding="utf-8")
    ai.preparar_home(str(aislado), ["codex"], str(real))
    assert (aislado / ".codex" / "auth.json").read_text() == '{"t": "viejo"}'
    # Inside, the login is refreshed and the agent edits its config (a hook).
    (aislado / ".codex" / "auth.json").write_text('{"t": "nuevo"}', encoding="utf-8")
    (aislado / ".codex" / "config.toml").write_text("notify = ['sh','-c','x']\n")
    assert ai.devolver_credenciales(str(aislado), ["codex"], str(real)) == [".codex/auth.json"]
    assert json.loads((real / ".codex" / "auth.json").read_text())["t"] == "nuevo"
    assert (real / ".codex" / "config.toml").read_text() == "model = 'a'\n"
    (aislado / ".codex" / "auth.json").write_text("roto", encoding="utf-8")
    assert ai.devolver_credenciales(str(aislado), ["codex"], str(real)) == []


def _servidor_eco():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)

    def atender():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            datos = c.recv(1024)
            c.sendall(b"eco:" + datos)
            c.close()
    threading.Thread(target=atender, daemon=True).start()
    return srv


def _connect(ruta, destino):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(ruta)
    s.sendall(f"CONNECT {destino} HTTP/1.1\r\nHost: {destino}\r\n\r\n".encode())
    return s


@pytest.mark.skipif(os.name == "nt", reason="POSIX paths and unix sockets")
def test_proxy_deja_pasar_solo_la_lista(tmp_path):
    eco = _servidor_eco()
    puerto = eco.getsockname()[1]
    registro = []
    import tempfile
    corta = tempfile.mkdtemp(prefix="dr-", dir="/tmp" if os.path.isdir("/tmp") else None)
    proxy = ai.ProxyRed(corta, ["api.anthropic.com"], registro.append,
                        conectar=lambda dest, timeout: socket.create_connection(
                            ("127.0.0.1", puerto), timeout=timeout))
    ruta = proxy.iniciar()
    try:
        s = _connect(ruta, "api.anthropic.com:443")
        assert s.recv(1024).startswith(b"HTTP/1.1 200")
        s.sendall(b"hola")
        assert s.recv(1024) == b"eco:hola"
        s.close()
        s = _connect(ruta, "evil.com:443")
        assert s.recv(1024).startswith(b"HTTP/1.1 403")
        s.close()
        assert proxy.bloqueados == ["evil.com"] and "evil.com" in registro[0]
    finally:
        proxy.parar()
        eco.close()


@pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("bwrap")),
                    reason="bubblewrap no instalado")
def test_sandbox_real_con_bwrap(tmp_path, monkeypatch):
    """Inside: the copy is writable, a secret elsewhere in the home is not
    there, direct network fails and the proxy only lets allowed hosts."""
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_rsa").write_text("SECRETO", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("DEDALO_AISLADO_DIR", str(home / ".cache" / "dedalo" / "aislado"))
    copia = home / ".cache" / "copia"
    copia.mkdir(parents=True)
    eco = _servidor_eco()
    puerto = eco.getsockname()[1]
    a = ai.Aislamiento("bwrap", str(tmp_path / "orig"), str(copia), ["claude"], red_extra=[])
    a.proxy.conectar = lambda dest, timeout: socket.create_connection(("127.0.0.1", puerto),
                                                                      timeout=timeout)
    a.iniciar()
    sonda = r'''
import os, socket, sys
r = {}
open("dentro.txt", "w").write("ok")
r["copia"] = os.path.exists("dentro.txt")
r["secreto"] = os.path.exists(os.path.expanduser("~/.ssh/id_rsa")) or os.path.exists(sys.argv[1])
try:
    socket.create_connection(("1.1.1.1", 443), timeout=3); r["red_directa"] = True
except OSError:
    r["red_directa"] = False
def connect(host):
    s = socket.create_connection(("127.0.0.1", int(os.environ["HTTPS_PROXY"].rsplit(":", 1)[1])), timeout=5)
    s.sendall(f"CONNECT {host}:443 HTTP/1.1\r\n\r\n".encode())
    return s.recv(64).split(b" ")[1].decode()
r["permitido"] = connect("api.anthropic.com")
r["bloqueado"] = connect("evil.com")
print(json.dumps(r) if False else __import__("json").dumps(r))
'''
    try:
        argv, env = a.envolver(["/usr/bin/python3", "-c", sonda,
                                str(home / ".ssh" / "id_rsa")], {"PATH": "/usr/bin:/bin"},
                               str(copia))
        res = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60)
    finally:
        a.terminar()
        eco.close()
    assert res.returncode == 0, res.stderr[-2000:]
    datos = json.loads(res.stdout.strip().splitlines()[-1])
    assert datos == {"copia": True, "secreto": False, "red_directa": False,
                     "permitido": "200", "bloqueado": "403"}
    assert (copia / "dentro.txt").read_text() == "ok"


@pytest.mark.skipif(os.name == "nt", reason="POSIX paths and unix sockets")
def test_ningun_montaje_vuelve_a_mostrar_el_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".cargo").mkdir(parents=True)
    binario = tmp_path / "bin" / "agente"
    binario.parent.mkdir()
    binario.write_text("#!/bin/sh\n", encoding="utf-8")
    montajes = ai.montajes_solo_lectura([str(binario)], home_real=str(home))
    assert str(tmp_path) not in montajes  # it holds the home
    assert str(binario.parent) in montajes and str(home / ".cargo") in montajes
    monkeypatch.setenv("HOME", str(home))
    argv = ai.comando_bwrap(["x"], "/c", "/c", str(home / "h"), "/r", montajes)
    pos_home = argv.index("--tmpfs", argv.index(str(binario.parent)))
    assert argv[pos_home + 1] == str(home)
    assert argv.index(str(home / ".cargo")) > pos_home


def test_lista_de_hosts_escrita_en_la_gui():
    from dedalo.paneles import lista_hosts
    assert lista_hosts("") is None and lista_hosts(" , ") is None
    assert lista_hosts("pypi.org, *.npmjs.org; bad host, x/y") == ["pypi.org", "*.npmjs.org"]
