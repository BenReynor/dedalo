"""Leftover processes are cleaned between iterations (scope or descendants)."""

import os
import signal
import subprocess
import sys
import time

import pytest

from dedalo import loop_proceso as lp


def test_en_el_scope_del_motor_son_todos_menos_el_motor():
    ficheros = {
        "/proc/self/cgroup": "0::/user.slice/app.slice/dedalo-p-1-2.scope\n",
        "/sys/fs/cgroup/user.slice/app.slice/dedalo-p-1-2.scope/cgroup.procs": "10\n11\n12\n",
    }
    assert lp.procesos_sobrantes(propio=10, leer=ficheros.__getitem__) == [11, 12]


def test_fuera_de_un_scope_propio_solo_cuentan_los_descendientes():
    leer = {"/proc/self/cgroup": "0::/user.slice/vte-spawn-x.scope\n"}.__getitem__
    arbol = {10: [11], 11: [13], 5: [6]}  # 5/6 are the user's terminal, untouched
    if not sys.platform.startswith("linux"):
        pytest.skip("solo Linux")
    assert sorted(lp.procesos_sobrantes(propio=10, leer=leer, listar=lambda: arbol)) == [11, 13]


@pytest.mark.skipif(os.name == "nt", reason="the fake agent is a POSIX script")
def test_limpiar_termina_y_mata_los_que_no_salen():
    enviados = []
    lp.limpiar_procesos_sobrantes(espera=0, matar=lambda p, s: enviados.append((p, s)),
                                  sobrantes=[99999999])
    assert enviados[0] == (99999999, signal.SIGTERM)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="solo Linux")
def test_un_proceso_que_se_desliga_tambien_se_termina():
    # A child that opened its own session is still a descendant until it exits.
    p = subprocess.Popen([sys.executable, "-c", "import os,time; os.setsid(); time.sleep(60)"])
    try:
        time.sleep(0.3)
        assert p.pid in lp._descendientes(__import__("os").getpid())
        lp.limpiar_procesos_sobrantes(espera=2, sobrantes=[p.pid])
        assert p.wait(timeout=5) is not None
    finally:
        if p.poll() is None:
            p.kill()
