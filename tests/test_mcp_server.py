"""Tests for the MCP server (headless tools and resources).

They call the functions directly (MCPServer decorators return the
unwrapped function) with the project registry and the pidfile isolated in
a tmp_path, without starting the stdio transport.
"""

import asyncio
import json
import os
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from dedalo import mcp_server as m
from dedalo import rutas  # noqa: E402


@pytest.fixture
def proyecto(tmp_path, monkeypatch):
    """Test project with plan/lessons/context and an isolated registry."""
    (tmp_path / "plan.md").write_text(
        "# Plan\n\n- [x] hecha\n- [ ] pendiente\n- [B] bloqueada\n",
        encoding="utf-8")
    (tmp_path / "lecciones.md").write_text("# Lecciones\n\n- ojo\n", encoding="utf-8")
    (tmp_path / "CONTEXTO.md").write_text("# CONTEXTO\n\nun juego\n", encoding="utf-8")
    (tmp_path / "incidencias.jsonl").write_text(
        '{"tipo": "gate", "motivo": "falla", "tarea": "t1"}\n'
        'no-es-json\n'
        '{"tipo": "revisor", "motivo": "no", "tarea": "t2"}\n',
        encoding="utf-8")
    (tmp_path / "progreso.log").write_text(
        "\n".join(f"linea {i}" for i in range(100)), encoding="utf-8")
    monkeypatch.setattr(m.proyectos, "cargar",
                        lambda: {"p1": {"ruta": str(tmp_path)}})
    # Isolate the shared loop registry (read by the MCP and the GUI).
    monkeypatch.setattr(m.loops_estado, "RUTA", str(tmp_path / "loops.json"))
    monkeypatch.setattr(m.loops_estado, "_RUTA_LEGACY",
                        str(tmp_path / "loops_legacy.json"))
    return tmp_path


def test_listar_proyectos(proyecto):
    datos = json.loads(m.listar_proyectos())
    assert datos == [{"nombre": "p1", "ruta": str(proyecto), "existe": True}]


def test_estado_proyecto_cuenta_plan(proyecto):
    datos = json.loads(m.estado_proyecto("p1"))
    assert datos["plan"] == {"pendientes": 1, "hechas": 1, "bloqueadas": 1, "para_persona": 0}
    assert datos["lecciones"]["existe"] is True
    assert datos["contexto"]["existe"] is True
    assert datos["loop"]["corriendo"] is False


def test_leer_fichero_permitido_y_bloqueado(proyecto):
    assert "un juego" in m.leer_fichero("p1", "CONTEXTO.md")
    assert m.leer_fichero("p1", "plan.md").startswith("# Plan")
    with pytest.raises(ValueError):
        m.leer_fichero("p1", "../../etc/passwd")


def test_leer_incidencias_salta_lineas_rotas(proyecto):
    datos = json.loads(m.leer_incidencias("p1"))
    assert [d["tipo"] for d in datos] == ["gate", "revisor"]
    assert all("_crudo" not in d for d in datos)


def test_cola_log_devuelve_ultimas(proyecto):
    assert m.cola_log("p1", 3) == "linea 97\nlinea 98\nlinea 99"


def test_cola_log_cero_no_vuelca_todo(proyecto):
    """`0` used to mean `[-0:]`, i.e. the whole log."""
    assert m.cola_log("p1", 0) == "linea 99"
    assert m.cola_log("p1", -5) == "linea 99"


def test_resolver_revision_escribe_decision(proyecto):
    m.resolver_revision("p1", "approve")
    decision = (Path(rutas.dir_review(str(proyecto))) / "decision").read_text(encoding="utf-8")
    assert decision == "APPROVE\n# origen=mcp\n"
    m.resolver_revision("p1", "REJECT", "no me convence")
    decision = (Path(rutas.dir_review(str(proyecto))) / "decision").read_text(encoding="utf-8")
    assert decision == "REJECT no me convence\n# origen=mcp\n"
    with pytest.raises(ValueError):
        m.resolver_revision("p1", "quizas")


