"""Task graph: ids, dependencies, phase inheritance, validation, scheduling."""

from dedalo import grafo
from dedalo.plan import main as plan_main

PLAN = """# PLAN
## FASE 1 — Base
- [x] Crear esqueleto
  id: esqueleto
- [ ] API de usuarios
  depende: esqueleto
- [ ] Pantalla de login
  depende: api-de-usuarios
## FASE 2 — Extras | depende: FASE 1
- [ ] Informes
"""


def test_ids_automaticos_y_unicos():
    tareas, _ = grafo.leer("- [ ] Hacer algo\n- [ ] Hacer algo\n- [ ] Ñandú rápido\n")
    assert [t["id"] for t in tareas] == ["hacer-algo", "hacer-algo-2", "nandu-rapido"]


def test_grafo_correcto_de_tres_pisos_y_herencia_de_fase():
    v = grafo.validar(PLAN)
    assert v["errores"] == []
    assert v["pisos"] == {"esqueleto": 0, "api-de-usuarios": 1, "pantalla-de-login": 2,
                          "informes": 3}
    assert v["necesita"]["informes"] == {"esqueleto", "api-de-usuarios", "pantalla-de-login"}


def test_ciclos_ids_inexistentes_y_repetidos():
    texto = ("- [ ] a\n  id: a\n  depende: c\n- [ ] b\n  id: b\n  depende: a\n"
             "- [ ] c\n  id: c\n  depende: b, zeta\n- [ ] d\n  id: a\n"
             "## FASE 9 | depende: FASE 7\n- [ ] e\n")
    errores = grafo.validar(texto)["errores"]
    assert any("«zeta», que no existe" in e for e in errores)
    assert any("id «a» repetido" in e for e in errores)
    assert any(e.startswith("ciclo de dependencias: ") and "→" in e for e in errores)
    assert any("«FASE 7», que no existe" in e for e in errores)


def test_planificador_orden_bloqueos_y_fin():
    t, esperando = grafo.siguiente(PLAN)
    assert t["id"] == "api-de-usuarios" and esperando == {}
    bloqueado = PLAN.replace("- [ ] API de usuarios", "- [B] API de usuarios")
    t, esperando = grafo.siguiente(bloqueado)
    assert t is None
    assert esperando == {"pantalla-de-login": "api-de-usuarios", "informes": "api-de-usuarios"}
    paralelo = "- [ ] a\n  id: a\n- [ ] b\n  id: b\n  depende: a\n- [ ] c\n  id: c\n"
    assert grafo.siguiente(paralelo)[0]["id"] == "a"
    assert grafo.siguiente(paralelo.replace("- [ ] a", "- [B] a"))[0]["id"] == "c"


def test_sin_depende_es_el_plan_clasico():
    assert not grafo.con_dependencias("- [ ] a\n  criterio: x\n- [ ] b\n")
    assert grafo.con_dependencias(PLAN)


def test_cli_check(tmp_path, capsys):
    ok = tmp_path / "ok.md"
    ok.write_text(PLAN, encoding="utf-8")
    assert plan_main(["check", str(ok)]) == 0
    assert '"pisos": 4' in capsys.readouterr().out
    malo = tmp_path / "malo.md"
    malo.write_text("- [ ] a\n  depende: nada\n", encoding="utf-8")
    assert plan_main(["check", str(malo)]) == 1


def test_disposicion_del_arbol_estados_y_aristas():
    from dedalo.arbol import disposicion
    nodos, aristas = disposicion(PLAN.replace("- [ ] Informes", "- [B] Informes"),
                                 en_curso="API de usuarios")
    estado = {n["id"]: n["estado"] for n in nodos}
    assert estado == {"esqueleto": "hecha", "api-de-usuarios": "en_curso",
                      "pantalla-de-login": "esperando", "informes": "bloqueada"}
    assert ("esqueleto", "api-de-usuarios") in aristas
    assert {n["id"]: n["col"] for n in nodos}["pantalla-de-login"] == 2
    # a plan without dependencies: one column per phase, no edges
    nodos, aristas = disposicion("## A\n- [ ] x\n- [ ] y\n## B\n- [ ] z\n")
    assert [(n["col"], n["fila"]) for n in nodos] == [(0, 0), (0, 1), (1, 0)] and aristas == []
    assert [n["estado"] for n in nodos] == ["disponible", "disponible", "disponible"]


def test_grafo_dice_que_modelo_usara_cada_tarea_y_que_corre_en_paralelo():
    from dedalo.arbol import agente_de, disposicion
    plan = ("## A\n- [ ] base\n  id: base\n  peso: ligero\n  criterio: existe\n"
            "- [ ] uno\n  id: uno\n  depende: base\n  modelo: openai/x\n"
            "- [ ] dos\n  id: dos\n  depende: base\n  peso: pesado\n")
    conf = {"agente_cli": "codex", "agente": "openai/terra",
            "pesos": {"ligero": {"agente_cli": "codex", "agente": "openai/luna"},
                      "pesado": {"agente_cli": "codex", "agente": "openai/sol"}}}
    nodos, aristas = disposicion(plan)
    por = {n["id"]: n for n in nodos}
    assert por["base"]["criterio"] == "existe" and por["dos"]["peso"] == "pesado"
    assert agente_de(por["base"], conf) == ("codex", "openai/luna")    # by weight
    assert agente_de(por["uno"], conf) == ("codex", "openai/x")        # its own model
    assert agente_de({"peso": ""}, conf) == ("codex", "openai/terra")  # project default
    assert set(aristas) == {("base", "uno"), ("base", "dos")}
    nodos, _ = disposicion(plan.replace("- [ ] base", "- [x] base"), en_curso=("uno", "dos"))
    assert {n["id"]: n["estado"] for n in nodos} == {"base": "hecha", "uno": "en_curso",
                                                     "dos": "en_curso"}


def test_el_grafo_lee_la_configuracion_del_proyecto_por_su_ruta(monkeypatch, tmp_path):
    """The graph and the task editor said «auto» for every task: the project's
    launch options were looked up under a key the registry does not have."""
    from dedalo import arbol, proyectos
    monkeypatch.setattr(proyectos, "cargar", lambda: {"Demo": {"ruta": str(tmp_path)}})
    monkeypatch.setattr(proyectos, "leer_config_proyecto", lambda nombre: {
        "lanzamiento": {"agente_cli": "codex", "agente": "openai/terra"}} if nombre == "Demo" else {})
    conf = arbol._conf_lanzamiento(str(tmp_path))
    assert arbol.agente_de({"peso": ""}, conf) == ("codex", "openai/terra")
    assert arbol._conf_lanzamiento(str(tmp_path / "otro")) == {}
