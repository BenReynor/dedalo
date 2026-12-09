"""Sleep inhibitor and disk-space checks (despierto.py)."""
import os
import subprocess

from dedalo import despierto, loop_git


class _Proc:
    def __init__(self, argv, **_kw):
        self.argv = argv
        self.terminado = False

    def terminate(self):
        self.terminado = True

    def wait(self, timeout=None):
        return 0


def test_inhibidor_linux_bloquea_la_suspension_y_lo_suelta_al_salir():
    lanzados = []

    def popen(argv, **kw):
        lanzados.append(_Proc(argv, **kw))
        return lanzados[-1]

    with despierto.Inhibidor("loop de X", environ={}, plataforma="linux", popen=popen,
                             which=lambda n: "/usr/bin/" + n) as inh:
        assert inh.metodo == "systemd-inhibit"
        argv = lanzados[0].argv
        assert argv[0] == "systemd-inhibit" and "--what=sleep:idle" in argv
        assert "--mode=block" in argv and "--why=loop de X" in argv
    assert lanzados[0].terminado


def test_inhibidor_se_desactiva_y_no_falla_sin_herramienta():
    def nunca(*_a, **_k):
        raise AssertionError("no debía lanzar nada")

    with despierto.Inhibidor("x", environ={"DEDALO_DESPIERTO": "0"}, plataforma="linux",
                             popen=nunca, which=lambda n: "/usr/bin/" + n) as inh:
        assert inh.metodo == ""
    with despierto.Inhibidor("x", environ={}, plataforma="linux", popen=nunca,
                             which=lambda n: None) as inh:
        assert inh.metodo == ""

    def roto(*_a, **_k):
        raise OSError("sin systemd")

    with despierto.Inhibidor("x", environ={}, plataforma="linux", popen=roto,
                             which=lambda n: "/usr/bin/" + n) as inh:
        assert inh.metodo == ""


def test_inhibidor_macos_espera_al_proceso_del_loop():
    lanzados = []
    with despierto.Inhibidor("x", environ={}, plataforma="darwin",
                             popen=lambda argv, **kw: lanzados.append(_Proc(argv)) or lanzados[-1],
                             which=lambda n: "/usr/bin/" + n):
        pass
    assert lanzados[0].argv[:3] == ["caffeinate", "-i", "-w"] and lanzados[0].terminado


def test_espacio_insuficiente_usa_el_minimo_configurable():
    gb = 1024 ** 3
    assert despierto.espacio_insuficiente("/p", {}, libre=lambda r: 5 * gb) == ""
    motivo = despierto.espacio_insuficiente("/p", {}, libre=lambda r: gb // 2)
    assert "0.5 GB" in motivo and "mínimo 2 GB" in motivo
    assert despierto.espacio_insuficiente("/p", {"DEDALO_MIN_DISCO_GB": "10"},
                                          libre=lambda r: 5 * gb)
    assert despierto.espacio_insuficiente("/p", {"DEDALO_MIN_DISCO_GB": "0"},
                                          libre=lambda r: 0) == ""
    assert despierto.minimo_gb({"DEDALO_MIN_DISCO_GB": "abc"}) == 2.0


def test_consejo_nombra_las_caches_grandes(tmp_path):
    (tmp_path / "src-tauri/target/debug/incremental").mkdir(parents=True)
    (tmp_path / "node_modules/.cache").mkdir(parents=True)
    tamanos = {os.path.normpath(tmp_path / "src-tauri/target/debug/incremental"): 49 * 1024 ** 3,
               os.path.normpath(tmp_path / "node_modules/.cache"): 100}
    consejo = despierto.consejo_espacio(
        str(tmp_path), tamano=lambda r: tamanos.get(os.path.normpath(r), 0))
    assert "src-tauri/target/debug/incremental (49 GB)" in consejo
    assert "node_modules" not in consejo
    assert despierto.consejo_espacio(str(tmp_path), tamano=lambda r: 0).startswith("Libera")


def test_ficheros_temporales_de_vite_no_ensucian_el_arbol(tmp_path):
    tmp_path = tmp_path / "repo"
    tmp_path.mkdir()
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "vite.config.ts.timestamp-1796519423697-5df13928a04db.mjs").write_text("x")
    (tmp_path / "vitest.config.mjs.timestamp-1-a.mjs").write_text("x")
    assert loop_git.cambios_pendientes(str(tmp_path)) == []
    (tmp_path / "vite.config.ts").write_text("x")
    assert loop_git.cambios_pendientes(str(tmp_path)) == ["vite.config.ts"]