def test_estado_loop_detecta_revision_pendiente(proyecto):
    fondo = Path(rutas.dir_review(str(proyecto)))
    fondo.mkdir(parents=True)
    (fondo / "waiting").write_text("", encoding="utf-8")
    (fondo / "tarea.txt").write_text("Tarea 3\n", encoding="utf-8")
    datos = json.loads(m.estado_loop("p1"))
    assert datos["revision_pendiente"] is True
    assert datos["tarea_en_revision"] == "Tarea 3"
    assert datos["corriendo"] is False


def test_proyecto_desconocido_falla(proyecto):
    with pytest.raises(ValueError):
        m.estado_proyecto("no-existe")


def test_detener_loop_si_no_corre(proyecto):
    datos = json.loads(m.detener_loop("p1"))
    assert datos["detenido"] is False
    assert "motivo" in datos


def test_detener_loop_no_reporta_exito_si_sigue_vivo(proyecto, monkeypatch):
    m.loops_estado.registrar("p1", os.getpid(), origen="gui")
    monkeypatch.setattr(m.loops_estado, "matar", lambda *a, **k: False)
    datos = json.loads(m.detener_loop("p1"))
    assert datos["detenido"] is False
    assert "sigue vivo" in datos["motivo"]
    assert m.loops_estado.estado("p1")["corriendo"] is True


def test_registro_tools_y_recurso():
    async def _listar(server):
        tools = [t.name for t in await server.list_tools()]
        plantillas = [x.uri_template for x in await server.list_resource_templates()]
        return tools, plantillas

    tools, plantillas = asyncio.run(_listar(m.servidor()))
    for esperada in ("listar_proyectos", "iniciar_loop", "detener_loop",
                     "resolver_revision", "estado_loop", "correr_gate",
                     "instalar_proyecto", "leer_fichero", "leer_contexto",
                     "leer_plan", "leer_lecciones"):
        assert esperada in tools
    assert "dedalo://{nombre}/{fichero}" in plantillas


def test_recurso_manual_y_instructions():
    async def _leer(server):
        recursos = [str(r.uri) for r in await server.list_resources()]
        contenido = await server.read_resource("dedalo://manual")
        return recursos, contenido

    recursos, contenido = asyncio.run(_leer(m.servidor()))
    assert "dedalo://manual" in recursos
    assert contenido[0].content == m.MANUAL
    assert m.servidor().instructions == m.MANUAL


def test_iniciar_loop_sin_agentes(proyecto, monkeypatch):
    monkeypatch.setattr(m.modelos, "agentes_operativos",
                        lambda preferidos=None: [])
    monkeypatch.setattr(m.net, "hay_internet", lambda: True)
    monkeypatch.setattr(m.proyectos, "leer_config_proyecto", lambda n: {})
    datos = json.loads(m.iniciar_loop("p1"))
    assert datos["iniciado"] is False
    assert "agente" in datos["motivo"]


def test_iniciar_loop_sin_internet(proyecto, monkeypatch):
    monkeypatch.setattr(m.net, "hay_internet", lambda: False)
    datos = json.loads(m.iniciar_loop("p1"))
    assert datos["iniciado"] is False
    assert "internet" in datos["motivo"]


def test_iniciar_loop_sin_consentimiento(proyecto, monkeypatch):
    monkeypatch.setattr(m.net, "hay_internet", lambda: True)
    monkeypatch.setattr(m.consentimiento, "concedido", lambda *a: False)
    datos = json.loads(m.iniciar_loop("p1"))
    assert datos["iniciado"] is False
    assert "consentimiento" in datos["motivo"]


def test_estado_loop_ve_bucle_externo(proyecto):
    """A loop started elsewhere (GUI/CLI) is visible via the shared registry."""
    m.loops_estado.registrar("p1", os.getpid(), origen="gui")
    datos = json.loads(m.estado_loop("p1"))
    assert datos["corriendo"] is True
    assert datos["pid"] == os.getpid()
    assert datos["origen"] == "gui"


def test_iniciar_loop_no_duplica_si_ya_corre(proyecto, monkeypatch):
    monkeypatch.setattr(m.net, "hay_internet", lambda: True)
    m.loops_estado.registrar("p1", os.getpid(), origen="mcp")
    datos = json.loads(m.iniciar_loop("p1"))
    assert datos["iniciado"] is False
    assert "corriendo" in datos["motivo"]


