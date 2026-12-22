# olt-api

API REST para administrar OLTs GPON Huawei SmartAX y ZTE C320 con FastAPI y Netmiko. Puede consumirla cualquier interfaz gráfica.

**Estado:** fase 3. La API administra el inventario de OLTs, las sincroniza y permite consultar ONUs, señal y trabajos, por ahora solo con Huawei SmartAX.

> **Todavía no hay inicio de sesión** (llega en la fase 4): quien alcance el puerto de la API puede usarla. No la publiques fuera de tu equipo.

## Empezar

Necesitas [uv](https://docs.astral.sh/uv/), que instala Python 3.15 si falta, y PostgreSQL 15 o posterior. Con Podman:

```bash
podman run -d --name olt-db -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=olt_api \
  -p 127.0.0.1:5432:5432 docker.io/library/postgres:18
```

```bash
uv sync
cp .env.example .env      # completa OLT_API_CREDENTIALS_KEY con el comando que trae el archivo
uv run alembic upgrade heads
uv run fastapi dev src/olt_api/main.py      # API
uv run python -m olt_api.worker             # en otra terminal: el que habla con las OLTs
```

La documentación interactiva queda en <http://127.0.0.1:8000/docs>.

## Probarla con el simulador

Levanta [olt-sim](olt-sim/README.md) y pon `OLT_API_SSH_STRICT=false` en `.env` antes de iniciar el worker.

```bash
API=http://127.0.0.1:8000/api/v1
curl -X POST $API/olts -H 'Content-Type: application/json' -d '{"name": "Laboratorio",
  "platform": "huawei_smartax", "host": "127.0.0.1", "port": 6000, "username": "admin", "password": "admin"}'
curl -X POST $API/olts/1/sync      # responde el trabajo, por ejemplo con id 1
curl $API/jobs/1                   # espera a que diga "succeeded"
curl "$API/onus?run_state=online"
curl -X POST $API/onus/ID/signal-readings      # ID: el "id" de una ONU de la lista anterior
```

El simulador solo conoce los puertos 0/1/0 y 0/1/12 (sin ONUs), así que la sincronización avisa de que no pudo leer los demás.

## Pruebas

```bash
uv run pytest                       # unitarias, sin red
uv run pytest -m "db and not sim"   # API, cola y worker; requiere PostgreSQL
uv run pytest -m sim                # contra el simulador; requiere también PostgreSQL
```

Las de base de datos **vacían** la base de `OLT_API_TEST_DATABASE_URL`, cuyo nombre debe terminar en `_test`. Créala una vez con `podman exec olt-db createdb -U postgres olt_api_test`.

Las reglas del proyecto, la arquitectura y las fases están en [AGENTS.md](AGENTS.md).
