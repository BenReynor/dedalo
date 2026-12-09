"""Tests for `dedalo.loop_launch`, focused on the environment allowlist.

The engine (and, through it, the gate and the agent CLIs) must only receive the
allowlisted variables, so an agent cannot read unrelated secrets the user has
exported in their shell.
"""

from dedalo import loop_launch as ll


def _conf(**extra):
    conf = {
        "iteraciones": 1, "agente_cli": "auto", "revisor_cli": "auto",
        "agente": "", "revisor": "", "dual": True, "voz": False,
        "costo_max": 0, "revision_manual": False, "fichas": False,
    }
    conf.update(extra)
    return conf


def test_filtrar_entorno_deja_pasar_lo_permitido():
    env = {
        "PATH": "/usr/bin", "HOME": "/home/x", "LANG": "es_ES.UTF-8",
        "LC_ALL": "C", "TERM": "xterm-256color", "SSH_AUTH_SOCK": "/tmp/s",
        "GITHUB_TOKEN": "t", "DEDALO_IDIOMA": "es", "CLI_OPENCODE": "/bin/oc",
        "OPENCODE_AGENT_TAREA": "build", "CODEX_HOME": "/c", "CLAUDE_FLAGS": "-x",
        "MODELO_JUEZ": "opencode/x",
    }
    out = ll.filtrar_entorno(env)
    assert out == env


def test_filtrar_entorno_tira_secretos_ajenos():
    env = {
        "PATH": "/usr/bin",
        "AWS_SECRET_ACCESS_KEY": "s3cr3t",
        "DATABASE_URL": "postgres://u:p@h/db",
        "STRIPE_SECRET_KEY": "sk_live_xxx",
        "MY_RANDOM_TOKEN": "t",
    }
    assert ll.filtrar_entorno(env) == {"PATH": "/usr/bin"}


def test_entorno_extra_permite_ampliar():
    env = {"PATH": "/usr/bin", "DATABASE_URL": "postgres://x",
           "KUBECONFIG": "/k", "DEDALO_ENTORNO_EXTRA": "DATABASE_URL,KUBECONFIG"}
    out = ll.filtrar_entorno(env)
    assert out["DATABASE_URL"] == "postgres://x"
    assert out["KUBECONFIG"] == "/k"


def test_construir_entorno_filtra_y_conserva_el_contrato(monkeypatch):
    monkeypatch.setattr(ll.modelos, "ruta_binario", lambda clave: "")
    base = {"PATH": "/usr/bin", "SECRET_XYZ": "leak", "DEDALO_X": "1"}
    env = ll.construir_entorno(_conf(iteraciones=3), {}, [], base)
    assert env["MAX_ITER"] == "3"
    assert env["AGENTES_PREFERIDOS"] == ""
    assert env["DEDALO_X"] == "1"
    assert env["PATH"] == "/usr/bin"
    assert "SECRET_XYZ" not in env


def test_preparar_exporta_identidad_y_filtra(monkeypatch):
    monkeypatch.setattr(ll.modelos, "agentes_operativos", lambda: [])
    monkeypatch.setattr(ll.modelos, "ruta_binario", lambda clave: "")
    plan = ll.preparar(_conf(), {}, {"PATH": "/usr/bin", "SECRET": "x"},
                       frozen=True, nombre="p1", origen="mcp")
    assert plan["env"]["DEDALO_PROYECTO_NOMBRE"] == "p1"
    assert plan["env"]["DEDALO_ORIGEN"] == "mcp"
    assert "SECRET" not in plan["env"]
    # Frozen (packaged) → no PYTHONPATH injected; argv uses the exe entrypoint.
    assert "PYTHONPATH" not in plan["env"]
    assert plan["argv"][0] == "--dedalo-loop"