def test_loop_terminado_no_queda_zombi(proyecto, monkeypatch):
    """A finished loop is reaped without any later tool call (it stayed a
    zombie, and `kill -0` still answered for it)."""
    import sys
    import time

    monkeypatch.setattr(m.net, "hay_internet", lambda: True)
    monkeypatch.setattr(m.consentimiento, "concedido", lambda *a: True)
    monkeypatch.setattr(m.loop_launch, "config_de_proyecto",
                        lambda nombre: ({}, {}))
    monkeypatch.setattr(m.loop_launch, "preparar", lambda *a, **k: {
        "detectados": ["claude"], "programa": sys.executable,
        "argv": ["-c", "pass"], "env": dict(os.environ),
        "agente_tarea": "claude", "agente_revisor": "claude"})
    datos = json.loads(m.iniciar_loop("p1"))
    proc = m._LOOPS["p1"]
    assert datos["pid"] == proc.pid
    limite = time.monotonic() + 10
    while proc.returncode is None and time.monotonic() < limite:
        time.sleep(0.05)  # only observe: the reaper thread must do the wait
    assert proc.returncode == 0
    m._LOOPS.pop("p1", None)


def test_correr_gate_pasa_el_argv_completo(monkeypatch, tmp_path):
    """argv_gate returns a list; correr_gate must not try to unpack 2 values."""
    monkeypatch.setattr(m, "_ruta_de", lambda nombre: str(tmp_path))
    monkeypatch.setattr(m.consentimiento, "concedido", lambda *a: True)
    vistos = {}

    class Resultado:
        returncode = 0
        pid = 123

        def communicate(self, timeout=None):
            vistos["timeout"] = timeout
            return "TODO OK", ""

    def popen_falso(cmd, **kwargs):
        vistos["cmd"] = cmd
        vistos["kwargs"] = kwargs
        return Resultado()

    monkeypatch.setattr(m.subprocess, "Popen", popen_falso)
    datos = json.loads(m.correr_gate("p1", timeout_s=5))
    assert datos["rc"] == 0
    assert datos["stdout"] == "TODO OK"
    assert vistos["cmd"] == m.argv_gate(False)
    assert vistos["kwargs"]["cwd"] == str(tmp_path)
    assert vistos["kwargs"]["start_new_session"] is (os.name != "nt")


def test_correr_gate_exige_consentimiento(proyecto, monkeypatch):
    monkeypatch.setattr(m.consentimiento, "concedido", lambda *a: False)

    def no_popen(*a, **k):
        raise AssertionError("no debe ejecutar el gate sin consentimiento")

    monkeypatch.setattr(m.subprocess, "Popen", no_popen)
    datos = json.loads(m.correr_gate("p1", timeout_s=5))
    assert datos["rc"] == 3
    assert "consentimiento" in datos["stderr"]


def test_correr_gate_timeout_mata_el_grupo(proyecto, monkeypatch):
    monkeypatch.setattr(m.consentimiento, "concedido", lambda *a: True)
    muertos = []

    class Colgado:
        returncode = -9
        pid = 4321

        def __init__(self):
            self.llamadas = 0

        def communicate(self, timeout=None):
            self.llamadas += 1
            if self.llamadas == 1:
                raise subprocess.TimeoutExpired("gate", timeout or 5)
            return "parcial", ""

        def kill(self):
            pass

    monkeypatch.setattr(m.subprocess, "Popen", lambda *a, **k: Colgado())
    monkeypatch.setattr(
        m.loops_estado, "matar",
        lambda pid, espera=5: muertos.append((pid, espera)) or True)
    datos = json.loads(m.correr_gate("p1", timeout_s=1))
    assert datos["rc"] == -1
    assert datos["timeout"] is True
    assert muertos == [(4321, 5)]


