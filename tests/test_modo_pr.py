"""PR mode with a fake gh: green CI, red CI, timeout and no CI."""

import json

from dedalo import modo_pr


def _gh(respuestas, llamadas):
    def ejecutar(cmd, cwd, timeout=120):
        llamadas.append(cmd)
        if cmd[0] == "git":
            return 0, "", ""
        if cmd[:3] == ["gh", "pr", "view"]:
            return 1, "", "no pull requests found"
        if cmd[:3] == ["gh", "pr", "create"]:
            return 0, "https://github.com/u/r/pull/7\n", ""
        if cmd[:3] == ["gh", "pr", "checks"]:
            return 0, json.dumps(respuestas.pop(0) if len(respuestas) > 1 else respuestas[0]), ""
        return 1, "", "?"
    return ejecutar


class Reloj:
    def __init__(self):
        self.t = 0

    def ahora(self):
        return self.t

    def dormir(self, s):
        self.t += s


def test_abre_el_pr_y_espera_ci_verde():
    llamadas = []
    gh = _gh([[{"name": "ci", "bucket": "pending"}], [{"name": "ci", "bucket": "pass"}]], llamadas)
    numero, url = modo_pr.abrir("/r", "dedalo/tareas/x/t1", "main", "Login", "cuerpo", gh)
    assert (numero, url) == (7, "https://github.com/u/r/pull/7")
    assert llamadas[0][:3] == ["git", "push", "-q"]
    reloj = Reloj()
    assert modo_pr.esperar_ci("/r", 7, ejecutar=gh, dormir=reloj.dormir,
                              ahora=reloj.ahora)[0] == "verde"


def test_ci_rojo_devuelve_el_motivo():
    gh = _gh([[{"name": "tests", "bucket": "fail", "state": "FAILURE", "link": "http://ci/1"}]], [])
    estado, detalle = modo_pr.esperar_ci("/r", 7, ejecutar=gh, dormir=lambda s: None,
                                         ahora=lambda: 0)
    assert estado == "rojo" and "tests: FAILURE http://ci/1" in detalle


def test_ci_que_no_termina_agota_el_tiempo():
    reloj = Reloj()
    gh = _gh([[{"name": "ci", "bucket": "pending"}]], [])
    estado, detalle = modo_pr.esperar_ci("/r", 7, limite_s=120, ejecutar=gh,
                                         dormir=reloj.dormir, ahora=reloj.ahora)
    assert estado == "agotado" and "2 min" in detalle


def test_repo_sin_ci():
    reloj = Reloj()
    gh = _gh([[]], [])
    assert modo_pr.esperar_ci("/r", 7, ejecutar=gh, dormir=reloj.dormir,
                              ahora=reloj.ahora)[0] == "sin_ci"
