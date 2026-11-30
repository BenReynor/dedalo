"""The docs keep up with the code: MCP tools, their parameters, counts,
modules in the README structure and internal links."""

import asyncio
import inspect
import os
import re

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _leer(rel):
    with open(os.path.join(RAIZ, rel), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def herramientas():
    pytest.importorskip("mcp")
    from dedalo import mcp_server as m

    async def _ver():
        return [t.name for t in await m.servidor().list_tools()]
    return m, asyncio.run(_ver())


def test_cada_herramienta_tiene_su_fila_con_sus_parametros(herramientas):
    m, nombres = herramientas
    filas = {linea.split("|")[1].strip().strip("`"): linea for linea in _leer("docs/MCP.md").splitlines()
             if linea.startswith("| `")}
    problemas = []
    for nombre in nombres:
        fila = filas.get(nombre)
        if not fila:
            problemas.append(f"{nombre}: sin fila en docs/MCP.md")
            continue
        for p in inspect.signature(getattr(m, nombre)).parameters:
            if f"`{p}`" not in fila and f"`{p}=" not in fila:
                problemas.append(f"{nombre}: falta el parámetro {p}")
    assert not problemas, problemas


def test_las_cuentas_de_herramientas_son_las_reales(herramientas):
    _m, nombres = herramientas
    for doc in ("docs/MCP.md", "docs/FICHA_TECNICA.md", "llms.txt"):
        cuentas = {int(n) for n in re.findall(r"(\d+) tools", _leer(doc))}
        assert cuentas == {len(nombres)}, (doc, cuentas, len(nombres))


@pytest.mark.parametrize("readme", ["README.md", "README.es.md"])
def test_el_readme_nombra_todas_las_herramientas(herramientas, readme):
    _m, nombres = herramientas
    texto = _leer(readme)
    assert [n for n in nombres if f"`{n}`" not in texto] == []


@pytest.mark.parametrize("readme", ["README.md", "README.es.md"])
def test_la_estructura_del_readme_tiene_todos_los_modulos(readme):
    texto = _leer(readme)
    modulos = [f for f in os.listdir(os.path.join(RAIZ, "dedalo"))
               if f.endswith(".py") and (not f.startswith("_") or f == "__main__.py")]
    assert [f for f in sorted(modulos) if f not in texto] == []


def test_los_enlaces_internos_existen():
    rotos = []
    for doc in ("README.md", "README.es.md", "docs/MANUAL.md", "docs/MANUAL.es.md", "docs/MCP.md",
                "dedalo/guia/GUIA.md", "dedalo/guia/GUIA.es.md", "CONTRIBUTING.md",
                "CONTRIBUTING.es.md", "llms.txt"):
        base = os.path.dirname(doc)
        for destino in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", _leer(doc)):
            if not destino.startswith(("http", "mailto")) and not os.path.exists(
                    os.path.join(RAIZ, os.path.normpath(os.path.join(base, destino)))):
                rotos.append(f"{doc} → {destino}")
    assert not rotos, rotos
