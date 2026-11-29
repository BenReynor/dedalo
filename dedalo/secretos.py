"""Notification tokens in the system keyring (Secret Service, Keychain,
Windows Credential Manager) instead of proyectos.json.

proyectos.json keeps only the marker «keyring:» for each stored secret. When
no keyring is usable (headless box, no backend) the value stays in the file,
which is user-only (0600), exactly as before.
"""

SERVICIO = "dedalo"
CLAVES = ("telegram_token", "whatsapp_token", "discord_webhook_url")
MARCA = "keyring:"


def _llavero():
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        return None
    try:
        if isinstance(keyring.get_keyring(), fail.Keyring):
            return None
    except Exception:  # noqa: BLE001 - a broken backend means «no keyring»
        return None
    return keyring


def guardar(config, llavero=None):
    """Copy of `config` with each secret moved to the keyring (marker left)."""
    llavero = llavero if llavero is not None else _llavero()
    salida = dict(config or {})
    if not llavero:
        return salida
    for clave in CLAVES:
        valor = salida.get(clave)
        if isinstance(valor, str) and valor and valor != MARCA:
            try:
                llavero.set_password(SERVICIO, clave, valor)
            except Exception:  # noqa: BLE001 - keep it in the 0600 file then
                continue
            salida[clave] = MARCA
        elif valor == "":
            try:
                llavero.delete_password(SERVICIO, clave)
            except Exception:  # noqa: BLE001 - nothing stored
                pass
    return salida


def leer(config, llavero=None):
    """Copy of `config` with the markers replaced by the keyring values."""
    llavero = llavero if llavero is not None else _llavero()
    salida = dict(config or {})
    for clave in CLAVES:
        if salida.get(clave) == MARCA:
            valor = ""
            if llavero:
                try:
                    valor = llavero.get_password(SERVICIO, clave) or ""
                except Exception:  # noqa: BLE001
                    valor = ""
            salida[clave] = valor
    return salida


def hay_texto_plano(config):
    """True when a secret is still written as plain text in the config."""
    return any(isinstance((config or {}).get(c), str) and config[c] and config[c] != MARCA
               for c in CLAVES)
