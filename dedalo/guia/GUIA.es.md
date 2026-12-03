# Guía: de una idea a un proyecto hecho con Dédalo

Esta guía es para leerla de principio a fin la primera vez. El manual (F1) es la
referencia de cada botón y cada clave; aquí se explica **cómo trabajar**.

## 1. La idea en una frase

Dédalo no confía en que la IA diga «listo». Tú escribes **qué** quieres y
**cómo se comprueba**; los agentes lo hacen tarea a tarea, y solo se guarda
(commit) lo que pasa los tests, el juez y el revisor. Es la misma idea que hoy
se llama *desarrollo guiado por especificación* (spec-driven development): la
especificación, no el prompt, dirige el trabajo, y también define cuándo está
terminado.

## 2. Antes del plan: escribe qué quieres (5 minutos)

Abre `CONTEXTO.md` y escribe, en pocas líneas:

- **Para quién y para qué** es el proyecto.
- **Qué NO es** (lo que no quieres que haga).
- **Tecnología** si ya la sabes (Python, Tauri, web…).
- **Reglas** que siempre deben cumplirse («los textos en español», «sin
  dependencias de pago»).

Los agentes leen este archivo en cada tarea. Mantenlo corto: lo que se pueda
comprobar con un test va mejor a un check del gate que a este texto.

## 3. Aclara las dudas antes de empezar

Los mejores resultados salen cuando las dudas se resuelven **antes** de que el
agente escriba código. Pídele a tu agente (por el MCP o en una sesión normal)
que lea tu idea y te haga preguntas: qué pasa si el usuario se equivoca, qué
datos se guardan, qué pantalla va primero. Apunta las respuestas en
`CONTEXTO.md` o en los criterios.

## 4. El plan: tareas pequeñas con su comprobación

Empieza con el **plan simple**:

```markdown
## FASE 1 — Base
- [ ] Crear el esqueleto del proyecto
  criterio: existen package.json y src/main.ts; `npm test` corre un test.
- [ ] Pantalla de login
  criterio: el formulario valida email y contraseña; tests de los dos errores.
  Lo no especificado NO es motivo de rechazo.
```

Reglas que funcionan:

- **Una tarea = un cambio que se revisa de un vistazo** (horas, no días).
- **El criterio dice qué debe existir y cómo se comprueba.** Bueno: «`/login`
  devuelve 401 con contraseña mala; test en tests/test_auth.py». Malo: «que el
  login funcione bien».
- **Termina los criterios con «Lo no especificado NO es motivo de rechazo»**,
  para que el revisor no bloquee por casos que nunca pediste.
- **Las primeras tareas crean lo que el gate necesita** (package.json,
  Cargo.toml, la carpeta de tests).
- **Divide en fases** y pon `| pausa` en las que quieras probar a mano.

**¿El proyecto ya existe?** No hace falta documentarlo entero: escribe en
`ESPEC.md` solo los requisitos que vas a tocar y pide el cambio como un
**delta** (Plan → «Δ Cambios…»): qué se añade, qué se modifica y qué se
elimina, con sus tareas. Al terminar, el delta se fusiona solo en `ESPEC.md`.

Cuando el proyecto crece, pasa poco a poco al **plan avanzado**:

- `depende: a, b`: la tarea espera a esas otras. **Sin `depende:` todo va en
  orden, una tarea detrás de otra**; con él, las tareas que no dependen entre
  sí pueden ir **a la vez** (varios agentes) y las ramas se juntan donde una
  tarea necesita dos.
- `peso: ligero | normal | pesado`: su dificultad. En el lanzamiento, `pesos`
  dice qué agente y modelo hace cada peso (por ejemplo ligero → un modelo
  barato, pesado → el más fuerte): las fáciles gastan menos y las difíciles
  empiezan con el modelo bueno.
- `agente:`, `modelo:`, `revisor:`, `gate:`, `zona:`: para una tarea concreta.

No hace falta escribirlo a mano: **doble clic en una tarea** (en el grafo del
Mapa o en una tarjeta del Plan) abre su editor. Mira el resultado en
**Mapa → Grafo de tareas** y compruébalo con `python -m dedalo.plan check plan.md`.

## 5. El gate: lo que decide si algo está hecho

