"""Optional isolated mode («Aislar agentes y gate», option `aislar`).

The task agent and the gate (with its judge) run inside a sandbox:
bubblewrap on Linux, or a Podman/Docker container from an image the user
configures (it must contain the agent CLIs). Inside there is only:

- the repo copy the task works on (read-write) and the system (read-only);
- a home of its own per project (~/.cache/dedalo/aislado/<project>/home)
  with a COPY of the agent's login files; only the credential files go back
  to the real home afterwards (never settings or hooks, a way out);
- the toolchains the gate needs, read-only (~/.cargo, ~/.rustup, uv, nvm…);
- no network at all except a proxy run by Dédalo over a unix socket that
  only lets through the model provider's hosts and a configurable list
  (package registries). Everything else is refused and logged.
"""

import hashlib
import json
import os
import re
import shutil
import socket
import sys
import threading

HERRAMIENTAS = ("bwrap", "podman", "docker")

# Hosts each agent CLI needs to reach its provider.
RED_PROVEEDOR = {
    "claude": ("api.anthropic.com", "statsig.anthropic.com", "console.anthropic.com",
               "claude.ai", "*.claude.ai"),
    "codex": ("api.openai.com", "chatgpt.com", "*.chatgpt.com", "auth.openai.com"),
    "opencode": ("api.anthropic.com", "api.openai.com", "openrouter.ai", "opencode.ai",
                 "*.opencode.ai", "models.dev", "generativelanguage.googleapis.com"),
}
# Default extra list (editable): package registries.
RED_PAQUETES = ("registry.npmjs.org", "pypi.org", "files.pythonhosted.org", "crates.io",
                "static.crates.io", "index.crates.io", "proxy.golang.org", "sum.golang.org",
                "github.com", "codeload.github.com", "objects.githubusercontent.com")

# Login files copied into the isolated home; the ones marked True go back.
CREDENCIALES = {
    "claude": ((".claude/.credentials.json", True), (".claude.json", False)),
    "codex": ((".codex/auth.json", True), (".codex/config.toml", False)),
    "opencode": ((".local/share/opencode/auth.json", True),
                 (".config/opencode/opencode.json", False)),
}
# Toolchains the gate may need, read-only, when they exist.
HERRAMIENTAS_HOME = (".cargo", ".rustup", ".local/bin", ".local/share/uv", ".nvm", ".bun",
                     ".deno", "go", ".pyenv", ".npm-global", ".volta")
PUERTO_PUENTE = 18080


def detectar(plataforma=None, which=shutil.which, preferida=""):
    """Sandbox tool to use: the preferred one if installed, else bwrap (Linux),
    podman, docker; "" when none is available."""
    plataforma = plataforma or sys.platform
    if not hasattr(socket, "AF_UNIX") and plataforma == sys.platform:
        return ""  # the network proxy needs unix sockets
    orden = [preferida] if preferida else []
    orden += [h for h in HERRAMIENTAS if h not in orden]
    for h in orden:
        if h == "bwrap" and not plataforma.startswith("linux"):
            continue
        if h in HERRAMIENTAS and which(h):
            return h
    return ""


def run_aislado(ruta_log):
    """True when the latest run in progreso.log runs isolated."""
    try:
        with open(ruta_log, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 400_000))
            texto = f.read().decode("utf-8", "replace")
    except OSError:
        return False
    corte = texto.rfind("== DEDALO INICIADO")
    previo = texto.rfind("AISLADO: agentes y gate en")
    return previo >= 0 and (corte < 0 or abs(previo - corte) < 4000)


def motivo_sin_aislamiento(conf, which=shutil.which):
    """Why the isolated mode cannot run with this launch config ("" = it can)."""
    if not hasattr(socket, "AF_UNIX"):
        return "esta versión de Python no tiene sockets unix (Windows): el aislamiento no está disponible"
    herramienta = detectar(which=which, preferida=conf.get("aislar_herramienta", ""))
    if not herramienta:
        return "no hay bubblewrap, Podman ni Docker instalados"
    if herramienta in ("podman", "docker") and not conf.get("aislar_imagen"):
        return f"{herramienta} necesita una imagen con los agentes (aislar_imagen)"
    return ""