def test_confiar_gate_habilita_el_gate(monkeypatch, tmp_path):
    from dedalo import consentimiento

    checks = tmp_path / ".dedalo" / "scripts" / "gate_checks"
    checks.mkdir(parents=True)
    (checks / "01_x.sh").write_text("exit 0\n", encoding="utf-8")
    monkeypatch.setattr(consentimiento, "CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(m, "_ruta_de", lambda nombre: str(tmp_path))
    assert consentimiento.concedido(str(tmp_path), {}) is False
    datos = json.loads(m.confiar_gate("p1"))
    assert datos["gate_confiado"] is True


def test_instalar_proyecto_no_secuestra_nombre_existente(proyecto, monkeypatch, tmp_path):
    """A registered name cannot be repointed to another path by an agent."""
    otro = tmp_path / "otro"
    llamadas = []
    monkeypatch.setattr(m.plantillas, "instalar",
                        lambda *a, **k: llamadas.append(a) or [])
    with pytest.raises(ValueError):
        m.instalar_proyecto(str(otro), nombre="p1")
    assert llamadas == [], "no debe escribir plantillas antes de validar"
    assert not otro.exists()


def test_instalar_proyecto_mismo_nombre_mismo_path(proyecto, monkeypatch):
    """Re-installing an existing project at its own path is allowed."""
    monkeypatch.setattr(m.plantillas, "instalar", lambda *a, **k: [])
    monkeypatch.setattr(m.plantillas, "inicializar_git", lambda *a, **k: {})
    monkeypatch.setattr(m.plantillas, "plantillas_de", lambda *a, **k: ["python"])
    monkeypatch.setattr(m.proyectos, "registrar", lambda *a, **k: {})
    datos = json.loads(m.instalar_proyecto(str(proyecto), nombre="p1"))
    assert datos["nombre"] == "p1"


@pytest.mark.skipif(os.name == "nt", reason="POSIX paths")
@pytest.mark.parametrize("destino", ["/etc/dedalo", "/var/lib/x", "~", "~/.ssh/x",
                                     "~/.config/dedalo"])
def test_instalar_proyecto_rechaza_rutas_sensibles(monkeypatch, destino):
    """An agent cannot turn system or dotfile directories into a project."""
    llamadas = []
    monkeypatch.setattr(m.plantillas, "instalar",
                        lambda *a, **k: llamadas.append(a) or [])
    with pytest.raises(ValueError):
        m.instalar_proyecto(destino, nombre="x-sensible")
    assert llamadas == []


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_instalar_proyecto_resuelve_enlaces(tmp_path, monkeypatch):
    """A symlink pointing into ~/.ssh is refused like the target itself."""
    monkeypatch.setattr(m.plantillas, "instalar", lambda *a, **k: [])
    enlace = tmp_path / "inocente"
    enlace.symlink_to(os.path.expanduser("~/.ssh"))
    with pytest.raises(ValueError):
        m.instalar_proyecto(str(enlace), nombre="x-enlace")


def test_instalar_proyecto_permite_var_www(monkeypatch):
    """Only system subtrees of /var are refused, not /var/www."""
    assert m._ruta_prohibida("/var/www/sitio") == ""


def test_añadir_tareas_con_el_loop_parado_va_al_plan(proyecto):
    datos = json.loads(m.añadir_tareas("p1", "- [ ] nueva\n  criterio: algo"))
    assert datos["añadidas"] == 1 and datos["en_cola"] is False
    assert (proyecto / "plan.md").read_text(encoding="utf-8").endswith(
        "- [ ] nueva\n  criterio: algo\n")
    assert json.loads(m.añadir_tareas("p1", "- [x] hecha"))["añadidas"] == 0


def test_añadir_tareas_con_el_loop_en_marcha_va_a_la_cola(proyecto, monkeypatch):
    from types import SimpleNamespace

    from dedalo import loop
    (proyecto / ".dedalo" / "estado").mkdir(parents=True)
    monkeypatch.setattr(m, "_estado_loop", lambda n: {"corriendo": True})
    plan_antes = (proyecto / "plan.md").read_text(encoding="utf-8")
    datos = json.loads(m.añadir_tareas("p1", "- [ ] t nueva\n  criterio: x"))
    assert datos["en_cola"] is True
    assert (proyecto / "plan.md").read_text(encoding="utf-8") == plan_antes
    plan = proyecto / "plan.md"
    cfg = SimpleNamespace(proyecto=str(proyecto), plan_md=str(plan),
                          log=str(proyecto / "progreso.log"))
    assert loop.incorporar_tareas_nuevas(cfg) == 1
    assert plan.read_text(encoding="utf-8").endswith("- [ ] t nueva\n  criterio: x\n")
    assert not os.path.exists(rutas.estado(str(proyecto), loop.TAREAS_NUEVAS))
    assert loop.incorporar_tareas_nuevas(cfg) == 0


def test_estado_del_baseline_se_lee_del_ultimo_run(proyecto):
    log = proyecto / "progreso.log"
    log.write_text("== DEDALO INICIADO (x) ==\nBaseline GATE OK\n", encoding="utf-8")
    assert m._baseline_del_ultimo_run(str(proyecto))["estado"] == "ok"
    desde = log.stat().st_size
    assert m._baseline_del_ultimo_run(str(proyecto), desde)["estado"] == "sin_run"
    (proyecto / "gate_ultimo.log").write_text("[GATE] ✗ 03_test falló\nlinea\n",
                                              encoding="utf-8")
    with open(log, "a", encoding="utf-8") as f:
        f.write("== DEDALO INICIADO (y) ==\nABORTADO: baseline falló: 03_test.py\n")
    estado = m._baseline_del_ultimo_run(str(proyecto), desde)
    assert estado["estado"] == "fallo" and estado["checks"] == "03_test.py"
    assert "03_test falló" in estado["salida"]
    assert json.loads(m.estado_loop("p1"))["baseline"]["estado"] == "fallo"


def test_esperar_baseline_vuelve_al_decidirse(proyecto):
    from types import SimpleNamespace
    log = proyecto / "progreso.log"
    desde = log.stat().st_size
    pasos = iter([None, "== DEDALO INICIADO (z) ==\nBaseline GATE OK\n"])

    def dormir(_s):
        texto = next(pasos)
        if texto:
            with open(log, "a", encoding="utf-8") as f:
                f.write(texto)
    proc = SimpleNamespace(poll=lambda: None)
    assert m._esperar_baseline(str(proyecto), proc, desde, espera=30, dormir=dormir) == {"estado": "ok"}


def test_configurar_lanzamiento_valida_y_guarda(proyecto, monkeypatch):
    guardado = {}
    monkeypatch.setattr(m.proyectos, "leer_config_proyecto",
                        lambda n: {"tema": "x", "lanzamiento": {"hasta": "22:00"}})
    monkeypatch.setattr(m.proyectos, "guardar_config_proyecto",
                        lambda reg, n, c: guardado.update({n: c}))
    malo = json.loads(m.configurar_lanzamiento("p1", agente_cli="gemini", hasta="25:00"))
    assert malo["guardado"] is False and len(malo["errores"]) == 2 and not guardado
    bueno = json.loads(m.configurar_lanzamiento("p1", iteraciones=0, agente_cli="claude",
                                                agente="anthropic/sonnet", hasta=""))
    assert bueno["guardado"] is True
    lanz = guardado["p1"]["lanzamiento"]
    assert lanz == {"hasta": "", "iteraciones": 0, "agente_cli": "claude",
                    "agente": "anthropic/sonnet"}
    assert guardado["p1"]["tema"] == "x"


def _repo_con_run(tmp_path, divergente=False):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t")
    git("config", "user.name", "T")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    git("checkout", "-q", "-b", "dedalo/2026-11-29_10-00-00")
    (tmp_path / "hecho.txt").write_text("x", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "tarea")
    if divergente:
        git("checkout", "-q", "main")
        (tmp_path / "otro.txt").write_text("y", encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "otro")
        git("checkout", "-q", "dedalo/2026-11-29_10-00-00")


@pytest.mark.parametrize("divergente", [False, True])
def test_integrar_run(proyecto, monkeypatch, divergente):
    (proyecto / ".gitignore").write_text("*.log\n*.jsonl\nloops*.json\n", encoding="utf-8")
    _repo_con_run(proyecto, divergente)
    monkeypatch.setattr(m.proyectos, "leer_config_proyecto",
                        lambda n: {"lanzamiento": {"padre": "main"}})
    if not divergente:
        assert json.loads(m.estado_proyecto("p1"))["run_sin_integrar"] == "dedalo/2026-11-29_10-00-00"
    datos = json.loads(m.integrar_run("p1"))
    if divergente:
        assert datos["integrado"] is False and "fast-forward" in datos["motivo"]
    else:
        assert datos == {"integrado": True, "rama": "main", "desde": "dedalo/2026-11-29_10-00-00"}
        assert json.loads(m.estado_proyecto("p1"))["run_sin_integrar"] == ""


def test_esperar_evento_devuelve_el_primero_pedido(proyecto, monkeypatch):
    log = proyecto / "progreso.log"
    desde = log.stat().st_size
    with open(log, "a", encoding="utf-8") as f:
        f.write("[x] GATE FALLÓ tras el agente (intento 1)\n"
                "[x] commit en dedalo/tareas/r/t1: dedalo: t1\n")
    monkeypatch.setattr(m, "_estado_loop", lambda n: {"corriendo": True})
    datos = json.loads(m.esperar_evento("p1", ["commit"], timeout=1, desde=desde))
    assert datos["evento"] == "commit" and datos["desde"] == log.stat().st_size
    assert json.loads(m.esperar_evento("p1", timeout=1, desde=desde))["evento"] == "fallo"
    assert json.loads(m.esperar_evento("p1", ["bloqueo"], timeout=1))["evento"] == "timeout"
    monkeypatch.setattr(m, "_estado_loop", lambda n: {"corriendo": False})
    assert json.loads(m.esperar_evento("p1", timeout=1))["evento"] == "fin"


def test_coste_acumulado_suma_runs_y_fases(proyecto):
    from dedalo.metricas import coste_acumulado
    (proyecto / "plan.md").write_text("## FASE A\n- [x] t1\n## FASE B | pausa\n- [ ] t2\n",
                                      encoding="utf-8")
    (proyecto / "metrics.jsonl").write_text(
        '{"tarea": "t1", "costo_usd": 0.5, "tokens_in": 10, "tokens_out": 5}\n'
        '{"tarea": "t1", "costo_usd": 0.25, "tokens_in": 4, "tokens_out": 1}\n'
        '{"tarea": "t2", "costo_usd": 0, "tokens_in": 0, "tokens_out": 0}\n', encoding="utf-8")
    (proyecto / "progreso.log").write_text("ESPERANDO CUOTA: se reanuda a las 18:41\n",
                                           encoding="utf-8")
    datos = coste_acumulado(str(proyecto), str(proyecto / "plan.md"), str(proyecto / "progreso.log"))
    assert datos["total"]["costo_usd"] == 0.75 and datos["total"]["llamadas"] == 3
    assert datos["por_fase"]["FASE A"]["costo_usd"] == 0.75
    assert datos["por_fase"]["FASE B"]["costo_usd"] == "no disponible"
    assert datos["reseteo_cuota"] == "18:41"
    assert "acumulado" in json.loads(m.resumen_metricas("p1"))


def test_limpiar_borra_lo_integrado_y_conserva_bloqueadas(proyecto, monkeypatch):
    (proyecto / ".gitignore").write_text("*.log\n*.jsonl\nloops*.json\n", encoding="utf-8")
    _repo_con_run(proyecto)

    def git(*a):
        subprocess.run(["git", *a], cwd=proyecto, check=True, capture_output=True)
    git("checkout", "-q", "main")
    git("merge", "-q", "--ff-only", "dedalo/2026-11-29_10-00-00")
    git("branch", "dedalo/tareas/2026-11-29_10-00-00/t1")
    git("branch", "dedalo/bloqueadas/2026-11-29_10-00-00/t2")
    monkeypatch.setattr(m.proyectos, "leer_config_proyecto",
                        lambda n: {"lanzamiento": {"padre": "main"}})
    datos = json.loads(m.limpiar("p1"))
    assert datos["borradas"] == 2
    assert datos["bloqueadas"] == ["dedalo/bloqueadas/2026-11-29_10-00-00/t2"]
    datos = json.loads(m.limpiar("p1", ["dedalo/bloqueadas/2026-11-29_10-00-00/t2"]))
    assert datos["descartadas"] == ["dedalo/bloqueadas/2026-11-29_10-00-00/t2"]
    assert datos["bloqueadas"] == []


def test_pista_tarea_llega_al_siguiente_intento_una_vez(proyecto):
    from dedalo import loop
    (proyecto / ".dedalo" / "estado").mkdir(parents=True)
    assert json.loads(m.pista_tarea("p1", "no existe", "x"))["guardada"] is False
    datos = json.loads(m.pista_tarea("p1", "bloqueada", "usa la API nueva"))
    assert datos == {"guardada": True, "tarea": "bloqueada", "estado": "bloqueada"}
    assert json.loads(m.pista_tarea("p1", "4", "por línea"))["tarea"] == "pendiente"
    assert loop.tomar_pista(str(proyecto), "Bloqueada") == "usa la API nueva"
    assert loop.tomar_pista(str(proyecto), "bloqueada") == ""


def test_deshacer_run_y_recuperar(proyecto, monkeypatch):
    (proyecto / ".gitignore").write_text("*.log\n*.jsonl\nloops*.json\n", encoding="utf-8")
    _repo_con_run(proyecto)

    def git(*a):
        return subprocess.run(["git", *a], cwd=proyecto, check=True, capture_output=True,
                              text=True).stdout.strip()
    git("checkout", "-q", "main")
    antes = git("rev-parse", "HEAD")
    git("merge", "-q", "--no-ff", "dedalo/2026-11-29_10-00-00", "-m",
        "dedalo: integrar dedalo/2026-11-29_10-00-00")
    monkeypatch.setattr(m.proyectos, "leer_config_proyecto",
                        lambda n: {"lanzamiento": {"padre": "main"}})
    vista = json.loads(m.deshacer_run("p1"))
    assert vista["deshecho"] is False and vista["vista_previa"]["volver_a"] == antes[:10]
    assert git("rev-parse", "HEAD") != antes  # preview touches nothing
    hecho = json.loads(m.deshacer_run("p1", confirmar=True))
    assert hecho["deshecho"] is True and git("rev-parse", "HEAD") == antes
    assert not (proyecto / "hecho.txt").exists()
    git("merge", "-q", "--ff-only", hecho["respaldo"])
    assert (proyecto / "hecho.txt").exists()
    (proyecto / "suelto.txt").write_text("x", encoding="utf-8")
    assert "sin commitear" in json.loads(m.deshacer_run("p1", confirmar=True))["motivo"]


def test_skills_cortas_se_instalan_sin_sobrescribir(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows home
    assert json.loads(m.instalar_skills("/etc/dedalo"))["copiadas"] == []
    destino = tmp_path / "skills"
    (destino / "dedalo-plan").mkdir(parents=True)
    (destino / "dedalo-plan" / "SKILL.md").write_text("mía", encoding="utf-8")
    datos = json.loads(m.instalar_skills(str(destino)))
    assert datos["ya_existian"] == ["dedalo-plan"]
    assert sorted(datos["copiadas"]) == ["dedalo-diagnostico", "dedalo-piloto", "dedalo-reglas"]
    assert (destino / "dedalo-plan" / "SKILL.md").read_text(encoding="utf-8") == "mía"
    for skill in (destino.glob("*/SKILL.md")):
        assert len(skill.read_text(encoding="utf-8")) <= 1500, skill
    assert "esperar_evento" in m.MANUAL and "resumen_proyecto" in m.MANUAL


def test_resumen_proyecto_es_corto_y_grafo(proyecto):
    (proyecto / "progreso.log").write_text(
        "== DEDALO INICIADO (x) ==\n[t] == Iteración 1: Hacer cosa (rama r) ==\n"
        "[2026-11-29 10:00:00] tarea BLOQUEADA: Hacer cosa\n", encoding="utf-8")
    texto = m.resumen_proyecto("p1")
    assert len(texto) < 600 and len(texto.splitlines()) == 4
    assert "tarea: 1: Hacer cosa" in texto and "1 tarea(s) bloqueada(s)" in texto
    g = json.loads(m.grafo("p1"))
    assert g["modo"] == "en fila" and [t["estado"] for t in g["tareas"]] == [
        "hecha", "pendiente", "bloqueada"]


def test_respuestas_cortas_por_defecto(proyecto):
    largo = "x" * 2000
    (proyecto / "incidencias.jsonl").write_text(
        "".join(json.dumps({"tipo": "gate", "motivo": largo}) + "\n" for _ in range(30)),
        encoding="utf-8")
    corto = m.leer_incidencias("p1")
    assert len(json.loads(corto)) == 10 and len(corto) < 5000
    assert len(json.loads(m.leer_incidencias("p1", 30, completo=True))[0]["motivo"]) == 2000
    assert len(m.cola_log("p1").splitlines()) <= 30


def test_nombres_de_herramientas_ascii():
    """MCP tool names must match [A-Za-z0-9_.-] (SEP-986): clients may hide others."""
    import re

    async def _listar():
        return [t.name for t in await m.servidor().list_tools()]
    nombres = asyncio.run(_listar())
    assert "agregar_tareas" in nombres
    assert all(re.fullmatch(r"[A-Za-z0-9_.-]+", n) for n in nombres), nombres


def test_editar_tarea_por_mcp_y_grafo_dice_que_modelo_usara(tmp_path, monkeypatch):
    import json as _json

    from dedalo import arbol
    from dedalo import mcp_server as m
    ruta = tmp_path / "app"
    ruta.mkdir()
    (ruta / "plan.md").write_text(
        "## F\n- [ ] base\n  criterio: x\n- [ ] api\n  depende: base\n  criterio: y\n",
        encoding="utf-8")
    monkeypatch.setattr(m, "_ruta_de", lambda nombre: str(ruta))
    monkeypatch.setattr(m, "_estado_loop", lambda nombre: {"corriendo": False})
    monkeypatch.setattr(arbol, "_conf_lanzamiento", lambda r: {
        "agente_cli": "codex", "agente": "openai/terra",
        "pesos": {"pesado": {"agente_cli": "codex", "agente": "openai/sol"}}})
    r = _json.loads(m.editar_tarea("app", "api", {"peso": "pesado", "gate": "pytest"}))
    assert r["editada"] is True
    texto = (ruta / "plan.md").read_text(encoding="utf-8")
    assert "  peso: pesado" in texto and "  gate: pytest" in texto
    g = {x["id"]: x for x in _json.loads(m.grafo("app"))["tareas"]}
    assert g["api"]["usara"] == {"agente_cli": "codex", "modelo": "openai/sol"}
    assert g["base"]["usara"]["modelo"] == "openai/terra" and g["base"]["desbloquea"] == ["api"]
    # never «done», no cycles, no unknown keys
    assert _json.loads(m.editar_tarea("app", "api", {"estado": "hecha"}))["editada"] is False
    assert _json.loads(m.editar_tarea("app", "base", {"depende": ["api"]}))["editada"] is False
    assert _json.loads(m.editar_tarea("app", "api", {"color": "x"}))["editada"] is False
    assert (ruta / "plan.md").read_text(encoding="utf-8") == texto


def test_correr_gate_usa_el_venv_del_proyecto(monkeypatch, tmp_path):
    """correr_gate puts the project's .venv first in PATH, like the loop."""
    venv = tmp_path / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    venv.mkdir(parents=True)
    monkeypatch.setattr(m, "_ruta_de", lambda nombre: str(tmp_path))
    monkeypatch.setattr(m.consentimiento, "concedido", lambda *a: True)
    monkeypatch.setattr(m.loop_launch, "juez_del_proyecto", lambda *a: None)
    monkeypatch.setattr(m.loop_launch, "config_de_proyecto", lambda n: ({}, None))
    vistos = {}

    class Resultado:
        returncode = 0
        pid = 1

        def communicate(self, timeout=None):
            return "", ""

    def popen_falso(cmd, **kwargs):
        vistos["env"] = kwargs["env"]
        return Resultado()

    monkeypatch.setattr(m.subprocess, "Popen", popen_falso)
    json.loads(m.correr_gate("p1", timeout_s=5))
    assert vistos["env"]["PATH"].split(os.pathsep)[0] == str(venv)
