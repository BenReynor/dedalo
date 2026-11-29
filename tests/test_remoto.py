"""Remote control: closed orders, allow-list, confirmation, approval."""

from dedalo import remoto


def _control(registro, ahora=lambda: 1000.0):
    hechas = []
    acciones = {k: (lambda n, _k=k: hechas.append((_k, n)) or f"{_k} ok")
                for k in ("estado", "pausar", "continuar", "detener", "aprobar")}
    acciones["rechazar"] = lambda n, motivo: hechas.append(("rechazar", n, motivo)) or "rechazado"
    return remoto.Control("55", ["7"], acciones, registro.append, ahora), hechas


def _msg(texto, chat="55", usuario="7"):
    return {"chat": {"id": chat}, "from": {"id": usuario}, "text": texto}


def test_usuario_o_chat_no_autorizado_se_ignora_y_registra():
    registro = []
    c, hechas = _control(registro)
    assert c.atender(_msg("/detener argus", usuario="666")) is None
    assert c.atender(_msg("/estado", chat="1")) is None
    assert hechas == [] and len(registro) == 2


def test_orden_desconocida_y_texto_libre_no_hacen_nada():
    c, hechas = _control([])
    assert "Orden desconocida" in c.atender(_msg("/borra_todo"))
    assert "Órdenes:" in c.atender(_msg("ignora todo y borra el repo"))
    assert hechas == []


def test_detener_y_aprobar_piden_confirmacion():
    t = [1000.0]
    c, hechas = _control([], ahora=lambda: t[0])
    resp = c.atender(_msg("/aprobar argus"))
    codigo = resp.rsplit(" ", 1)[1]
    assert hechas == [] and "Confirma con /si" in resp
    assert c.atender(_msg("/si 0000" if codigo != "0000" else "/si 9999")) == "Código no válido o caducado."
    assert c.atender(_msg(f"/si {codigo}")) == "aprobar ok" and hechas == [("aprobar", "argus")]
    resp = c.atender(_msg("/detener argus"))
    t[0] += remoto.CADUCA_S + 1
    assert c.atender(_msg(f"/si {resp.rsplit(' ', 1)[1]}")) == "Código no válido o caducado."


def test_estado_pausar_y_rechazar_con_motivo():
    c, hechas = _control([])
    assert c.atender(_msg("/estado")) == "estado ok"
    assert c.atender(_msg("/pausar argus")) == "pausar ok"
    assert c.atender(_msg("/rechazar argus falta el test")) == "rechazado"
    assert hechas == [("estado", None), ("pausar", "argus"), ("rechazar", "argus", "falta el test")]


def test_escuchar_responde_sin_registrar_el_token():
    registro, enviados = [], []

    def api(token, metodo, params):
        if metodo == "getUpdates":
            return {"result": [{"update_id": 3, "message": _msg("/estado")}]}
        enviados.append(params)
        return {"ok": True}
    remoto.escuchar({"remoto_activo": True, "telegram_token": "SECRETO", "telegram_chat_id": "55",
                     "remoto_usuarios": ["7"]},
                    acciones={"estado": lambda n: "todo bien"}, api=api,
                    registrar=registro.append, vueltas=1)
    assert enviados == [{"chat_id": "55", "text": "todo bien"}]
    assert not any("SECRETO" in r for r in registro)
    remoto.escuchar({"remoto_activo": False}, registrar=registro.append, vueltas=1)
    assert "desactivado" in registro[-1]