def lista_red(agentes, extra=None):
    """Allowed hosts: the agents' providers plus `extra` (default: registries)."""
    hosts = []
    for agente in agentes:
        hosts += RED_PROVEEDOR.get(agente, ())
    hosts += list(RED_PAQUETES if extra is None else extra)
    return sorted({h.strip().lower() for h in hosts if h and h.strip()})


def permitido(host, lista):
    """True when `host` is in `lista` (exact, or `*.dominio` for subdomains)."""
    host = (host or "").strip().lower().rstrip(".")
    if not host or not re.fullmatch(r"[a-z0-9.-]+", host):
        return False
    for h in lista:
        if h.startswith("*."):
            if host.endswith(h[1:]):
                return True
        elif host == h:
            return True
    return False


# ---------- network proxy (host side) ----------

class ProxyRed:
    """HTTP CONNECT proxy on a unix socket: the only way out of the sandbox."""

    def __init__(self, carpeta, lista, registrar=None, conectar=socket.create_connection):
        self.carpeta = carpeta
        self.lista = list(lista)
        self.registrar = registrar or (lambda texto: None)
        self.conectar = conectar
        self.ruta = os.path.join(carpeta, "red.sock")
        self.bloqueados = []
        self._srv = None

    def iniciar(self):
        os.makedirs(self.carpeta, exist_ok=True)
        if os.path.exists(self.ruta):
            os.remove(self.ruta)
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(self.ruta)
        os.chmod(self.ruta, 0o600)
        self._srv.listen(64)
        threading.Thread(target=self._aceptar, daemon=True).start()
        with open(os.path.join(self.carpeta, "puente.py"), "w", encoding="utf-8") as f:
            f.write(PUENTE)
        return self.ruta

    def parar(self):
        if self._srv:
            try:
                self._srv.close()
            except OSError:
                pass
            self._srv = None

    def _aceptar(self):
        while self._srv:
            try:
                cliente, _ = self._srv.accept()
            except OSError:
                return
            threading.Thread(target=self._atender, args=(cliente,), daemon=True).start()

    def _atender(self, cliente):
        try:
            cabecera = b""
            while b"\r\n\r\n" not in cabecera and len(cabecera) < 8192:
                trozo = cliente.recv(4096)
                if not trozo:
                    return
                cabecera += trozo
            linea = cabecera.split(b"\r\n", 1)[0].decode("latin-1")
            m = re.fullmatch(r"CONNECT ([^\s:]+):(\d+) HTTP/1\.[01]", linea)
            if not m or int(m.group(2)) not in (443, 80) or not permitido(m.group(1), self.lista):
                destino = m.group(1) if m else linea[:80]
                self.bloqueados.append(destino)
                self.registrar(f"RED BLOQUEADA en el modo aislado: {destino}")
                cliente.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                return
            remoto = self.conectar((m.group(1), int(m.group(2))), timeout=20)
            cliente.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            resto = cabecera.split(b"\r\n\r\n", 1)[1]
            if resto:
                remoto.sendall(resto)
            _tuberia(cliente, remoto)
        except OSError:
            pass
        finally:
            try:
                cliente.close()
            except OSError:
                pass


def _tuberia(a, b):
    def copiar(origen, destino):
        try:
            while True:
                datos = origen.recv(65536)
                if not datos:
                    break
                destino.sendall(datos)
        except OSError:
            pass
        finally:
            for s in (origen, destino):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
    hilo = threading.Thread(target=copiar, args=(b, a), daemon=True)
    hilo.start()
    copiar(a, b)
    hilo.join(timeout=60)
    b.close()


