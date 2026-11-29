"""Notification tokens in the keyring (fake backend), with the file fallback."""

import json

from dedalo import configuracion, proyectos, secretos


class Llavero:
    def __init__(self):
        self.datos = {}

    def set_password(self, servicio, clave, valor):
        self.datos[(servicio, clave)] = valor

    def get_password(self, servicio, clave):
        return self.datos.get((servicio, clave))

    def delete_password(self, servicio, clave):
        self.datos.pop((servicio, clave), None)


def test_guardar_y_leer_con_llavero():
    ll = Llavero()
    guardada = secretos.guardar({"telegram_token": "123:abc", "telegram_chat_id": "9"}, ll)
    assert guardada == {"telegram_token": secretos.MARCA, "telegram_chat_id": "9"}
    assert ll.get_password("dedalo", "telegram_token") == "123:abc"
    assert secretos.leer(guardada, ll)["telegram_token"] == "123:abc"
    secretos.guardar({"telegram_token": ""}, ll)  # emptied in the GUI → removed
    assert ll.get_password("dedalo", "telegram_token") is None


def test_sin_llavero_se_queda_en_el_archivo(monkeypatch):
    monkeypatch.setattr(secretos, "_llavero", lambda: None)
    config = {"discord_webhook_url": "https://discord.com/api/webhooks/x"}
    assert secretos.guardar(config) == config


def test_proyectos_json_nunca_guarda_el_token_en_claro(monkeypatch):
    ll = Llavero()
    monkeypatch.setattr(secretos, "_llavero", lambda: ll)
    proyectos.guardar({}, webhooks={"telegram_token": "123:secreto", "telegram_chat_id": "9"})
    texto = open(configuracion.REGISTRO, encoding="utf-8").read()
    assert "123:secreto" not in texto and secretos.MARCA in texto
    assert proyectos.leer_webhooks()["telegram_token"] == "123:secreto"


def test_tokens_antiguos_en_claro_se_mueven_al_llavero(monkeypatch):
    with open(configuracion.REGISTRO, "w", encoding="utf-8") as f:
        json.dump({"proyectos": {}, "webhooks": {"whatsapp_token": "viejo"}}, f)
    ll = Llavero()
    monkeypatch.setattr(secretos, "_llavero", lambda: ll)
    assert proyectos.leer_webhooks()["whatsapp_token"] == "viejo"
    assert "viejo" not in open(configuracion.REGISTRO, encoding="utf-8").read()
    assert ll.get_password("dedalo", "whatsapp_token") == "viejo"
