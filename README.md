# olt-api

API REST para administrar OLTs GPON Huawei SmartAX y ZTE C320 con FastAPI y Netmiko. Puede consumirla cualquier interfaz gráfica.

**Estado:** fase 5. La API administra el inventario de OLTs, las sincroniza, permite consultar ONUs, señal y trabajos, y da de alta y de baja ONUs, por ahora solo con Huawei SmartAX. Tiene usuarios con roles y auditoría.

> El alta y la baja no se han probado en una OLT real. Mantén `write_enabled` en `false` en los equipos con clientes hasta el piloto.

> La API no cifra el tráfico. Para usarla fuera de tu equipo, ponla detrás de un proxy con HTTPS: si no, las contraseñas y los tokens viajan a la vista.

## Empezar

Necesitas [uv](https://docs.astral.sh/uv/), que instala Python 3.15 si falta, y PostgreSQL 15 o posterior. Con Podman:

```bash
podman run -d --name olt-db -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=olt_api \
  -p 127.0.0.1:5432:5432 docker.io/library/postgres:18
```

```bash
uv sync
cp .env.example .env      # completa las dos claves con los comandos que trae el archivo
uv run alembic upgrade heads
uv run python -m olt_api.create_admin admin    # te pide la contraseña
uv run fastapi dev src/olt_api/main.py      # API
uv run python -m olt_api.worker             # en otra terminal: el que habla con las OLTs
```

La documentación interactiva queda en <http://127.0.0.1:8000/docs>. Pulsa *Authorize* para iniciar sesión.

Al actualizar, repite `uv sync` y `alembic upgrade heads`, y reinicia la API y el worker. Si vienes de la fase 3, antes agrega `OLT_API_JWT_KEY` a tu `.env`, y después crea el administrador.

Para instalarla en un servidor y hacer el piloto con una OLT real, sigue [deploy/README.md](deploy/README.md).

## Usuarios

| Rol | Puede |
|---|---|
| `viewer` | Consultar OLTs, ONUs y trabajos |
| `operator` | Además, sincronizar OLTs, medir la señal, y dar de alta y de baja ONUs |
| `admin` | Además, administrar OLTs y usuarios, habilitar la escritura en cada OLT y ver la auditoría |

- La sesión dura 60 minutos (`OLT_API_ACCESS_TOKEN_MINUTES`) y luego hay que iniciarla de nuevo.
- Tras 10 contraseñas equivocadas en 15 minutos, ese usuario queda bloqueado desde esa dirección IP hasta que pase el plazo.
- Detrás de un proxy en otra máquina o contenedor, inicia la API con `--forwarded-allow-ips` y la dirección del proxy. Si no, todas las peticiones parecen venir de él, y así quedan en la auditoría.
- Si un administrador pierde su contraseña, repite `create_admin` con su nombre.

## Probarla con el simulador

Levanta [olt-sim](olt-sim/README.md) y pon `OLT_API_SSH_STRICT=false` en `.env` antes de iniciar el worker.

```bash
API=http://127.0.0.1:8000/api/v1
read -rsp 'Contraseña: ' CLAVE
TOKEN=$(curl -s $API/auth/token -d username=admin --data-urlencode "password=$CLAVE" | jq -r .access_token)
curl() { command curl -H "Authorization: Bearer $TOKEN" "$@"; }    # agrega el token a cada petición
curl -X POST $API/olts -H 'Content-Type: application/json' -d '{"name": "Laboratorio",
  "platform": "huawei_smartax", "host": "127.0.0.1", "port": 6000, "username": "admin", "password": "admin"}'
curl -X POST $API/olts/1/sync      # responde el trabajo, por ejemplo con id 1
curl $API/jobs/1                   # espera a que diga "succeeded"
curl "$API/onus?run_state=online"
curl $API/audit-events             # quién hizo qué, y con qué comandos
curl -X POST $API/onus/ID/signal-readings      # ID: el "id" de una ONU de la lista anterior
```

El simulador solo conoce los puertos 0/1/0 y 0/1/12 (sin ONUs), así que la sincronización avisa de que no pudo leer los demás.

## Alta y baja de ONUs

Cada OLT rechaza las escrituras hasta que un `admin` las habilita con `PATCH /olts/{id}` y `{"write_enabled": true}`.

```bash
# Vista previa: devuelve los comandos y la reversión, sin enviar nada
curl -X POST "$API/onus?dry_run=true" -H 'Content-Type: application/json' -d @alta.json
# Alta real: la clave evita que un doble clic cree dos ONUs
curl -X POST $API/onus -H 'Content-Type: application/json' -H "Idempotency-Key: $(uuidgen)" -d @alta.json
curl -X DELETE "$API/onus/ID?dry_run=true"    # y sin dry_run para darla de baja
```

`alta.json`, con una ONU de `GET /olts/{id}/unconfigured-onus` y perfiles que ya existan en la OLT:

```json
{"olt_id": 1, "serial_number": "48575443A1B2C3D4", "description": "cliente-prueba",
 "line_profile_id": 10, "service_profile_id": 10, "services": [{"vlan": 110, "gemport": 1}],
 "wan": {"mode": "pppoe", "username": "cliente1", "password": "cambiar-esto"}}
```

`wan` configura la conexión a Internet en la propia ONU:

| Conexión | `wan` |
|---|---|
| PPPoE | `{"mode": "pppoe", "username": "...", "password": "..."}` |
| IPoE con DHCP | `{"mode": "dhcp"}` |
| Puente, o configurada en el equipo | Sin `wan` |

Usa la VLAN del primer servicio y reparte Internet por 4 puertos LAN; cámbialos con `vlan` y `lan_ports`. La contraseña PPPoE se guarda cifrada solo hasta que termina el trabajo, y la vista previa y la auditoría muestran `******`.

El worker comprueba que la OLT siga como se esperaba, aplica los comandos, relee el puerto y solo entonces guarda la configuración. El trabajo termina así:

| `status` | Qué pasó |
|---|---|
| `succeeded` | El cambio se ve en la OLT. Con el aviso `configuration_not_saved`, falta guardarlo |
| `failed` | No se cambió nada, o se revirtió |
| `unknown` | No se sabe cómo quedó. `error_detail` dice qué muestra la OLT; no se reintenta solo |

La auditoría guarda cada comando con su respuesta y, en una baja, la configuración anterior de la ONU en `details.previous_config`. El simulador no conserva las altas, así que ahí la verificación falla a propósito.

## Pruebas

```bash
uv run pytest                       # unitarias, sin red
uv run pytest -m "db and not sim"   # API, cola y worker; requiere PostgreSQL
uv run pytest -m sim                # contra el simulador; requiere también PostgreSQL
```

Las de base de datos **vacían** la base de `OLT_API_TEST_DATABASE_URL`, cuyo nombre debe terminar en `_test`. Créala una vez con `podman exec olt-db createdb -U postgres olt_api_test`.

Las reglas del proyecto, la arquitectura y las fases están en [AGENTS.md](AGENTS.md).
