# olt-api

API REST para administrar OLTs GPON Huawei SmartAX y ZTE C320 con FastAPI y Netmiko. Puede consumirla cualquier interfaz gráfica.

**Estado:** fase 2, en curso. El driver de Huawei SmartAX lee versión, tarjetas, ONUs sin autorizar, estado y señal; está comprobado con capturas de una MA5800-X7 R018. Falta el de ZTE. La API solo expone `/health`: los drivers se usarán desde el worker en la fase 3.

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
