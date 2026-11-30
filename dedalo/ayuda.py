"""The user guide (dedalo/guia/GUIA*.md): read in the GUI and served by the MCP."""

import os
import re

CARPETA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guia")


def texto_guia(lengua="es"):
    nombre = "GUIA.es.md" if lengua == "es" else "GUIA.md"
    try:
        with open(os.path.join(CARPETA, nombre), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def secciones(texto):
    """[(number, title, text)] of the «## N. Title» sections."""
    partes = re.split(r"(?m)^(?=## \d+\. )", texto)
    salida = []
    for parte in partes[1:]:
        m = re.match(r"## (\d+)\. (.+)\n", parte)
        if m:
            salida.append((int(m.group(1)), m.group(2).strip(), parte.strip()))
    return salida


def seccion(tema="", lengua="es"):
    """The guide's index (no topic), one section (number or words of its
    title) or a short note when nothing matches."""
    texto = texto_guia(lengua)
    lista = secciones(texto)
    if not str(tema).strip():
        cabeza = texto.split("\n## ", 1)[0].strip()
        return cabeza + "\n\n" + "\n".join(f"{n}. {t}" for n, t, _ in lista)
    tema = str(tema).strip().lower()
    for n, _titulo, cuerpo in lista:
        if tema == str(n):
            return cuerpo
    en_titulo = [(x[1].lower().find(tema), x[2]) for x in lista if tema in x[1].lower()]
    if en_titulo:
        return min(en_titulo)[1]  # the title where the words come first
    palabras = set(re.findall(r"\w{4,}", tema))
    mejor = max(lista, key=lambda x: len(palabras & set(re.findall(r"\w{4,}", x[2].lower()))),
                default=None)
    if mejor and palabras & set(re.findall(r"\w{4,}", mejor[2].lower())):
        return mejor[2]
    return ("No hay una sección sobre eso. Secciones: "
            + ", ".join(f"{n}. {t}" for n, t, _ in lista))
