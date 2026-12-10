# Manual de Dédalo

Dédalo pone a trabajar agentes de programación con IA (Claude Code, Codex,
opencode) en tu proyecto sin que estés delante, una tarea cada vez, y solo
guarda lo que pasa tus comprobaciones. Este manual es para usarlo a mano, sin
leer su código.

## Índice

1. [Qué es Dédalo: conceptos](#1-qué-es-dédalo-conceptos)
2. [Instalación y requisitos](#2-instalación-y-requisitos)
3. [La interfaz, panel por panel](#3-la-interfaz-panel-por-panel)
4. [Cómo escribir un buen plan.md](#4-cómo-escribir-un-buen-planmd)
5. [Gates y plantillas](#5-gates-y-plantillas)
6. [Lanzar, seguir, detener y retomar](#6-lanzar-seguir-detener-y-retomar)
7. [Agentes y modelos](#7-agentes-y-modelos)
8. [MCP: manejar Dédalo desde otro agente](#8-mcp-manejar-dédalo-desde-otro-agente)
9. [Notificaciones](#9-notificaciones)
10. [Problemas frecuentes](#10-problemas-frecuentes)
11. [Glosario](#11-glosario)

## 1. Qué es Dédalo: conceptos

Dédalo toma la siguiente tarea de tu `plan.md`, se la da a un agente,
comprueba el resultado con tu **gate**, pide a un segundo modelo que **revise**
el diff y solo hace commit si todo pasa. Después sigue con la siguiente.

- **Proyecto**: un repositorio git registrado en Dédalo.
- **Plan** (`plan.md`): la lista de tareas, agrupadas en fases.
- **Tarea**: una línea `- [ ] Título` con sus claves debajo. `[x]` hecha,
  `[B]` bloqueada, `[M]` solo la puede hacer una persona.
- **Criterio** (`criterio:`): lo que tiene que ser cierto cuando esté hecha.
- **Gate**: las comprobaciones que debe pasar cada cambio (tests, lint,
  compilación…), en `gate_checks/`.
- **Juez**: un modelo que comprueba que se cumple el criterio (`98_criterio`).
- **Revisor**: un modelo que lee el diff entero y responde PASS o FAIL.
- **Iteración**: una tarea trabajada (hasta dos intentos).
- **Run**: un lanzamiento del loop, desde que empieza hasta que se detiene.
- **Rama de tarea**: cada tarea trabaja en `dedalo/tareas/<run>/t<n>`; el run
  las reúne en `dedalo/<run>` y puede integrarlas en tu rama.
- **Lecciones** (`lecciones.md`): lo que salió mal antes, que recibe el agente.
- **Mapeo** (`mapeo.txt`): módulos, tests, rutas y comandos del proyecto.
- **Incidencias** (`incidencias.jsonl`): una línea por fallo, con su causa.
- **Métricas** (`metrics.jsonl`): coste, tokens y tiempo de cada llamada.
- **Contexto** (`CONTEXTO.md`): de qué trata el proyecto, escrito por ti.

## 2. Instalación y requisitos

- Python 3.10+ y git. Linux es la plataforma de referencia; macOS funciona;
  Windows es experimental (Git Bash solo hace falta para un `mapear.sh`
  propio).
- Al menos un agente CLI con sesión iniciada:
  - **Claude Code**: instálalo e inicia sesión con `claude` → `/login`.
  - **Codex**: `codex login`; en Linux su sandbox necesita bubblewrap.
  - **opencode**: `opencode auth login`.
- Instala Dédalo con `./install.sh`, o a mano desde su carpeta:
  `uv venv && uv pip install -e ".[mcp]"`, y ejecuta `python -m dedalo`. Hay
  versiones empaquetadas en la página de Releases.

## 3. La interfaz, panel por panel

![Vista del plan](capturas/es/plan.png)

La barra lateral izquierda lista tus proyectos (➕ añade uno) y las secciones
(`Ctrl+1` … `Ctrl+9`). **F1** abre este manual.

- **Plan**: tablero y editor de `plan.md`. Guardar escribe el archivo.
- **Lecciones**: editor de `lecciones.md`; «+ Nueva lección» añade una plantilla.
- **Incidencias**: tabla de fallos y bloqueos con su causa real.
- **Ejecutar**: opciones de lanzamiento y la cabina (abajo).
- **Logs**: `progreso.log` y la salida del gate en directo. «📄 Abrir el
  detalle de la última iteración» abre el texto completo del agente.
- **Mapa**: el **grafo de tareas**, en vivo: cada tarea es un nodo y cada `depende:` una flecha, así se ve qué ramas se juntan y qué corre a la vez (la tarea en curso late y su flecha fluye). Cada columna dice su fase o paso y cuántas lleva hechas; un plan sin dependencias se ve fase tras fase. Al pasar el cursor por una tarea: fase, estado, qué necesita, qué desbloquea, peso, agente y modelo que la hará (y el de los reintentos) y su criterio; un clic resalta su cadena. Rueda o −/+ para acercar, «Ajustar» para verlo entero, arrastrar para moverse. **Doble clic en una tarea** (aquí o en una tarjeta del Plan) abre el **editor de tarea**: estado (pendiente, para una persona, bloqueada, hecha), peso, agente + modelo, revisor + modelo, qué checks del gate corre y comando extra, de qué depende (no deja crear ciclos), zona y criterio, con un botón que añade «Lo no especificado NO es motivo de rechazo». Escribe solo las líneas de esa tarea en `plan.md`; si el loop corre, vale desde su siguiente tarea. `mapeo.txt` va en otra pestaña; Regenerar reconstruye el mapa.
- **Git**: historial de commits.
- **Métricas**: tareas por iteración, coste estimado, resultados del gate y del
  revisor; Exportar CSV.
- **Seguridad**: notificaciones al móvil (ver §9).
- **Ajustes** (⚙): tema, idioma y modo juego. El tema se aplica al momento.
  Los temas 🎮 de videojuego (Retro pixel, HUD cyberpunk, Anime, Fantasía RPG)
  cambian también la fuente (fuentes libres incluidas con Dédalo), la forma de
  los bordes, los iconos de las secciones y los colores del grafo de tareas.
- **Modo juego** (Ajustes, apagado por defecto): la pantalla habla como un
  juego (tarea → misión, gate → prueba, bloqueada → derrotada…) sin tocar
  plan.md, el motor ni el MCP, y cada proyecto gana logros guardados en local
  (primera misión, una fase sin fallos, fase y plan completados). Las
  secciones se ordenan como el menú de un juego y una pantalla nueva,
  **🏰 Aventura**, muestra el grafo de tareas bajo una barra con experiencia
  (avance del plan), energía (cuota, si se conoce), monedas (coste) y quién
  trabaja ahora; tus agentes aparecen como un personaje o un grupo. Pulsa una
  tarea para *equiparla*: agente, modelo y peso se escriben bajo la tarea en
  plan.md. `Ctrl+1…` siguen abriendo las mismas secciones.

![Vista de ejecución](capturas/es/run.png)

Campos de **Ejecutar**: hora límite (`HH:MM`), máximo de iteraciones (0 =
automático: tareas pendientes + 30 %), rama padre (donde empieza el run) y rama
de trabajo (donde se integra; igual a la padre para integrar al terminar),
agente y modelo de tarea, revisor y modelo, revisión dual, revisión manual,
presupuesto y coste por iteración. **Iniciar** lanza; **Detener** para limpio
(el trabajo a medias va a un stash con nombre). La cabina muestra el estado,
el avance por fases, la tarea e intento actuales, el recorrido Agente → Gate →
Revisor → Commit y una línea de tiempo.

## 4. Cómo escribir un buen plan.md

### Plan simple (lo recomendado para proyectos pequeños)

```markdown
# Plan

## FASE 1 — Base
- [ ] Crear el esqueleto del proyecto
  criterio: existen package.json y src/main.ts; `npm test` corre un test.
- [ ] Pantalla de login
  criterio: el formulario valida email y contraseña; tests de los dos
  errores. Lo no especificado NO es motivo de rechazo.
```

Las tareas se hacen en el orden del archivo. Reglas de una buena tarea:

- **Tamaño**: un cambio que un revisor pueda juzgar en un diff (horas, no días).
- **Un criterio comprobable** dice qué debe existir o pasar y cómo se prueba.
  Bueno: «`/login` devuelve 401 con una contraseña errónea; test en
  tests/test_auth.py». Malo: «el login funciona bien», «mejorar el código».
- Termina los criterios con «Lo no especificado NO es motivo de rechazo»: así
  el revisor no bloquea por casos que nunca pediste.
- Las primeras tareas deben crear lo que necesitan los checks del gate
  (`package.json`, `Cargo.toml`…); `instalar_proyecto` avisa si no lo hacen.
- `- [M] Tarea` es para una persona; el loop la salta y la lista al final.
- Una lista `### Verificación manual` dentro de una fase es lo que pruebas a mano.

### Plan avanzado (proyectos grandes; adóptalo poco a poco)

Todas las claves van sangradas bajo la tarea, como `criterio:`; se pueden
mezclar tareas simples y avanzadas. Un ejemplo grande con tres pisos:

```markdown
# Plan

## FASE 1 — Base
- [ ] Esqueleto del proyecto
  id: base
  peso: ligero
  criterio: existen package.json y src/main.ts; `npm test` corre un test.

## FASE 2 — Funciones | depende: FASE 1 | pausa
- [ ] API de login
  id: api
  agente: codex
  modelo: gpt-5
  gate: node
  criterio: POST /login devuelve 200/401; tests en tests/login.test.ts.
- [ ] Pantalla de login
  id: pantalla
  peso: normal
  criterio: el formulario valida email y contraseña; dos tests.

## FASE 3 — Juntas
- [ ] Recordar la sesión
  id: sesion
  depende: api, pantalla
  peso: pesado
  revisor: claude
  gate+: npm run e2e
  criterio: al recargar el usuario sigue dentro; test e2e. Lo no especificado
  NO es motivo de rechazo.
```

Pisos: `base` es el piso 0, `api` y `pantalla` el piso 1 (solo necesitan la
FASE 1) y `sesion` el piso 2 (espera a las dos). `python -m dedalo.plan check
plan.md`, el MCP `validar_plan`/`ensayo`/`grafo` y Mapa → Grafo de tareas los muestran
antes de pulsar Iniciar.

![Grafo de tareas](capturas/es/arbol.png)

Con algún `depende` en el plan, el loop elige la primera tarea **lista** por
piso; una tarea que espera a otra bloqueada queda anotada como en espera. Sin
`depende`, todo corre en el orden del archivo, como en el plan simple.

| Clave (bajo la tarea) | Qué hace | Por defecto | Ejemplo |
|---|---|---|---|
| `criterio:` | Lo que debe cumplirse para dar la tarea por hecha; lo comprueba el juez. | ninguno (entonces los tests/mapeo son el contrato) | `criterio: /login devuelve 401 con contraseña mala` |
| `id:` | Nombre que usan otras tareas en `depende:`. | el título en forma de slug | `id: api` |
| `depende:` | Empieza solo cuando estas tareas (o fases) están `[x]`. | ninguna: orden del archivo | `depende: api, pantalla` |
| `agente:` | CLI para esta tarea. | el agente del proyecto | `agente: codex` |
| `modelo:` | Modelo para esta tarea. | el modelo del agente | `modelo: anthropic/sonnet` |
| `modelo_escalado` (opción de lanzamiento) | Si el primer intento de una tarea falla, sus reintentos usan este modelo (mismo CLI de agente); la siguiente tarea vuelve al normal. | ninguno | `gpt-6.2-sol` |
| `peso:` | Tamaño de la tarea; el proyecto asigna a cada peso un agente/modelo (`pesos`). | el agente del proyecto | `peso: pesado` |
| `revisor:` / `modelo_revisor:` | Revisor para esta tarea. | el revisor del proyecto | `revisor: claude` |
| `gate:` | Corre solo estos checks (el juez corre siempre). | todos los checks | `gate: rust, i18n` |
| `gate+:` | Comando extra después de los checks. | ninguno | `gate+: npm run e2e` |
| `responsable:` | Usuario de GitHub que hace la tarea (trabajo en grupo). | nadie (libre) | `responsable: ana` |
| `issue:` | Issue de GitHub que cierra la tarea; se asigna al reservarla. | ninguna | `issue: 12` |
| `zona:` | Parte del repo en la que trabaja la tarea (modo paralelo): dos tareas de la misma zona nunca corren a la vez y los archivos fuera de ella se señalan. | ninguna | `zona: src/api` |

| En la cabecera de una fase (`## …`) | Qué hace | Ejemplo |
|---|---|---|
| `\| depende: FASE 1` | Toda la fase espera a esa fase. | `## FASE 2 — API \| depende: FASE 1` |
| `\| pausa` | Para al terminar la fase para que la pruebes; `continuar_fase` sigue. | `## FASE 2 \| pausa` |
| `\| gate: …` / `\| gate+: …` | Selección de gate para todas las tareas de la fase. | `## FASE 3 \| gate+: npm run e2e` |

| Marca | Qué significa |
|---|---|
| `- [ ]` / `- [x]` / `- [B]` | pendiente / hecha / bloqueada (con una lección) |
| `- [M]` | para una persona: el loop la salta y la lista al final |
| `- [PARAR] texto` | para aquí; pasa a `- [PARADO]` y el siguiente lanzamiento sigue |
| `### Verificación manual` | lista de lo que probar a mano en esa fase (se muestra en la pausa) |

Opciones de lanzamiento que cambian cómo corren las tareas (panel Ejecutar o
`configurar_lanzamiento`): `respaldo` (cadena de respaldo cuando un agente se queda sin
cuota), `reanudar_tras_cuota` (esperar la cuota y seguir), `revision_cruzada` (el revisor
es de otra empresa), `pesos` (qué significa cada peso), `pausa_por_fase`,
`propuestas_con_aprobacion`, `trabajo_aislado` y `aislar`.

## 5. Gates y plantillas

El gate es el conjunto de checks de `.dedalo/scripts/gate_checks/`
(`NN_nombre.py` o `.sh`), que se ejecutan por orden de número; cada cambio debe
pasarlos todos. Las plantillas añaden checks por tecnología: node, python,
rust, go, tauri, web, java, kotlin, csharp, cpp, dart, php, ruby, swift,
shell, generic y la opcional **e2e** (`E2E_CMD`, o Playwright si está
configurado). `98_criterio` es el juez.

- **Correrlo a mano**: `.dedalo/estado/gate` (el mismo gate que corre el
  loop); `--solo 03` corre uno. `bash .dedalo/scripts/gate.sh` delega en él.
- **Un check propio**: añade `gate_checks/50_mio.py` con
  `def run(env): ...; return 0` (usa `env.ok/env.fail/env.aviso`).
- El primer run te pide **confiar** en el gate (ejecuta código del repo); lo
  vuelve a pedir si los checks cambian.

## 6. Lanzar, seguir, detener y retomar

- **Iniciar** corre primero el gate de baseline; si falla, se muestra el
  motivo (qué check) y no empieza nada.
- Cada tarea: agente → gate → juez → revisor → commit → marca `[x]`. Dos
  intentos fallidos la marcan `[B]`; su trabajo se guarda en
  `dedalo/bloqueadas/…`.
- **Revisión manual**: el loop para antes de cada commit; aprueba o rechaza en
  la GUI (o con `resolver_revision`). Un **riesgo alto** del revisor también
  espera tu aprobación.
- **Detener** deja el repo limpio. **Relanzar** continúa el run interrumpido
  en vez de repetir tareas.
- **Cuota**: con «reanudar tras la cuota» espera al reseteo; con una cadena de
  respaldo sigue al momento con el siguiente agente.
- **Costes**: una estimación (intentos × coste por iteración) salvo que el CLI
  informe de tokens; pon un presupuesto antes de dejarlo solo.
- **Cambios por delta** (Plan → «Δ Cambios…», `python -m dedalo.cambios`, MCP `cambios`):
  para un proyecto que ya existe. `ESPEC.md` guarda la especificación viva, un
  `### Requisito: <nombre>` por requisito. Un cambio es `cambios/<id>/cambio.md` con el por
  qué, lo que AÑADE, MODIFICA (el texto nuevo entero) y ELIMINA, y sus tareas; nunca hay que
  documentar la app entera primero. *Validar* comprueba los nombres contra `ESPEC.md`;
  *Aplicar* añade sus tareas como una fase `## CAMBIO <id> — … | cambio: <id>` (sus agentes
  reciben el delta en el prompt); cuando están todas hechas, el run fusiona el delta en
  `ESPEC.md` y mueve el cambio a `cambios/archivo/`.
- **Escenarios de prueba ocultos** (Ejecutar → «🔒 Escenarios de prueba ocultos…», modo
  experto): scripts de aceptación que escribes tú (`*.sh`/`*.py`, salida 0 = pasa) en
  `.dedalo/escenarios/` de tu carpeta. Los agentes nunca los ven (no están en el repo, la
  copia, el prompt ni el mapa; es una ruta protegida; no existen en el sandbox aislado) y el
  gate solo les dice cuántos fallaron, así que no pueden ajustar el código a ellos.
  `# tarea: login` en las primeras líneas lo ata a una tarea (su `id:` o palabras de su
  título), `# fase: FASE 2` a una fase, y uno sin etiqueta es la aceptación del proyecto
  entero y corre en el gate final. En el baseline no corre ninguno. La salida completa queda
  en `.dedalo/estado/escenarios_ultimo.log`, para ti. Escríbelos tú: si los escribe un
  agente, dejan de estar ocultos para los agentes.
- **Sin pantalla** (servidores, CI): `dedalo run <proyecto|carpeta>` corre el loop en la
  terminal con los ajustes de lanzamiento del proyecto (`--agente`, `--revisor`,
  `--iteraciones`, `--hasta ""`, `--max-agentes` y `--confiar-gate` los cambian) y sale con
  el código del motor; `dedalo estado` muestra las tareas y las últimas líneas del log, y
  `dedalo gate` corre el gate. El binario descargado acepta las mismas órdenes. Ejemplo de
  paso de GitHub Actions (el CLI del agente debe estar instalado y con sesión, por ejemplo
  con una clave de API en un secreto):

  ```yaml
  - run: pip install "dedalo @ git+https://github.com/BenReynor/dedalo@v3.0.0" && dedalo run . --agente claude --revisor codex --hasta "" --confiar-gate
    env:
      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
      OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
  ```
- **Trabajo en grupo sobre GitHub** (opcional): en el repo solo viajan `plan.md`, `lecciones.md` y `CONTEXTO.md`; los gates, el estado, los logs y las cuentas siguen en tu `.dedalo/` local. Ejecuta una vez `python -m dedalo.grupo preparar` en tu clon: las lecciones se fusionan sumando las dos partes y `plan.md` se fusiona tarea a tarea (no se pierde ninguna tarea y un `[x]` gana a una tarea sin tocar). **Quién hace qué**: `responsable: ana` bajo una tarea se la da a un usuario de GitHub; con tu usuario en Ejecutar → «Usuario de GitHub», Dédalo salta las tareas de otros y, antes de empezar una libre, hace pull, escribe `responsable:` contigo, hace commit y push a `main` (si el push se rechaza, otro llegó antes y vuelve a mirar). Con `issue: 12` también asigna esa issue en GitHub (`gh`). Una tarea solo empieza cuando sus dependencias están hechas en `main`, las haya hecho quien las haya hecho. Este modo hace push de las reservas, así que solo se activa desde la GUI. **Modo PR** (Ejecutar, solo GUI): cuando una tarea pasa el gate en tu PC, su rama se sube y se abre un pull request con `gh`; si el repo tiene CI, Dédalo lo espera antes de marcar la tarea hecha. Un CI en rojo vuelve al agente como feedback para otro intento; un CI que no termina bloquea la tarea y deja el PR abierto.
- **Agentes en paralelo** (⚠ experimental; Ejecutar → «Agentes a la vez», `max_agentes`): las tareas listas de un plan con grafo corren a la vez, cada una en su copia. Logs da un color a cada carril, la cabina muestra «N carriles activos» y la lista de tareas añade piso, depende de y carril. `zona: src/api` no junta tareas de una misma zona y marca los archivos fuera de ella en el registro de cambios (`registro_cambios`).
- **Modo aislado** (`aislar`, casilla «Aislar agentes y gate» en Ejecutar): agentes y gate corren en un sandbox (bubblewrap en Linux, Podman/Docker con una imagen) que solo ve la copia del repo, con la red cerrada salvo el proveedor del modelo y los registros de paquetes. Ver [SEGURIDAD.md](SEGURIDAD.md).
- **Tu carpeta queda libre** (`trabajo_aislado`, activado en proyectos nuevos): el loop trabaja en su propia copia en `~/.cache/dedalo/copias/` (un git worktree fuera de tu repo, así los linters y tests que corras en tu carpeta no la ven, que toma prestados `node_modules`, `.venv` y `target` de tu carpeta), así que puedes abrir, probar y editar tu carpeta mientras corre. Al terminar integra en tu rama de trabajo; si tu carpeta tiene cambios sin commitear, deja el trabajo en `dedalo/<run>` para `integrar_run`.
- **Deshacer un run**: `deshacer_run` (MCP) enseña qué se quita y luego mueve
  la rama atrás, guardando todo en una rama de respaldo.

## 7. Agentes y modelos

- Elige el agente de tarea y el revisor en Ejecutar. La «revisión cruzada»
  coge un revisor de otra empresa (Claude ↔ Codex).
- Los **pesos** traducen `peso:` a agente/modelo por proyecto (`pesos`).
- **Cadena de respaldo** (`respaldo`): si el agente de tarea se queda sin
  cuota, el run sigue con el siguiente, al que se le dice dónde está el
  trabajo a medias del anterior.
- Los agentes no reciben variables con pinta de secreto y no pueden cambiar el
  CI ni los scripts de Dédalo; el contenido del repo se trata como datos, no
  como órdenes (ver [SEGURIDAD.md](SEGURIDAD.md)).

### Cuando cambia un CLI de agente

`estado_agentes` (e `instalar_proyecto`) muestran la versión de cada CLI. Si una
versión nueva deja de entenderse (no se detecta la cuota, «sin veredicto», sin
tokens), compara su mensaje nuevo con los grabados en
`tests/fixtures/agentes/`: añade la salida nueva ahí, ajusta el patrón en
`dedalo/loop_agentes.py` (cuota, sesión) o `dedalo/codex_cli.py` (eventos de
Codex) y corre `pytest tests/test_contrato_agentes.py`.

## 8. MCP: manejar Dédalo desde otro agente

Dédalo también es un servidor MCP (instala el extra `mcp`: `pip install -e
".[mcp]"`). Regístralo en tu cliente con la **ruta absoluta** del Python del
venv de Dédalo, por ejemplo en Claude Code:
`claude mcp add dedalo -- /ruta/a/dedalo/.venv/bin/python -m dedalo.mcp_server`
(los ejemplos de opencode y Claude Desktop están en el README). Flujo con
pocos tokens: `resumen_proyecto` → `validar_plan` → `configurar_lanzamiento` →
`iniciar_loop` → `esperar_evento` → `cola_log` solo si hace falta.
`instalar_skills` copia cuatro skills cortas con esta guía. Pide al cliente
que te explique Dédalo y leerá la guía con `guia`; en un proyecto que ya
existe puede proponer cambios por delta con `cambios`. Todas las
herramientas están en [MCP.md](MCP.md).

## 9. Notificaciones

Seguridad → Notificaciones: Telegram (token del bot + chat id), Discord (URL
del webhook) o WhatsApp. Elige los eventos (inicio, tarea bloqueada, el plan
creció, fin, cuota, error) y pulsa Probar. Los tokens se guardan con permisos
solo de tu usuario y nunca se escriben en los logs.

### Control remoto (Telegram)

Desactivado por defecto. En Seguridad → Notificaciones → Telegram marca
«Control remoto» y escribe los ids de usuario de Telegram que pueden dar
órdenes. Desde ese chat: `/estado [proyecto]`, `/pausar <proyecto>` (para al
terminar la tarea actual), `/continuar <proyecto>`, `/detener <proyecto>`,
`/aprobar <proyecto>`, `/rechazar <proyecto> [motivo]`. Detener y aprobar
piden `/si <código>`. Cualquier otro chat, usuario o texto se ignora; un
mensaje nunca llega a un agente. Funciona con la app abierta, o solo con
`python -m dedalo.remoto`. El control por Discord está previsto.

## 10. Problemas frecuentes

| Problema | Causa | Solución |
|---|---|---|
| «baseline falló» | Un check está en rojo antes de empezar | `estado_loop` → `baseline.checks`, o Logs; corre `.dedalo/estado/gate --solo <n>` y arréglalo. Un proyecto nuevo tolera los checks en rojo hasta que pasan una vez. |
| Tareas repetidas tras un corte | Versión antigua de Dédalo | Las versiones actuales retoman el run interrumpido (`RETOMANDO desde …`). |
| Cuota agotada | Límite del proveedor | Activa «reanudar tras la cuota» o una cadena de respaldo; las esperas crecen si sigue sin cuota. |
| El gate pasa a mano y falla en el loop | Otro PATH o checks `.py` | Usa `.dedalo/estado/gate`; Dédalo reutiliza el PATH del último baseline en verde. |
| Conflicto de git al integrar | Tu rama avanzó mientras tanto | El run queda en `dedalo/<run>`; `integrar_run` avisa si no puede avanzar sin fusionar; fusiónalo a mano. |
| Agente no instalado o sin sesión | Falta el CLI o cerró sesión | Inicia sesión (§2); el loop se detiene en vez de bloquear tareas. |
| Muerto por falta de memoria | Compilaciones pesadas | Con poca RAM Dédalo limita solo las compilaciones de Rust (`CARGO_BUILD_JOBS` ≈ 1 por cada 3 GB; el valor que pongas tú manda). El MCP lo relanza una vez con compilación ligera; cierra programas pesados. |
| El revisor rechaza casos extremos | Criterio demasiado abierto | Añade «Lo no especificado NO es motivo de rechazo» o deja una `pista_tarea`. |
| Atajos en Wayland / Windows | Límites de la plataforma | Los atajos `Ctrl+N` necesitan la ventana enfocada; Windows es parcial. |
| Una tarea nunca empieza («ESPERANDO: «x» espera a «y» (bloqueada o manual)») | Depende de una tarea bloqueada o `[M]` | Arregla o desbloquea `y` (`pista_tarea` y vuelve a ponerla en `- [ ]`), o quita la dependencia. |
| «RESPALDO: … sin cuota; sigue con …» | Entró la cadena de respaldo | Es normal: el siguiente agente sigue con el trabajo a medias. Revisa `respaldo` si no lo esperabas. |
| «ABORTADO: plan inválido: ciclo de dependencias: a → b → a» | Dos tareas se esperan entre sí | Quita un `depende`; `python -m dedalo.plan check plan.md` muestra el ciclo completo. |
| El loop se congeló de noche | El equipo se suspendió | Mientras corre, Dédalo impide la suspensión (`systemd-inhibit`, `caffeinate` o Windows); la pantalla sí se apaga. `DEDALO_DESPIERTO=0` lo desactiva. Si cierras la tapa, el portátil se suspende igual. |
| «poco espacio en disco» | Quedan menos de 2 GB libres | Se comprueba antes del baseline y de cada tarea, para no perder trabajo. El aviso nombra las cachés de compilación grandes (p. ej. `target/debug/incremental`) que puedes borrar. `DEDALO_MIN_DISCO_GB` cambia el mínimo (0 lo desactiva). |
| Una tarea bloqueada vuelve a `- [ ]` sola («REINTENTO: …») | Se bloqueó en este run | Al acabar las pendientes, cada tarea bloqueada en el run se reintenta **una vez**, con el motivo del bloqueo y la rama de su trabajo como pista. No se reintenta si tocó archivos protegidos. `REINTENTAR_BLOQUEADAS=0` lo desactiva. |
| «AVISO: … pide «workflow», que el agente no puede cambiar» | El criterio pide un archivo protegido (`.github/workflows/`, scripts de Dédalo o tu lista `protegidos`) | Esa tarea no puede pasar: hazla a mano, quítalo del criterio o márcala `[M]`. `validar_plan` muestra estos avisos antes de lanzar. |

## 11. Glosario

- **Baseline**: el gate que se corre antes de la primera tarea.
- **Bloqueada** `[B]`: una tarea que falló dos veces; su trabajo se guarda.
- **Cadena de respaldo**: agentes que se prueban en orden si uno se queda sin cuota.
- **Criterio**: la condición de aceptación de una tarea.
- **Gate**: las comprobaciones del proyecto.
- **Juez**: el modelo que verifica el criterio.
- **Peso**: ligero / normal / pesado, traducido a agente/modelo.
- **Piloto**: un agente que maneja Dédalo por MCP.
- **Piso**: la profundidad de una tarea en el grafo de dependencias.
- **Revisor**: el modelo que revisa el diff.
- **Run**: un lanzamiento del loop.
