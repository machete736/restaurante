# Skills del proyecto Restaurante

Skills de Claude Code instaladas a nivel de proyecto (`.claude/skills/`).
Claude las activa solo cuando la tarea coincide con su descripción, o puedes
invocarlas a mano con `/<nombre>`.

## Flujo recomendado para una funcionalidad nueva

1. `/spec-driven-development` — escribir la especificación (qué y por qué).
2. `/planning-and-task-breakdown` — partirla en tareas pequeñas y verificables.
3. `/incremental-implementation` + `/test-driven-development` — implementar tarea a tarea, con tests.
4. `/code-review-and-quality` o `/ponytail-review` — revisar antes de dar por cerrado.

## Índice

| Skill | Origen | Cuándo usarla |
|---|---|---|
| `graphify` | Graphify-Labs/graphify | Mapear el código como grafo. `/graphify .` para construirlo; luego `graphify query "..."`. |
| `ponytail` | DietrichGebert/ponytail | Modo "mínimo código que resuelve todo". Niveles: `lite`, `full`, `ultra`, `off`. |
| `ponytail-review` | ponytail | Revisión de un cambio: bugs, seguridad, tests, qué sobra. |
| `ponytail-audit` | ponytail | Auditoría de todo el repo buscando código innecesario. |
| `ponytail-debt` | ponytail | Registro de deuda técnica. |
| `ponytail-gain` | ponytail | Cuánto código/tokens se ahorró. |
| `ponytail-help` | ponytail | Ayuda de los comandos ponytail. |
| `prompt-master` | nidhinjs/prompt-master | Escribir o mejorar un prompt para otra IA. |
| `spec-driven-development` | addyosmani/agent-skills | Antes de programar algo nuevo (ej. módulo de pedidos, reservas). |
| `planning-and-task-breakdown` | agent-skills | Dividir una spec en tareas. |
| `incremental-implementation` | agent-skills | Implementar en pasos pequeños que siempre funcionan. |
| `test-driven-development` | agent-skills | Red-green-refactor. Clave en lógica de dinero (cuentas, propinas, caja). |
| `api-and-interface-design` | agent-skills | Diseñar endpoints / API (ej. Django REST Framework). |
| `security-and-hardening` | agent-skills | Autenticación, permisos por rol (mesero, cocina, admin), `settings.py` para producción. |
| `debugging-and-error-recovery` | agent-skills | Cuando algo falla y no está claro por qué. |
| `code-review-and-quality` | agent-skills | Revisión de cinco ejes antes de integrar. |

Los checklists compartidos de agent-skills están en `.claude/references/`.

## Herramientas relacionadas (fuera de esta carpeta)

- **mempalace** — memoria persistente local. Servidor MCP en `.mcp.json`, config en `mempalace.yaml`.
  Reindexar tras cambios grandes: `mempalace mine .`
- **graphify** — hooks en `.claude/settings.json`. Tras modificar código: `graphify update .`

## Añadir más skills

Otras 17 skills de agent-skills disponibles (frontend-ui-engineering, performance-optimization,
ci-cd-and-automation, documentation-and-adrs, ...): copiar la carpeta desde
https://github.com/addyosmani/agent-skills/tree/main/skills a `.claude/skills/<nombre>/`.

Una skill propia = una carpeta con `SKILL.md` (frontmatter `name` + `description`).