# Runs INSIDE the sandbox: 127.0.0.1:PORT -> the proxy's unix socket.
PUENTE = r'''
import os, socket, sys, threading
RUTA, PUERTO = sys.argv[1], int(sys.argv[2])
def tubo(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
            b.sendall(d)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
def atender(c):
    u = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        u.connect(RUTA)
    except OSError:
        c.close()
        return
    threading.Thread(target=tubo, args=(u, c), daemon=True).start()
    tubo(c, u)
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", PUERTO))
s.listen(64)
open(os.path.join(os.path.dirname(RUTA), "puente.listo"), "w").close()
while True:
    c, _ = s.accept()
    threading.Thread(target=atender, args=(c,), daemon=True).start()
'''


# ---------- isolated home ----------

def dir_aislado(original):
    real = os.path.realpath(original)
    marca = hashlib.sha1(real.encode("utf-8")).hexdigest()[:10]
    base = os.environ.get("DEDALO_AISLADO_DIR") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"),
        "dedalo", "aislado")
    return os.path.join(base, f"{os.path.basename(real) or 'proyecto'}-{marca}")


def preparar_home(home_aislado, agentes, home_real=None):
    """Copies the agents' login files into the isolated home (refreshed each run)."""
    home_real = home_real or os.path.expanduser("~")
    for agente in agentes:
        for relativa, _vuelve in CREDENCIALES.get(agente, ()):
            origen = os.path.join(home_real, relativa)
            if os.path.isfile(origen):
                destino = os.path.join(home_aislado, relativa)
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                shutil.copy2(origen, destino)
                os.chmod(destino, 0o600)


def devolver_credenciales(home_aislado, agentes, home_real=None):
    """Copies back ONLY credential files that changed (a refreshed login) and
    still are valid JSON; settings, hooks and MCP configs never go back."""
    home_real = home_real or os.path.expanduser("~")
    devueltas = []
    for agente in agentes:
        for relativa, vuelve in CREDENCIALES.get(agente, ()):
            if not vuelve:
                continue
            nueva = os.path.join(home_aislado, relativa)
            real = os.path.join(home_real, relativa)
            try:
                with open(nueva, encoding="utf-8") as f:
                    contenido = f.read()
                json.loads(contenido)
                with open(real, encoding="utf-8") as f:
                    if f.read() == contenido:
                        continue
            except (OSError, ValueError):
                continue
            with open(real + ".dedalo-tmp", "w", encoding="utf-8") as f:
                f.write(contenido)
            os.chmod(real + ".dedalo-tmp", 0o600)
            os.replace(real + ".dedalo-tmp", real)
            devueltas.append(relativa)
    return devueltas


def _saltos(binario):
    """The binary path and every symlink hop down to the real file."""
    saltos, actual = [], os.path.abspath(binario)
    for _ in range(20):
        saltos.append(actual)
        if not os.path.islink(actual):
            break
        destino = os.readlink(actual)
        actual = os.path.normpath(os.path.join(os.path.dirname(actual), destino))
    saltos.append(os.path.realpath(binario))
    return saltos


def montajes_solo_lectura(binarios=(), home_real=None, existe=os.path.exists):
    """Read-only paths the sandbox needs: toolchains under the home and the
    install prefix of each agent binary and of Python (every symlink hop,
    e.g. uv's `cpython-3.12-…` link, and the prefix with its lib/)."""
    home_real = home_real or os.path.expanduser("~")
    rutas = [os.path.join(home_real, r) for r in HERRAMIENTAS_HOME]
    sistema = ("/usr/", "/bin/", "/sbin/", "/lib", "/etc/")
    for binario in binarios:
        if not binario:
            continue
        for salto in _saltos(binario):
            if salto.startswith(sistema):
                continue
            if salto.startswith(home_real + os.sep):
                partes = os.path.relpath(salto, home_real).split(os.sep)
                profundidad = 3 if partes[0] == ".local" else 1
                rutas.append(os.path.join(home_real, *partes[:min(profundidad, len(partes) - 1)]))
                continue
            carpeta = os.path.dirname(salto)
            # .../prefix/bin/tool -> mount the prefix (lib/, share/ live there),
            # unless the prefix holds the home: then only the bin dir.
            prefijo = os.path.dirname(carpeta)
            if os.path.basename(carpeta) == "bin" and \
                    not (home_real + os.sep).startswith(prefijo.rstrip(os.sep) + os.sep):
                rutas.append(prefijo)
            else:
                rutas.append(carpeta)
    vistas, salida = set(), []
    for r in rutas:
        contiene_home = (home_real + os.sep).startswith(r.rstrip(os.sep) + os.sep)
        if r not in vistas and existe(r) and not contiene_home:
            vistas.add(r)
            salida.append(r)
    return salida


