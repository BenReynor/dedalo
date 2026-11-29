"""Gate (node): package.json válido."""
import json
import os

HERRAMIENTA = "[node]"


def run(env):
    ruta = os.path.join(env.proyecto, "package.json")
    if not os.path.isfile(ruta):
        # A new project creates it in its first task: until then this is a
        # warning, like the other templates without their manifest.
        env.aviso(f"{HERRAMIENTA} sin package.json todavía, se omite (una de las "
                  "primeras tareas debe crearlo)")
        return 0
    try:
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        env.fail(f"{HERRAMIENTA} package.json inválido: {e}")
        return 1
    if not isinstance(datos, dict) or not datos.get("name"):
        env.fail(f"{HERRAMIENTA} package.json sin campo 'name'")
        return 1
    env.ok(f"{HERRAMIENTA} package.json válido")
    return 0
