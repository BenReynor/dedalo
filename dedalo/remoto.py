"""Remote control of Dédalo from Telegram (off by default).

A closed list of orders, never free text: a chat message never reaches an
agent. Only messages from the configured chat AND from user ids in the
allow-list are obeyed; anything else is ignored and logged. «detener» and
«aprobar» ask for a confirmation code. Telegram is polled (getUpdates), so no
port is opened. Tokens never appear in logs.

Run it with `python -m dedalo.remoto` (or from the GUI when enabled).
Settings (Security → Notifications, in proyectos.json «webhooks»):
`telegram_token`, `telegram_chat_id`, `remoto_activo` (bool) and
`remoto_usuarios` (list of Telegram user ids).
"""

import json
import random
import time
import urllib.parse
import urllib.request

ORDENES = ("estado", "pausar", "continuar", "detener", "aprobar", "rechazar", "si", "ayuda")
CONFIRMAR = ("detener", "aprobar")
CADUCA_S = 120
AYUDA = ("Órdenes: /estado [proyecto], /pausar <proyecto>, /continuar <proyecto>, "
         "/detener <proyecto>, /aprobar <proyecto>, /rechazar <proyecto> [motivo]. "
         "Detener y aprobar piden confirmación con /si <código>.")


def _api(token, metodo, params, timeout=40):
    url = f"https://api.telegram.org/bot{token}/{metodo}"
    datos = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=datos), timeout=timeout) as r:  # noqa: S310
        return json.loads(r.read().decode("utf-8"))


class Control:
    """Parses and runs the closed list of orders. `acciones` holds callables
    estado(nombre|None), pausar(n), continuar(n), detener(n), aprobar(n),
    rechazar(n, motivo) returning a short text; `registrar(texto)` logs."""

    def __init__(self, chat_id, usuarios, acciones, registrar=print, ahora=time.time):
        self.chat_id = str(chat_id)
        self.usuarios = {str(u) for u in usuarios or ()}
        self.acciones = acciones
        self.registrar = registrar
        self.ahora = ahora
        self.pendientes = {}  # código -> (orden, proyecto, caduca)

    def atender(self, mensaje):
        """Reply text for a Telegram message dict, or None to stay silent."""
        chat = str((mensaje.get("chat") or {}).get("id", ""))
        usuario = str((mensaje.get("from") or {}).get("id", ""))
        texto = (mensaje.get("text") or "").strip()
        if chat != self.chat_id or usuario not in self.usuarios:
            self.registrar(f"remoto: mensaje ignorado (chat {chat}, usuario {usuario})")
            return None
        if not texto.startswith("/"):
            return AYUDA
        partes = texto[1:].split(maxsplit=2)
        orden = partes[0].split("@", 1)[0].lower() if partes else ""
        if orden not in ORDENES:
            self.registrar(f"remoto: orden desconocida «{orden[:20]}» de {usuario}")
            return "Orden desconocida. " + AYUDA
        if orden == "ayuda":
            return AYUDA
        if orden == "si":
            return self._confirmar(partes[1] if len(partes) > 1 else "")
        proyecto = partes[1] if len(partes) > 1 else None
        if orden != "estado" and not proyecto:
            return f"Falta el proyecto: /{orden} <proyecto>"
        if orden in CONFIRMAR:
            codigo = f"{random.randint(0, 9999):04d}"
            self.pendientes[codigo] = (orden, proyecto, self.ahora() + CADUCA_S)
            return f"¿Seguro que quieres {orden} «{proyecto}»? Confirma con /si {codigo}"
        self.registrar(f"remoto: {orden} {proyecto or ''} por {usuario}")
        if orden == "rechazar":
            return self.acciones["rechazar"](proyecto, partes[2] if len(partes) > 2 else "")
        return self.acciones[orden](proyecto)

    def _confirmar(self, codigo):
        orden, proyecto, caduca = self.pendientes.pop(codigo.strip(), (None, None, 0))
        if not orden or self.ahora() > caduca:
            return "Código no válido o caducado."
        self.registrar(f"remoto: {orden} {proyecto} confirmado")
        return self.acciones[orden](proyecto)


def acciones_mcp():
    """The orders, done through the same functions as the MCP server."""
    from . import mcp_server as m

    def _corto(texto, n=600):
        return texto if len(texto) <= n else texto[:n] + "…"

    def estado(nombre):
        if nombre:
            return _corto(m.resumen_proyecto(nombre))
        return _corto("\n".join(m.resumen_proyecto(p["nombre"]).splitlines()[0]
                                for p in json.loads(m.listar_proyectos())))

    def pausar(nombre):
        from . import rutas
        ruta = m._ruta_de(nombre)
        with open(rutas.estado(ruta, "pausa_remota"), "w", encoding="utf-8") as f:
            f.write("pausa pedida desde el móvil")
        return f"{nombre}: parará al terminar la tarea actual."

    return {
        "estado": estado,
        "pausar": pausar,
        "continuar": lambda n: _corto(m.iniciar_loop(n)),
        "detener": lambda n: _corto(m.detener_loop(n)),
        "aprobar": lambda n: _corto(m.resolver_revision(n, "APPROVE")),
        "rechazar": lambda n, motivo: _corto(m.resolver_revision(n, "REJECT", motivo)),
    }


def escuchar(config, acciones=None, api=_api, registrar=print, vueltas=None):
    """Polls Telegram and answers orders until stopped (or `vueltas` polls)."""
    if not config.get("remoto_activo") or not config.get("telegram_token"):
        registrar("remoto: desactivado (remoto_activo o telegram_token sin poner)")
        return
    token = config["telegram_token"]
    control = Control(config.get("telegram_chat_id", ""), config.get("remoto_usuarios", []),
                      acciones or acciones_mcp(), registrar)
    desde = 0
    while vueltas is None or vueltas > 0:
        if vueltas is not None:
            vueltas -= 1
        try:
            datos = api(token, "getUpdates", {"offset": desde, "timeout": 30})
        except Exception as e:  # noqa: BLE001 - offline: try again later, never log the token
            registrar(f"remoto: sin conexión ({type(e).__name__})")
            time.sleep(10)
            continue
        for upd in datos.get("result", []):
            desde = max(desde, int(upd.get("update_id", 0)) + 1)
            respuesta = control.atender(upd.get("message") or {})
            if respuesta:
                try:
                    api(token, "sendMessage", {"chat_id": control.chat_id, "text": respuesta})
                except Exception as e:  # noqa: BLE001
                    registrar(f"remoto: no se pudo responder ({type(e).__name__})")


def main():
    from .proyectos import leer_webhooks
    escuchar(leer_webhooks())


if __name__ == "__main__":
    main()