# ---------- command construction ----------

def entorno_aislado(env, home_aislado, dir_red):
    """Environment inside the sandbox: its own home, caches there, the proxy."""
    proxy = f"http://127.0.0.1:{PUERTO_PUENTE}"
    nuevo = dict(env)
    nuevo.update({
        "HOME": home_aislado, "XDG_CACHE_HOME": os.path.join(home_aislado, ".cache"),
        "XDG_CONFIG_HOME": os.path.join(home_aislado, ".config"),
        "XDG_DATA_HOME": os.path.join(home_aislado, ".local", "share"),
        "CARGO_HOME": os.path.join(home_aislado, ".cargo-aislado"),
        "UV_CACHE_DIR": os.path.join(home_aislado, ".cache", "uv"),
        "npm_config_cache": os.path.join(home_aislado, ".npm"),
        "HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "https_proxy": proxy, "http_proxy": proxy,
        "ALL_PROXY": proxy, "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1",
        "DEDALO_AISLADO": "1",
    })
    if env.get("CARGO_HOME") is None and os.path.isdir(os.path.expanduser("~/.cargo/bin")):
        nuevo["PATH"] = os.path.expanduser("~/.cargo/bin") + os.pathsep + env.get("PATH", "")
    return nuevo


def _con_puente(cmd, dir_red, python="python3"):
    """`cmd` preceded by the proxy bridge, started in the background."""
    puente = os.path.join(dir_red, "puente.py")
    sock = os.path.join(dir_red, "red.sock")
    guion = (f'{python} {_q(puente)} {_q(sock)} {PUERTO_PUENTE} & '
             'for i in 1 2 3 4 5 6 7 8 9 10; do '
             f'[ -e {_q(os.path.join(dir_red, "puente.listo"))} ] && break; sleep 0.2; done; '
             'exec "$@"')
    return ["sh", "-c", guion, "dedalo-aislado", *cmd]


def _q(texto):
    import shlex
    return shlex.quote(str(texto))


def comando_bwrap(cmd, cwd, copia, home_aislado, dir_red, solo_lectura=(), escritura=()):
    """bubblewrap argv: system read-only, the copy and the isolated home
    writable, the rest of the home absent, network namespace without links."""
    argv = ["bwrap", "--die-with-parent", "--unshare-all", "--new-session",
            "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc"]
    for enlace in ("/bin", "/sbin", "/lib", "/lib64", "/lib32"):
        if os.path.islink(enlace):
            argv += ["--symlink", os.readlink(enlace), enlace]
        elif os.path.isdir(enlace):
            argv += ["--ro-bind", enlace, enlace]
    argv += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run"]
    home_real = os.path.expanduser("~")
    dentro = [r for r in solo_lectura if r.startswith(home_real + os.sep)]
    for ruta in solo_lectura:
        if ruta not in dentro:
            argv += ["--ro-bind", ruta, ruta]
    # The home is emptied AFTER the outside mounts, so none can show it again.
    argv += ["--tmpfs", home_real]
    for ruta in dentro:
        argv += ["--ro-bind", ruta, ruta]
    argv += ["--bind", home_aislado, home_aislado, "--bind", copia, copia,
             "--bind", dir_red, dir_red]
    for ruta in escritura:
        argv += ["--bind", ruta, ruta]
    argv += ["--chdir", cwd or copia, "--"]
    return argv + _con_puente(cmd, dir_red)


