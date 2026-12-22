@AGENTS.md

# Solo para Claude Code

Las reglas del proyecto están en `AGENTS.md`, importado arriba. Agrega allí lo que sirva a cualquier agente y aquí solo lo propio de Claude Code.

## Forma de trabajar

- Usa el modo plan antes de tocar `drivers/`, `jobs/`, `migrations/` o el contrato de la API. Para un cambio pequeño y claro, hazlo directamente.
- Al agregar una operación de OLT sigue este orden: captura en `tests/fixtures/`, prueba que falla, parser o constructor, driver, servicio, ruta. Una marca a la vez.
- Consulta la documentación actual de FastAPI, Netmiko, SQLAlchemy y Procrastinate antes de usar una API que no aparezca ya en el repositorio.
- El usuario quiere aprender mientras construye: al terminar, explica en pocas líneas y en español qué decidiste y por qué.

## Pide confirmación antes de

- Conectarte a cualquier host que no sea `127.0.0.1` o `localhost` por SSH, Telnet o SNMP.
- Activar `write_enabled`, borrar datos o revertir una migración.
- Cambiar un campo o ruta ya publicados en `/api/v1`.

## Entorno

- En la nube puede no haber Podman ni acceso a Docker Hub. En ese caso instala `simnos` con `uv` y levanta el mismo inventario sin contenedor, ajustando las rutas `/app/...`.
- Si `pytest -m sim` no se pudo ejecutar, dilo; no lo des por aprobado.
- Las preferencias personales van en `CLAUDE.local.md`, ignorado por git.
