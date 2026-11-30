"""Parallel mode pieces: lane copies, lane environment, ready tasks with
zones, memory warning, change report, «under construction» map and the
lane status read from the log."""

import json
import os
import subprocess

import pytest

from dedalo import carriles


def _repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
                 ["config", "user.name", "T"]):
        subprocess.run(["git", *args], cwd=r, check=True)
    (r / "a.txt").write_text("a\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=r, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=r, check=True)
    return r


def test_dos_copias_a_la_vez_y_se_borran(tmp_path):
    r = _repo(tmp_path)
    base = tmp_path / "carriles"
    c1 = carriles.crear_copia(str(r), str(base), "t1", "dedalo/tareas/x/t1", "main")
    c2 = carriles.crear_copia(str(r), str(base), "t2", "dedalo/tareas/x/t2", "main")
    (tmp_path / "carriles" / "t1" / "uno.txt").write_text("1", encoding="utf-8")
    (tmp_path / "carriles" / "t2" / "dos.txt").write_text("2", encoding="utf-8")
    assert carriles.archivos_cambiados(c1, "main") == ["uno.txt"]
    assert carriles.archivos_cambiados(c2, "main") == ["dos.txt"]
    os.chmod(os.path.join(c1, "a.txt"), 0o444)  # read-only files are removed too
    for c in (c1, c2):
        carriles.borrar_copia(str(r), c)
        assert not os.path.exists(c)
    lista = subprocess.run(["git", "worktree", "list"], cwd=r, capture_output=True, text=True)
    assert len(lista.stdout.strip().splitlines()) == 1


def test_entorno_por_carril():
    e1 = carriles.entorno_carril({"PATH": "/x"}, 1, "/c1", "propia")
    e2 = carriles.entorno_carril({"PATH": "/x"}, 2, "/c2", "compartida", original="/orig")
    assert (e1["DEDALO_SLOT"], e2["DEDALO_SLOT"]) == ("1", "2")
    assert e1["DEDALO_PORT_BASE"] != e2["DEDALO_PORT_BASE"]
    assert e1["CARGO_TARGET_DIR"] == os.path.join("/c1", "target")
    assert e2["CARGO_TARGET_DIR"] == os.path.join("/orig", "target")


PLAN = """# P
## F
- [ ] A
  id: a
  zona: src/api
- [ ] B
  id: b
  zona: src/api
- [ ] C
  id: c
- [ ] D
  id: d
  depende: a, c
"""


def test_tareas_listas_respetan_dependencias_y_zonas():
    assert carriles.listas(PLAN, (), 3) == ["A", "C"]  # B shares A's zone, D waits
    assert carriles.listas(PLAN, ("A",), 3) == ["C"]
    assert carriles.listas(PLAN.replace("- [ ] A", "- [x] A").replace("- [ ] C", "- [x] C"),
                           (), 3) == ["B", "D"]
    # A plan without depende is a chain: one at a time.
    simple = "# P\n- [ ] uno\n- [ ] dos\n"
    assert carriles.listas(simple, (), 3) == ["uno"]
    assert carriles.listas(simple, ("uno",), 3) == []


def test_aviso_de_memoria_con_valores_simulados():
    meminfo = "MemTotal: 16000000 kB\nMemAvailable:    3072000 kB\n"
    libre = carriles.memoria_libre_mb(lambda: meminfo)
    assert libre == 3000
    aviso, sugeridos = carriles.aviso_memoria(4, libre)
    assert "3000 MB" in aviso and sugeridos == 2
    assert carriles.aviso_memoria(2, libre) == ("", 2)
    assert carriles.aviso_memoria(4, None) == ("", 4)


def test_informe_de_cambios_y_fuera_de_zona(tmp_path):
    r = _repo(tmp_path)
    subprocess.run(["git", "checkout", "-q", "-b", "t"], cwd=r, check=True)
    (r / "src" / "api").mkdir(parents=True)
    (r / "src" / "api" / "login.py").write_text("x\ny\n", encoding="utf-8")
    (r / "README.md").write_text("doc\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=r, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "t"], cwd=r, check=True)
    inf = carriles.informe(str(r), "main", "t", "Login", zona="src/api")
    assert {a["ruta"] for a in inf["archivos"]} == {"src/api/login.py", "README.md"}
    assert inf["fuera_de_zona"] == ["README.md"]
    assert "2 archivo(s)" in inf["explicacion"]
    json.dumps(inf)


def test_solapes_y_mapa_en_obras():
    assert carriles.solapes(["a.py", "plan.md"], {"B": ["a.py", "b.py"], "C": ["c.py"]}) == \
        {"B": ["a.py"]}
    assert carriles.solapes(["plan.md"], {"B": ["plan.md"]}) == {}  # coordinator's files
    mapa = "src/a.py  funciones: x\nsrc/b.py  funciones: y\n"
    marcado = carriles.mapa_en_obras(mapa, {"t2": ["src/a.py"]})
    assert "src/a.py  funciones: x  [en obras por t2]" in marcado
    assert "src/b.py  funciones: y\n" in marcado + "\n" and "no los toques" in marcado
    assert carriles.mapa_en_obras(mapa, {}) == mapa


def test_carriles_abiertos_desde_el_log():
    run = ("== DEDALO INICIADO ==\n"
           "== Iteración 1: A (rama dedalo/tareas/r/t1) [carril 1]\n"
           "== Iteración 2: B (rama dedalo/tareas/r/t2) [carril 2]\n"
           "integrada [carril 1] dedalo/tareas/r/t1 -> dedalo/r\n"
           "== Iteración 3: C (rama dedalo/tareas/r/t3) [carril 1]\n")
    assert [c["tarea"] for c in carriles.en_curso_del_log(run)] == ["B", "C"]
    assert carriles.en_curso_del_log(run + "== DEDALO FINALIZADO ==\n") == []
    en_fila = "== Iteración 4: D (rama dedalo/tareas/r/t4)\n"
    assert carriles.en_curso_del_log(en_fila) == [{"carril": 1, "iteracion": 4, "tarea": "D",
                                                    "rama": "dedalo/tareas/r/t4"}]


@pytest.fixture
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_smoke_ejecutar_con_dos_carriles(app, tmp_path, monkeypatch):
    from dedalo import app as app_mod
    from dedalo import proyectos
    for metodo in ("_cargar_modelos_en_fondo", "_sondear_sesiones_en_fondo", "_comprobar_net"):
        monkeypatch.setattr(app_mod.Ventana, metodo, lambda self: None)
    p = tmp_path / "p"
    (p / ".dedalo" / "estado").mkdir(parents=True)
    (p / "plan.md").write_text(PLAN, encoding="utf-8")
    (p / ".dedalo" / "estado" / "progreso.log").write_text(
        "== DEDALO INICIADO ==\n== Iteración 1: A (rama dedalo/tareas/r/t1) [carril 1]\n"
        "== Iteración 2: C (rama dedalo/tareas/r/t2) [carril 2]\n", encoding="utf-8")
    proyectos.guardar({"p": {"ruta": str(p)}})
    w = app_mod.Ventana()
    try:
        w.pan_ejec.spin_agentes.setValue(2)
        assert w.pan_ejec.config()["max_agentes"] == 2
        real = app_mod.cabina.vista_loop
        monkeypatch.setattr(app_mod.cabina, "vista_loop",
                            lambda *a, **k: {**real(*a, **k), "corriendo": True,
                                             "estado": "corriendo", "e": {"fase": "Agente"}})
        w._refrescar_cabina()
        assert not w.pan_ejec.cabina.lbl_carriles.isHidden()
        assert "2" in w.pan_ejec.cabina.lbl_carriles.text()
        lista = w.pan_ejec.lista_tareas
        lista.set_plan(str(p / "plan.md"))
        carriles_col = [lista.tabla.item(f, 6).text() for f in range(lista.tabla.rowCount())]
        assert "▶ 1" in carriles_col and "▶ 2" in carriles_col
        pisos = [lista.tabla.item(f, 4).text() for f in range(lista.tabla.rowCount())]
        assert "1" in pisos  # D is on floor 1
    finally:
        w.close()
        w.deleteLater()


def _sin_fecha(texto):
    return [li for li in texto.splitlines() if not li.startswith("# Generated by")]


def test_mapeo_incremental_igual_al_completo(tmp_path):
    from dedalo import mapeo
    p = tmp_path / "p"
    (p / "src").mkdir(parents=True)
    (p / "tests").mkdir()
    (p / "src" / "app.py").write_text("@app.get('/a')\ndef a():\n    pass\n", encoding="utf-8")
    (p / "tests" / "test_app.py").write_text("def test_uno():\n    pass\n", encoding="utf-8")
    cache = {}
    mapeo.construir(str(p), cache)
    # A task changes one file, adds another and deletes nothing.
    (p / "src" / "app.py").write_text("@app.get('/a')\n@app.post('/b')\ndef a():\n    pass\n",
                                      encoding="utf-8")
    (p / "tests" / "test_nuevo.py").write_text("def test_dos():\n    pass\n", encoding="utf-8")
    incremental = mapeo.construir(str(p), cache, ["src/app.py", "tests/test_nuevo.py"])
    completo = mapeo.construir(str(p))
    assert _sin_fecha(incremental) == _sin_fecha(completo)
    assert "/b" in incremental and "test_dos" in incremental
    (p / "tests" / "test_nuevo.py").unlink()
    assert _sin_fecha(mapeo.construir(str(p), cache, [])) == _sin_fecha(mapeo.construir(str(p)))


def test_conflicto_repetido_bloquea_la_tarea(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from dedalo import loop
    r = _repo(tmp_path)
    run = lambda *a: subprocess.run(["git", *a], cwd=r, check=True, capture_output=True)  # noqa: E731
    run("checkout", "-q", "-b", "dedalo/run")
    (r / "plan.md").write_text("# P\n- [ ] T\n", encoding="utf-8")
    (r / "a.txt").write_text("del run\n", encoding="utf-8")
    run("add", "-A")
    run("commit", "-q", "-m", "run")
    run("checkout", "-q", "-b", "dedalo/tareas/r/t1", "main")
    (r / "a.txt").write_text("de la tarea\n", encoding="utf-8")
    run("commit", "-q", "-am", "tarea")
    run("checkout", "-q", "dedalo/run")
    estado = r / ".dedalo" / "estado"
    estado.mkdir(parents=True)
    cfg = SimpleNamespace(proyecto=str(r), plan_md=str(r / "plan.md"),
                          lecciones=str(r / "lecciones.md"), log=str(estado / "progreso.log"),
                          incidencias=str(estado / "incidencias.jsonl"), mapa=str(estado / "m"),
                          environ={}, vivo=None)
    monkeypatch.setattr(loop, "_incidencia", lambda *a, **k: None)
    st = SimpleNamespace(hecho=1, before="", after="", fallos_gate=[])
    d = {"lane": SimpleNamespace(proyecto=str(r), plan_md=str(r / "plan.md"), ultimo_motivo=None),
         "st": st, "rama_run": "dedalo/run", "rama_tarea": "dedalo/tareas/r/t1",
         "iteracion": 1, "slot": 1, "commiteada": True, "plan_antes": ""}
    situacion = {"en_curso": {}, "rehechas": {"T": loop.REHACER_CONFLICTO}, "contexto": {},
                 "esperan": {}, "cache_mapa": {}}
    assert loop._integrar_carril(cfg, d, "T", situacion) == "bloqueada"
    assert "- [B] T" in (r / "plan.md").read_text(encoding="utf-8")
    assert "chocó 3 veces" in (estado / "progreso.log").read_text(encoding="utf-8")
    assert "Conflicto repetido" in (r / "lecciones.md").read_text(encoding="utf-8")
    # The merge was aborted: no merge in progress and no conflicted files
    # (plan.md only carries the coordinator's [B] mark).
    estado_git = subprocess.run(["git", "status", "--porcelain"], cwd=r, capture_output=True,
                                text=True).stdout
    assert not (r / ".git" / "MERGE_HEAD").exists()
    assert "UU " not in estado_git and (r / "a.txt").read_text() == "del run\n"


def test_el_modo_paralelo_no_deja_variables_de_entorno(tmp_path, monkeypatch):
    """A later run in the same process must not inherit the lanes' folder."""
    from types import SimpleNamespace

    from dedalo import loop
    monkeypatch.delenv("DEDALO_CARRILES", raising=False)
    monkeypatch.setenv("DEDALO_CARPETA_USUARIO", "/previa")
    vistos = {}

    def dentro(cfg, *a):
        vistos.update({k: os.environ.get(k) for k in ("DEDALO_CARRILES", "DEDALO_CARPETA_USUARIO")})
        return None
    from dedalo import loop_carriles
    monkeypatch.setattr(loop_carriles, "_bucle_paralelo_dentro", dentro)
    monkeypatch.setattr(loop.rutas, "carpeta_real", lambda p: str(tmp_path))
    loop._bucle_paralelo(SimpleNamespace(proyecto=str(tmp_path)), "dedalo/r", False, "")
    assert vistos["DEDALO_CARPETA_USUARIO"] == str(tmp_path) and vistos["DEDALO_CARRILES"]
    assert os.environ["DEDALO_CARPETA_USUARIO"] == "/previa"
    assert "DEDALO_CARRILES" not in os.environ


def test_se_pide_explicacion_de_los_archivos_fuera_de_zona(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from dedalo import loop
    pedidos = []

    def agente(cfg, agente, salida, modelo, prompt, tarea, iteracion, **k):
        pedidos.append(prompt)
        with open(salida, "w", encoding="utf-8") as f:
            f.write("README.md: hacía falta documentar el endpoint\n")
        return 0, None
    monkeypatch.setattr(loop, "run_agente", agente)
    lane = SimpleNamespace(tmp=lambda s="": str(tmp_path / f"o-{s}"), agente_tarea="codex",
                           modelo_tarea="")
    texto = loop._explicar_fuera_de_zona(lane, "Login", "src/api", ["README.md"], 3)
    assert texto == "README.md: hacía falta documentar el endpoint"
    assert "README.md" in pedidos[0] and "No cambies nada" in pedidos[0]