def comando_contenedor(herramienta, imagen, cmd, cwd, copia, home_aislado, dir_red, env,
                       escritura=(), lectura=()):
    """podman/docker argv: --network none, the copy and the isolated home
    mounted at the same paths; the agent CLIs must be in `imagen`."""
    argv = [herramienta, "run", "--rm", "-i", "--network", "none",
            "-v", f"{copia}:{copia}", "-v", f"{home_aislado}:{home_aislado}",
            "-v", f"{dir_red}:{dir_red}", "-w", cwd or copia]
    for ruta in escritura:
        argv += ["-v", f"{ruta}:{ruta}"]
    for ruta in lectura:
        argv += ["-v", f"{ruta}:{ruta}:ro"]
    if herramienta == "podman":
        argv += ["--userns=keep-id"]
    elif hasattr(os, "getuid"):
        argv += ["--user", f"{os.getuid()}:{os.getgid()}"]
    for clave in sorted(env):
        if clave.startswith(("HTTP", "HTTPS", "ALL_PROXY", "NO_PROXY", "http", "https", "no_proxy",
                             "XDG_", "CARGO_HOME", "UV_CACHE_DIR", "npm_config_cache",
                             "DEDALO_", "CRITERIO", "MODELO_", "AGENTE_", "CLI_", "GATE_",
                             "OPENCODE_", "CODEX_", "CLAUDE_", "ANTHROPIC_", "OPENAI_")) \
                or clave == "HOME":
            argv += ["-e", f"{clave}={env[clave]}"]
    return argv + [imagen] + _con_puente(cmd, dir_red)


class Aislamiento:
    """Wraps the agent's and the gate's commands for one run."""

    def __init__(self, herramienta, original, copia, agentes, red_extra=None, imagen="",
                 registrar=None, binarios=(), directorios=()):
        self.herramienta = herramienta
        self.copia = copia
        self.agentes = [a for a in agentes if a]
        self.imagen = imagen
        base = dir_aislado(original)
        self.home = os.path.join(base, "home")
        # Unix socket paths are limited to ~108 bytes: a short private dir.
        import tempfile
        corta = os.environ.get("XDG_RUNTIME_DIR")
        self.dir_red = tempfile.mkdtemp(prefix="dedalo-red-",
                                        dir=corta if corta and os.path.isdir(corta) else None)
        self.lista = lista_red(self.agentes, red_extra)
        self.proxy = ProxyRed(self.dir_red, self.lista, registrar)
        self.solo_lectura = montajes_solo_lectura(binarios)
        # Exact dirs the gate reads (Dédalo's code, the user's dependencies…).
        for d in directorios:
            if d and os.path.isdir(d) and d not in self.solo_lectura and \
                    not os.path.realpath(d).startswith(os.path.realpath(copia) + os.sep):
                self.solo_lectura.append(os.path.realpath(d))

    def iniciar(self):
        os.makedirs(self.home, exist_ok=True)
        preparar_home(self.home, self.agentes)
        self.proxy.iniciar()

    def terminar(self):
        self.proxy.parar()
        shutil.rmtree(self.dir_red, ignore_errors=True)
        return devolver_credenciales(self.home, self.agentes)

    def envolver(self, cmd, env, cwd=None, escritura=(), lectura=()):
        """(argv, env) to run `cmd` isolated. `lectura`: extra read-only dirs
        for this command only (the gate's hidden scenarios, never the agent's)."""
        env2 = entorno_aislado(env, self.home, self.dir_red)
        extra = [d for d in lectura if d and os.path.isdir(d)]
        if self.herramienta == "bwrap":
            return comando_bwrap(cmd, cwd, self.copia, self.home, self.dir_red,
                                 [*self.solo_lectura, *extra], escritura), env2
        return comando_contenedor(self.herramienta, self.imagen, cmd, cwd, self.copia,
                                  self.home, self.dir_red, env2, escritura,
                                  lectura=extra), env2
