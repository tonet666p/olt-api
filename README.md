# olt-api

API REST para administrar OLTs GPON Huawei SmartAX y ZTE C320 con FastAPI y Netmiko. Puede consumirla cualquier interfaz gráfica.

**Estado:** fase 1. Hay esqueleto, configuración, formato de errores, simulador y CI. La API solo expone `/health` y todavía no se conecta a ninguna OLT.

## Empezar

Necesitas [uv](https://docs.astral.sh/uv/), que instala Python 3.15 si falta.

```bash
uv sync
cp .env.example .env
uv run fastapi dev src/olt_api/main.py
```

La documentación interactiva queda en <http://127.0.0.1:8000/docs>.

## Probar

```bash
uv run pytest            # unitarias, sin red
uv run pytest -m sim     # contra el simulador, que debe estar levantado
```

Para levantar el simulador, sigue [olt-sim/README.md](olt-sim/README.md).

Las reglas del proyecto, la arquitectura y las fases están en [AGENTS.md](AGENTS.md).
