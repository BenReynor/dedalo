# ruff: noqa: F811 - pytest fixture `proyecto` imported from test_mcp_server
"""FASE 6 MCP tools: tareas_en_curso, continuar_fase, ensayo, tareas_propuestas,
estado_loop with quota/phase/lanes and the safe launch options."""

import json
import os
from types import SimpleNamespace

import pytest

pytest.importorskip("mcp")

from dedalo import loop  # noqa: E402
from dedalo import mcp_server as m  # noqa: E402
from tests.test_mcp_server import proyecto  # noqa: E402,F401,F811 - shared fixture

INICIO = "[t] == DEDALO INICIADO (agente=x) ==\n"


def _corriendo(monkeypatch, si):
    monkeypatch.setattr(m.loops_estado, "estado",
                        lambda n: {"corriendo": si, "pid": 7 if si else None, "origen": "mcp"})


def _log(proyecto, texto):
    (proyecto / "progreso.log").write_text(INICIO + texto, encoding="utf-8")


def test_herramientas_nuevas_registradas():
    import asyncio

    async def _listar():
        return [t.name for t in await m.servidor().list_tools()]
    tools = asyncio.run(_listar())
    for nombre in ("tareas_en_curso", "continuar_fase", "ensayo", "tareas_propuestas"):
        assert nombre in tools
    assert "continuar_fase" in m.MANUAL and "tareas_propuestas" in m.MANUAL


def test_tareas_en_curso_y_carriles(proyecto, monkeypatch):
    _corriendo(monkeypatch, True)
    _log(proyecto, "[t] == Iteración 3: pendiente (rama dedalo/tareas/r/t3)\n")
    datos = json.loads(m.tareas_en_curso("p1"))
    assert datos["tareas"] == [{"carril": 1, "iteracion": 3, "tarea": "pendiente",
                                "rama": "dedalo/tareas/r/t3"}]
    estado = json.loads(m.estado_loop("p1"))
    assert estado["carriles_activos"] == 1 and estado["cuota"] == {"esperando": False}
    _corriendo(monkeypatch, False)
    assert json.loads(m.tareas_en_curso("p1"))["tareas"] == []


def test_estado_loop_dice_si_espera_cuota(proyecto, monkeypatch):
    _corriendo(monkeypatch, True)
    _log(proyecto, "[t] == Iteración 2: a (rama x)\n"
                   "[t] ESPERANDO CUOTA: se reanuda a las 14:30 (tokens agotados)\n")
    assert json.loads(m.estado_loop("p1"))["cuota"] == {"esperando": True, "reanuda": "14:30"}
    _log(proyecto, "[t] ESPERANDO CUOTA: se reanuda a las 14:30\n[t] == Iteración 3: b (rama y)\n")
    assert json.loads(m.estado_loop("p1"))["cuota"]["esperando"] is False


def test_pausa_de_fase_y_continuar(proyecto, monkeypatch):
    _corriendo(monkeypatch, False)
    _log(proyecto, "[t] PAUSA DEL PLAN: fase terminada «FASE 1»; pruébala y relanza para "
                   "seguir. Verificación manual:\n  - abrir la app\n  - entrar con un usuario\n")
    pausa = json.loads(m.estado_loop("p1"))["pausa_fase"]
    assert pausa["fase"] == "FASE 1"
    assert pausa["verificacion_manual"] == ["abrir la app", "entrar con un usuario"]
    lanzados = []
    monkeypatch.setattr(m, "iniciar_loop", lambda n: lanzados.append(n) or json.dumps({"pid": 9}))
    datos = json.loads(m.continuar_fase("p1"))
    assert datos["continuado"] is True and datos["fase_anterior"] == "FASE 1" and lanzados == ["p1"]


def test_continuar_fase_sin_pausa_o_corriendo(proyecto, monkeypatch):
    _corriendo(monkeypatch, False)
    _log(proyecto, "[t] == DEDALO FINALIZADO ==\n")
    assert json.loads(m.continuar_fase("p1"))["continuado"] is False
    _corriendo(monkeypatch, True)
    assert "corriendo" in json.loads(m.continuar_fase("p1"))["motivo"]


def test_ensayo_por_mcp(proyecto):
    datos = json.loads(m.ensayo("p1"))
    assert datos  # same dry run as validar_plan, on its own


def _cfg(proyecto):
    return SimpleNamespace(plan_md=str(proyecto / "plan.md"), proyecto=str(proyecto))