El gate son los tests y el lint del proyecto, más el juez que lee tu criterio.
Al instalar un proyecto, Dédalo pone plantillas según la tecnología. Lo
importante:

- La primera vez te pide **confiar en el gate** (ejecuta código del repo).
- Puedes correrlo a mano: `.dedalo/estado/gate` (o `--solo 03` para un check).
- **Si algo debe cumplirse siempre, conviértelo en un check**: es más fiable
  que pedírselo al agente con palabras.
- **Escenarios ocultos**: pruebas tuyas que el agente no ve (`.dedalo/escenarios/`,
  con `# tarea:` o `# fase:`). Como solo sabe cuántas fallaron, no puede hacer
  trampa ajustando el código a los tests: tiene que cumplir de verdad.

## 6. Lanzar y dejarlo trabajar

1. Elige el agente (claude, codex u opencode) y el revisor. Mejor si el revisor
   es de **otra empresa** que el agente (revisión cruzada).
2. Pon una hora límite o un presupuesto si quieres.
3. Pulsa **Iniciar**. La primera vez corre el gate vacío (baseline) para saber
   de dónde parte.

Mientras corre puedes seguir usando tu carpeta: el loop trabaja en su propia
copia.

**Si se acaba la cuota**, en Ejecutar eliges qué pasa:

- **«Esperar la cuota y seguir solo»**: duerme hasta la hora de reinicio del
  proveedor y continúa.
- **«Si se acaba, seguir con: [agente]»**: sigue al momento con otro agente
  (por ejemplo, de Codex a Claude), que recibe el trabajo a medias.
- Sin ninguna de las dos, se para y lo relanzas tú.

Si una tarea se resiste, `modelo_escalado` hace que sus reintentos usen un
modelo más fuerte.

## 7. Revisar lo que hizo

- **Ejecutar** muestra la tarea actual y el resultado de cada paso.
- **Mapa → Grafo de tareas** enseña el avance en vivo: la tarea en curso late,
  las flechas recorridas se ponen en verde y, al pasar el cursor, ves su fase,
  qué necesita, qué desbloquea y qué agente y modelo la hará.
- **Logs** tiene el detalle; **Incidencias**, por qué falló algo.
- Cada tarea es **un commit en su rama**: revísalo como revisarías el trabajo
  de un compañero.
- Al terminar una fase con pausa, **pruébala a mano** antes de seguir.

## 8. Cuando algo sale mal

| Ves | Qué hacer |
|---|---|
| Tarea `[B]` bloqueada | Lee su lección en `lecciones.md`; divide la tarea o aclara el criterio, deja una pista (`pista_tarea`) y vuelve a ponerla en `- [ ]`. |
| «baseline falló» | Un check ya estaba en rojo antes de empezar: arréglalo o córrelo con `--solo` para ver por qué. |
| El revisor rechaza detalles | Añade «Lo no especificado NO es motivo de rechazo» (el editor de tarea tiene un botón) o concreta el criterio. |
| Una tarea difícil falla con el modelo normal | Ponle `peso: pesado` o un `modelo:` más fuerte, o activa `modelo_escalado`. |
| Se repiten errores | Conviértelo en un check del gate; las lecciones ayudan, los checks obligan. |

## 9. Hábitos que dan buenos proyectos

- **Verificar es el trabajo**: generar código ya es fácil; lo valioso es saber
  que está bien. Invierte en criterios y tests.
- **Contexto fresco en cada tarea**: Dédalo empieza cada tarea con el plan, las
  lecciones y el mapa, no con una conversación larga. Por eso las tareas
  pequeñas salen mejor.
- **El plan es un documento vivo**: añade, divide o reordena tareas cuando
  aprendas algo; Dédalo respeta lo que cambies.
- **Empieza simple**: plan simple, un agente, revisión cruzada. El modo experto
  (Ajustes) trae paralelo, aislamiento y trabajo en grupo para cuando los
  necesites.

## 10. Usar Dédalo desde otro agente (MCP)

Si trabajas con Claude Code u otro cliente MCP, puede manejar Dédalo por ti:
`resumen_proyecto` para ver el estado, `validar_plan` y `ensayo` antes de
lanzar, `iniciar_loop`, `esperar_evento` mientras corre y `continuar_fase`
tras una pausa. Pídele «explícame la guía de Dédalo» y la leerá con la
herramienta `guia`.
