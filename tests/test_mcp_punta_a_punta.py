"""A whole run driven only through the MCP (example in docs/MCP.md).

configurar_lanzamiento → validar_plan → ensayo → confiar_gate → iniciar_loop
with 2 lanes → grafo → the run stops at the end of the phase → an agent's
proposed task is approved → pista_tarea → continuar_fase → the plan ends.
The engine is real (a subprocess); the agent is a fake opencode script.
"""

import json
import os
import subprocess
import time

import pytest

pytest.importorskip("mcp")

from dedalo import mcp_server as m  # noqa: E402
from dedalo import net  # noqa: E402

PLAN = """# PLAN

## FASE 1 — Base | pausa
- [ ] Modulo A
  id: a
  criterio: existe un archivo nuevo
- [ ] Modulo B
  id: b
  criterio: existe un archivo nuevo

## FASE 2 — Juntos | depende: FASE 1
- [ ] Unir A y B
  id: union
  criterio: existe un archivo nuevo
"""

AGENTE = r"""#!/usr/bin/env bash
if [ "$1" = "debug" ]; then echo "{}"; exit 0; fi
if [ "$1" = "session" ]; then echo "[]"; exit 0; fi
case "$*" in
  *"Eres el REVISOR"*) echo "VERDICT: PASS"; exit 0 ;;
esac
sleep 1
mkdir -p src
echo "x" > "src/f_${DEDALO_SLOT:-0}_$(date +%s%N).txt"
case "$*" in
  *"Modulo A"*) printf -- '- [ ] Documentar A\n  criterio: existe docs/a.md\n' >> plan.md ;;
esac
echo '{"usage":{"input_tokens":1,"output_tokens":1}}'
"""


def _esperar_fin(nombre, limite=120):
    t0 = time.time()
    while time.time() - t0 < limite:
        if not json.loads(m.estado_loop(nombre))["corriendo"]:
            return True
        time.sleep(0.5)
    return False


@pytest.mark.skipif(os.name == "nt", reason="bash fake agent")
def test_run_completo_solo_por_mcp(tmp_path, monkeypatch):
    if not net._probar():
        pytest.skip("the engine checks internet on start")
    proyecto = tmp_path / "proyecto"
    proyecto.mkdir()
    for args in (["init", "-q", "-b", "master"], ["config", "user.email", "t@t"],
                 ["config", "user.name", "T"]):
        subprocess.run(["git", *args], cwd=proyecto, check=True)
    (proyecto / ".gitignore").write_text(".dedalo/\n", encoding="utf-8")
    (proyecto / "plan.md").write_text(PLAN, encoding="utf-8")
    checks = proyecto / ".dedalo" / "scripts" / "gate_checks"
    checks.mkdir(parents=True)
    (checks / "01_ok.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    (checks / "01_ok.sh").chmod(0o755)
    (proyecto / ".dedalo" / "estado").mkdir()
    subprocess.run(["git", "add", "-A"], cwd=proyecto, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=proyecto, check=True)
    agente = tmp_path / "bin" / "opencode"
    agente.parent.mkdir()
    agente.write_text(AGENTE, encoding="utf-8")
    agente.chmod(0o755)
    monkeypatch.setenv("PATH", f"{agente.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CLI_OPENCODE", str(agente))
    for clave in ("DEDALO_CARRILES", "DEDALO_CARPETA_USUARIO", "DEDALO_COPIA"):
        monkeypatch.delenv(clave, raising=False)
    registro = {"e2e": {"ruta": str(proyecto)}}
    monkeypatch.setattr(m.proyectos, "cargar", lambda: registro)
    config = {}
    monkeypatch.setattr(m.proyectos, "leer_config_proyecto", lambda n: dict(config))
    monkeypatch.setattr(m.proyectos, "guardar_config_proyecto",
                        lambda reg, n, c: config.update(c))
    monkeypatch.setattr(m.loops_estado, "RUTA", str(tmp_path / "loops.json"))
    monkeypatch.setattr(m.loops_estado, "_RUTA_LEGACY", str(tmp_path / "loops_legacy.json"))
    monkeypatch.setattr(m.modelos, "agentes_operativos", lambda *a, **k: ["opencode"])
    monkeypatch.setattr(m.loop_launch, "en_scope_propio", lambda p, a, n, env=None: (p, a))

    # 1. Configure: 2 lanes, proposed tasks wait for approval, no reviewer pass.
    conf = json.loads(m.configurar_lanzamiento(
        "e2e", iteraciones=10, agente_cli="opencode", revisor_cli="opencode",
        max_agentes=2, propuestas_con_aprobacion=True, hasta=""))
    assert conf["guardado"] is True, conf
    # 2. Validate and dry run.
    assert json.loads(m.validar_plan("e2e"))["errores"] == []
    assert json.loads(m.ensayo("e2e"))
    # 3. Trust the gate and launch.
    m.confiar_gate("e2e")
    lanzado = json.loads(m.iniciar_loop("e2e"))
    assert lanzado.get("pid"), lanzado
    assert _esperar_fin("e2e"), m.cola_log("e2e", 40)
    log = (proyecto / ".dedalo" / "estado" / "progreso.log").read_text(encoding="utf-8")
    assert "MODO PARALELO" in log and "CARRILES ACTIVOS: 2" in log, log[-2500:]
    # 4. The graph: phase 1 done, phase 2 waiting for the pause.
    nodos = {t["id"]: t for t in json.loads(m.grafo("e2e"))["tareas"]}
    assert nodos["a"]["estado"] == nodos["b"]["estado"] == "hecha"
    assert nodos["union"]["estado"] == "pendiente" and nodos["union"]["piso"] == 1
    # 5. The run stopped at the end of FASE 1.
    estado = json.loads(m.estado_loop("e2e"))
    assert estado["pausa_fase"] and "FASE 1" in estado["pausa_fase"]["fase"], estado
    # 6. The agent proposed a task while doing «Modulo A»: approve it.
    propuestas = json.loads(m.tareas_propuestas("e2e"))["propuestas"]
    assert [p["titulo"] for p in propuestas] == ["Documentar A"]
    assert json.loads(m.tareas_propuestas("e2e", "aprobar", [propuestas[0]["n"]]))["aprobadas"]
    # 7. A hint for the next task, then go on after the phase pause.
    json.loads(m.pista_tarea("e2e", "Unir A y B", "reutiliza lo de A y B"))
    seguido = json.loads(m.continuar_fase("e2e"))
    assert seguido["continuado"] is True, seguido
    assert _esperar_fin("e2e"), m.cola_log("e2e", 40)
    log = (proyecto / ".dedalo" / "estado" / "progreso.log").read_text(encoding="utf-8")
    assert "PISTA del usuario" in log
    plan = (proyecto / "plan.md").read_text(encoding="utf-8")
    assert "- [ ]" not in plan, plan
    assert "- [x] Unir A y B" in plan and "- [x] Documentar A" in plan