def test_preparar_reemplaza_un_pythonpath_viejo(monkeypatch):
    """A stale checkout exported by the parent must not shadow this one.

    Without this, the engine started with cwd=<project> imports whatever
    `dedalo` the inherited PYTHONPATH exposes: an old copy runs the loop.
    """
    monkeypatch.setattr(ll.modelos, "agentes_operativos", lambda: [])
    monkeypatch.setattr(ll.modelos, "ruta_binario", lambda clave: "")
    plan = ll.preparar(_conf(), {},
                       {"PATH": "/usr/bin",
                        "PYTHONPATH": "/otro/checkout/viejo"},
                       frozen=False)
    assert plan["env"]["PYTHONPATH"] == ll.raiz_codigo()


def test_entorno_python_quita_la_variable_si_es_frozen():
    env = {"PYTHONPATH": "/viejo"}
    ll.entorno_python(env, frozen=True)
    assert "PYTHONPATH" not in env


def test_el_directorio_de_configuracion_llega_a_los_hijos():
    """Child processes (gate, engine) must see the isolated config dir too."""
    out = ll.filtrar_entorno({"PATH": "/usr/bin", "DEDALO_CONFIG_DIR": "/tmp/cfg"})
    assert out["DEDALO_CONFIG_DIR"] == "/tmp/cfg"


def test_modelo_para_claude_y_opencode():
    from dedalo.loop_launch import _modelo_para
    assert _modelo_para("claude", "anthropic/haiku") == "anthropic/haiku"
    assert _modelo_para("claude", "opencode/big-pickle") == ""
    assert _modelo_para("opencode", "opencode/big-pickle") == "opencode/big-pickle"
    assert _modelo_para("codex", "openai/gpt-5") == "gpt-5"


def test_entorno_juez_sustituye_claude_flags_por_lectura():
    from dedalo.loop_launch import entorno_juez
    env = entorno_juez({"CLAUDE_FLAGS": "--permission-mode acceptEdits"}, "haiku")
    assert "acceptEdits" not in env["CLAUDE_FLAGS"]
    assert "--disallowedTools" in env["CLAUDE_FLAGS"]
    assert env["CLAUDE_FLAGS"].endswith("--model haiku")


def test_preparar_informa_el_modelo_de_claude(monkeypatch):
    """The plan shown to the user carries the claude model, not ''."""
    from dedalo import loop_launch
    monkeypatch.setattr(loop_launch.modelos, "agentes_operativos",
                        lambda *a, **k: ["claude"])
    conf = {"agente_cli": "claude", "revisor_cli": "claude",
            "agente": "anthropic/haiku", "revisor": "anthropic/sonnet"}
    plan = loop_launch.preparar(conf, {"activo": False, "modelo": ""})
    assert plan["modelo_tarea"] == plan["env"]["MODELO_TAREA"] == "anthropic/haiku"
    assert plan["modelo_revisor"] == "anthropic/sonnet"


def test_trabajos_de_compilacion_segun_la_ram():
    from dedalo import loop_launch
    assert loop_launch.trabajos_compilacion(6.5, 8) == 2
    assert loop_launch.trabajos_compilacion(2.0, 4) == 1
    assert loop_launch.trabajos_compilacion(32, 8) == 0      # enough RAM: cargo's default
    assert loop_launch.trabajos_compilacion(None, 8) == 0
    assert loop_launch.trabajos_compilacion(6.5, 1) == 0
    texto = "MemTotal:        6854376 kB\nMemFree: 1 kB\n"
    assert round(loop_launch.memoria_total_gb(lambda: texto), 1) == 6.5
    assert loop_launch.memoria_total_gb(lambda: "nada") is None


def test_el_entorno_limita_cargo_sin_pisar_lo_del_usuario(monkeypatch):
    from dedalo import loop_launch
    monkeypatch.setattr(loop_launch, "memoria_total_gb", lambda leer=None: 6.5)
    monkeypatch.setattr(loop_launch.os, "cpu_count", lambda: 8)
    env = loop_launch.construir_entorno({}, {}, [], {"PATH": "/usr/bin"}, False)
    assert env["CARGO_BUILD_JOBS"] == "2"
    env = loop_launch.construir_entorno({}, {}, [], {"PATH": "/usr/bin", "CARGO_BUILD_JOBS": "4"},
                                        False)
    assert env["CARGO_BUILD_JOBS"] == "4"