def test_el_agente_propone_y_se_aprueba_o_descarta(proyecto, monkeypatch):
    _corriendo(monkeypatch, False)
    plan = proyecto / "plan.md"
    antes = plan.read_text(encoding="utf-8")
    # The agent adds two tasks (one with its criterion) and edits nothing else.
    plan.write_text(antes + "- [ ] nueva A\n  criterio: existe a\n- [ ] nueva B\n",
                    encoding="utf-8")
    assert loop.apartar_propuestas(_cfg(proyecto), antes, "pendiente") == 2
    assert plan.read_text(encoding="utf-8").rstrip("\n") == antes.rstrip("\n")
    lista = json.loads(m.tareas_propuestas("p1"))["propuestas"]
    assert [p["titulo"] for p in lista] == ["nueva A", "nueva B"]
    assert lista[0]["propuesta_por"] == "pendiente"
    aprobada = json.loads(m.tareas_propuestas("p1", "aprobar", [lista[0]["n"]]))
    assert aprobada["aprobadas"] == ["nueva A"]
    texto = plan.read_text(encoding="utf-8")
    assert "- [ ] nueva A\n  criterio: existe a" in texto and "nueva B" not in texto
    assert json.loads(m.tareas_propuestas("p1", "descartar", [lista[1]["n"]]))["descartadas"] == \
        ["nueva B"]
    assert json.loads(m.tareas_propuestas("p1"))["propuestas"] == []
    assert "error" in json.loads(m.tareas_propuestas("p1", "aprobar", [99]))


def test_sin_tareas_nuevas_no_se_aparta_nada(proyecto):
    plan = proyecto / "plan.md"
    antes = plan.read_text(encoding="utf-8")
    plan.write_text(antes.replace("- [ ] pendiente", "- [x] pendiente"), encoding="utf-8")
    assert loop.apartar_propuestas(_cfg(proyecto), antes, "pendiente") == 0


def test_lanzamiento_opciones_seguras_si_y_las_que_bajan_seguridad_no(proyecto, monkeypatch):
    guardado = {}
    monkeypatch.setattr(m.proyectos, "leer_config_proyecto", lambda n: {})
    monkeypatch.setattr(m.proyectos, "guardar_config_proyecto",
                        lambda reg, n, c: guardado.update({n: c}))
    bueno = json.loads(m.configurar_lanzamiento(
        "p1", costo_iter=0.5, modelo_juez="openai/gpt-5", padre="main", trabajo="dev",
        pausar_si_crece=True, razonamiento={"tarea": "high", "juez": "low"},
        propuestas_con_aprobacion=True, revision_manual=True, red_agente=False))
    assert bueno["guardado"] is True
    lanz = guardado["p1"]["lanzamiento"]
    assert lanz["razonamiento_tarea"] == "high" and lanz["propuestas_con_aprobacion"] is True
    assert lanz["revision_manual"] is True and lanz["red_agente"] is False
    guardado.clear()
    malo = json.loads(m.configurar_lanzamiento("p1", revision_manual=False, red_agente=True,
                                               padre="--upload-pack=x"))
    assert malo["guardado"] is False and len(malo["errores"]) == 3 and not guardado
    with pytest.raises(TypeError):
        m.configurar_lanzamiento("p1", push=True)  # GUI only
    with pytest.raises(TypeError):
        m.configurar_lanzamiento("p1", sin_sandbox_codex=True)


def test_opcion_propuestas_llega_al_motor():
    from dedalo import loop_launch
    env = loop_launch.construir_entorno({"propuestas_con_aprobacion": True}, {}, ["codex"],
                                        {"PATH": "/usr/bin"})
    assert env.get("PROPUESTAS_CON_APROBACION") == "1"
    env = loop_launch.construir_entorno({}, {}, ["codex"], {"PATH": "/usr/bin"})
    assert "PROPUESTAS_CON_APROBACION" not in env


def test_max_agentes_y_registro_de_cambios(proyecto, monkeypatch):
    guardado = {}
    monkeypatch.setattr(m.proyectos, "leer_config_proyecto", lambda n: {})
    monkeypatch.setattr(m.proyectos, "guardar_config_proyecto",
                        lambda reg, n, c: guardado.update({n: c}))
    assert json.loads(m.configurar_lanzamiento("p1", max_agentes=3, compilacion="propia"))[
        "guardado"] is True
    assert guardado["p1"]["lanzamiento"]["max_agentes"] == 3
    assert len(json.loads(m.configurar_lanzamiento("p1", max_agentes=20,
                                                   compilacion="x"))["errores"]) == 2
    from dedalo import loop_launch
    env = loop_launch.construir_entorno({"max_agentes": 3, "compilacion": "propia"}, {},
                                        ["codex"], {"PATH": "/usr/bin"})
    assert env["MAX_AGENTES"] == "3" and env["COMPILACION_CARRILES"] == "propia"
    ruta = m.rutas.estado(str(proyecto), "registro_cambios.jsonl")
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(json.dumps({"tarea": "A", "archivos": [], "fuera_de_zona": ["x"]}) + "\nroto\n")
    assert json.loads(m.registro_cambios("p1"))["cambios"][0]["fuera_de_zona"] == ["x"]


def test_estado_loop_con_dos_carriles(proyecto, monkeypatch):
    _corriendo(monkeypatch, True)
    _log(proyecto, "[t] == Iteración 1: A (rama dedalo/tareas/r/t1) [carril 1]\n"
                   "[t] == Iteración 2: B (rama dedalo/tareas/r/t2) [carril 2]\n")
    estado = json.loads(m.estado_loop("p1"))
    assert estado["carriles_activos"] == 2
    assert [c["carril"] for c in estado["carriles"]] == [1, 2]
