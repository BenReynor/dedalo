"""loop.py is split in modules that call the engine through dedalo._motor:
every name they use must exist in dedalo.loop (a lint autofix that drops an
«unused» import there would break the engine only at run time)."""

import os
import re

import dedalo.loop as motor

MODULOS = ("loop_carriles", "loop_plan_vivo", "loop_entorno", "loop_ejecutor")


def test_cada_nombre_del_motor_existe():
    carpeta = os.path.dirname(motor.__file__)
    faltan = []
    for modulo in MODULOS:
        with open(os.path.join(carpeta, modulo + ".py"), encoding="utf-8") as f:
            texto = f.read()
        faltan += [f"{modulo}: {n}" for n in sorted(set(re.findall(r"_m\.([A-Za-z_]\w*)", texto)))
                   if not hasattr(motor, n)]
    assert not faltan, faltan


def test_los_nombres_movidos_siguen_en_loop():
    for nombre in ("ejecutar_tarea", "EstadoTarea", "_bucle_paralelo", "apartar_propuestas",
                   "preparar_copia", "preparar_aislamiento", "_ciclo_pr", "_pausas_antes_de_tarea"):
        assert hasattr(motor, nombre), nombre
