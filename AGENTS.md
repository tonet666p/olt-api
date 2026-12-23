# API de gestión de OLTs

API REST que administra OLTs GPON (inventario, ONUs, señal óptica, altas y bajas) por CLI con Netmiko. La consume cualquier interfaz gráfica (web, móvil, escritorio), así que el contrato OpenAPI es el producto: ninguna decisión puede depender de un frontend concreto.

Equipos iniciales: Huawei SmartAX (`huawei_smartax`) y ZTE C320 (`zte_zxros`). Hay clientes con servicio detrás de cada puerto PON: un comando equivocado los deja sin Internet.

## Reglas que no se rompen

1. **Nunca te conectes a una OLT real.** Desarrollo y pruebas usan solo el simulador `olt-sim` (127.0.0.1:6000 Huawei, 127.0.0.1:6001 ZTE). Si una tarea parece necesitar un equipo real, detente y pregunta.
2. **No inventes comandos ni salidas de OLT.** Todo comando nuevo sale de un manual, de una captura en `tests/fixtures/` o de lo que confirme el usuario. Si falta, pídelo. Marca como `sintetica` toda salida que no venga de un equipo.
3. **Ninguna escritura sin plan.** Toda operación que modifica la OLT genera primero la lista exacta de comandos y permite verla con `dry_run`.
4. **Sin endpoint de comandos libres.** La API expone operaciones de negocio, nunca "ejecuta este texto".
5. **Sin secretos** en código, logs, fixtures, respuestas ni commits. Anonimiza seriales, nombres de clientes e IPs públicas en las capturas.

## Stack

| Capa | Elección |
|---|---|
| Lenguaje | Python 3.15, también en el simulador; gestionado con `uv` |
| API | FastAPI, Pydantic v2, `pydantic-settings` |
| Datos | PostgreSQL, SQLAlchemy 2 asíncrono con `asyncpg`, Alembic; `psycopg` solo porque Procrastinate lo exige |
| Seguridad | PyJWT para los tokens; Argon2id de `cryptography` para las contraseñas |
| Trabajos | Procrastinate (cola sobre PostgreSQL, con bloqueo por clave; evita añadir Redis) |
| OLT | Netmiko 4.8+, TextFSM con plantillas propias |
| Calidad | `ruff`, `mypy --strict`, `pytest` |
| Laboratorio | SIMNOS en Podman (`olt-sim/`) |

No agregues otra dependencia de ejecución sin explicar por qué no basta lo anterior.

## Comandos

```bash
uv sync                                         # instalar dependencias
uv run alembic upgrade heads                    # migraciones: las propias y las de Procrastinate
uv run python -m olt_api.create_admin NOMBRE    # crea o recupera un administrador
uv run fastapi dev src/olt_api/main.py          # API en :8000, documentación en /docs
uv run python -m olt_api.worker                 # worker que habla con las OLTs
uv run ruff check --fix . && uv run ruff format .
uv run mypy src tests migrations
uv run pytest                                   # unitarias, sin red
uv run pytest -m "db and not sim"               # API, cola y worker, requiere PostgreSQL
uv run pytest -m sim                            # integración, requiere olt-sim y PostgreSQL
```

Levantar el simulador: `olt-sim/README.md`. Si un comando de esta lista deja de ser cierto, corrígelo aquí en el mismo cambio.

## Estructura

Es la estructura objetivo: cada carpeta se crea en la fase que la necesita.

```
src/olt_api/
├── main.py            # crea la app; sin lógica
├── worker.py          # arranque del worker
├── core/              # configuración, seguridad, errores, logging
├── api/v1/            # routers: validan, llaman a un servicio y responden
├── schemas/           # modelos Pydantic de entrada y salida
├── services/          # casos de uso; no conocen HTTP ni Netmiko
├── db/                # modelos SQLAlchemy y repositorios
├── jobs/              # tareas de Procrastinate
└── drivers/
    ├── base.py        # protocolo OltDriver y modelos de dominio
    ├── session.py     # único lugar que importa netmiko
    ├── huawei_smartax/  # commands.py, parsers.py, templates/, driver.py
    └── zte_c320/
migrations/  tests/{unit,integration,fixtures}/  olt-sim/  deploy/
```

Dependencias en un solo sentido: `api → services → drivers | db`. Una diferencia entre marcas se resuelve dentro de su driver: fuera de `drivers/` no hay `if vendor == ...`.

## Cómo se habla con una OLT

**Solo el worker abre sesiones.** La API nunca llama a Netmiko: lee de PostgreSQL o encola un trabajo. Así una interfaz con 20 pestañas abiertas no agota las sesiones de la OLT.

- Una sesión a la vez por OLT: todo trabajo se encola con `lock=f"olt:{olt_id}"`. Los periódicos o programados usan además `lock_mode="mutex"`, para no frenar a los que esperan detrás.
- Netmiko es síncrono: desde código `async` se llama con `asyncio.to_thread`.
- Siempre con context manager y `conn_timeout` y `read_timeout` explícitos.
- Lecturas: hasta 2 reintentos con espera. **Escrituras: nunca se reintentan solas**, porque un timeout no dice si el comando se aplicó. El trabajo queda `unknown` y se relee la OLT para saber qué pasó.

Comportamientos de Netmiko comprobados contra el simulador:

- Un comando inválido **no lanza excepción**: `send_command` devuelve el error como texto. Pasa toda salida por el detector de errores del driver (ZTE: `%Error`; Huawei: varía, amplíalo con capturas reales).
- `send_config_set` sin `error_pattern` sigue enviando comandos después de un error. Pásalo siempre.
- Con `error_pattern`, la excepción deja la sesión **dentro del submodo** (`config-if`), y un `write` posterior falla. Tras cualquier error, cierra la sesión y abre otra para el rollback.
- Huawei entra en modo usuario (`>`): llama a `enable()` antes de configurar. La ZTE C320 entra directo en `#`.
- `use_textfsm=True` sin plantilla devuelve el texto crudo en vez de una lista. Usa `raise_parsing_error=True` o el parser propio.
- Netmiko presenta como timeout una clave de host desconocida o cambiada. `session.py` la distingue y no la reintenta.
- `ntc-templates` trae plantillas para Huawei SmartAX, pero ninguna GPON para ZTE. Prueba cada una con una captura antes de confiar en ella.

Comportamientos de Huawei SmartAX, tomados de las fuentes de `tests/fixtures/huawei_smartax/README.md`:

- Sin ONUs por autorizar, `display ont autofind all` responde con un `Failure:`. Es una lista vacía, no un error.
- En un puerto sin ONUs, `display ont info summary` responde `Failure: The ONT does not exist`. También es una lista vacía.
- `display ont optical-info` solo existe dentro de `interface gpon`. `display ont info summary` da estado y potencia en la ONU sin entrar en configuración, pero no la potencia que recibe la OLT.
- `display ont info summary` corta los textos largos: la descripción a 21 caracteres y la causa de caída a 25. No uses esa descripción como nombre completo del cliente.
- `display current-configuration ont` puede partir las líneas a 130 columnas, según la sesión, e incluye la contraseña PPPoE del cliente, cifrada. El parser la oculta: no la guardes ni la muestres.
- `display ont optical-info` omite las ONUs apagadas. Algunas en línea no informan su potencia, pero sí llega la que recibe la OLT.

**Construcción de comandos** (`commands.py`): funciones puras que reciben modelos validados y devuelven `list[str]`. Los textos libres (descripción, nombre) usan lista blanca de caracteres y longitud máxima; rechaza saltos de línea, comillas, `?` y caracteres de control, porque permiten inyectar comandos.

**Parsers** (`parsers.py`): funciones puras `str → modelo`. Si el formato no coincide, lanzan `ParseError` con la salida cruda; nunca devuelven una lista vacía que parezca "no hay ONUs".

## Flujo de una escritura

1. Validar la entrada y comprobar que la OLT tenga `write_enabled=true` (por defecto `false`).
2. Generar comandos y rollback. Con `dry_run=true`, devolverlos y terminar. El rollback de una baja no se conoce hasta leer la OLT: el worker copia la configuración antes de borrar y, si no puede copiarla completa, aborta.
3. Encolar el trabajo y responder `202`.
4. En el worker: leer el estado actual, abortar si cambió lo que se asumía, aplicar, **releer para verificar** y guardar la configuración.
5. Si falla a medias, ejecutar el rollback en una sesión nueva y registrar el resultado de ambos. Antes de borrar en un rollback, comprobar por serial que la posición sigue siendo de esa ONU.
6. Un secreto que va a la OLT (contraseña PPPoE) viaja aparte de los comandos, que llevan `SECRET_PLACEHOLDER`. Se guarda cifrado en el trabajo y se borra al terminar.
7. Auditar siempre: quién, cuándo, OLT, comandos enviados, salida y resultado.

## Contrato de la API

- Prefijo `/api/v1`, recursos en plural e inglés, JSON en `snake_case`. Un cambio incompatible va en `/api/v2`.
- Las ONUs se identifican hacia afuera por `id` propio y número de serie; la posición (`slot/port/onu_id`) es un dato que puede cambiar.
- Cada dato leído de la OLT incluye `last_synced_at`, para que la interfaz muestre su antigüedad.
- Trabajos: `202` con `Location: /api/v1/jobs/{id}`. Estados: `queued`, `running`, `succeeded`, `failed`, `unknown`.
- Los `POST` que escriben en la OLT exigen la cabecera `Idempotency-Key`: un doble clic no puede crear dos ONUs.
- Listas paginadas: `{"items": [], "total": 0, "limit": 50, "offset": 0}`, con `limit` máximo de 200.
- Errores en `application/problem+json` (RFC 9457) con un `code` estable, por ejemplo `olt_unreachable`, `onu_already_exists`, `write_disabled`. La interfaz decide por `code`, no por el texto.
- Cada ruta declara `response_model`, `operation_id` único, errores posibles y un ejemplo: de ahí se generan los clientes.

| Método y ruta | Acción |
|---|---|
| `GET, POST /olts` · `GET, PATCH, DELETE /olts/{id}` | Inventario de OLTs |
| `POST /olts/{id}/sync` | Releer la OLT (202) |
| `GET /olts/{id}/unconfigured-onus` | ONUs detectadas sin autorizar |
| `GET /onus` · `GET /onus/{id}` | Búsqueda y detalle |
| `POST /onus/{id}/signal-readings` | Medir potencia óptica (202) |
| `POST /onus` · `DELETE /onus/{id}` | Alta y baja, con `dry_run` (202) |
| `GET /jobs/{id}` · `GET /audit-events` | Seguimiento y auditoría |
| `POST /auth/token` | Inicio de sesión (formulario OAuth2) |
| `GET /users/me` · `PUT /users/me/password` | Cuenta propia |
| `GET, POST /users` · `GET, PATCH /users/{id}` | Usuarios; se desactivan, no se borran |

## Seguridad

- JWT de corta duración y roles `viewer` (lee lo guardado), `operator` (sincroniza, mide señal, alta y baja de ONUs) y `admin` (OLTs, usuarios, auditoría, `write_enabled`). Toda ruta declara su rol con `ViewerDep`, `OperatorDep` o `AdminDep`; solo `/health`, el login y la documentación son públicos.
- El token no lleva el rol: la cuenta se relee en cada petición, así que desactivarla o cambiar su rol vale de inmediato.
- Toda acción que cambia datos o abre una sesión con la OLT llama a `audit.record` en la misma transacción. Los `details` nunca llevan contraseñas. Los eventos de un trabajo quedan `pending` hasta que `finish_job` les pone el resultado y los comandos.
- Credenciales de OLT cifradas en la base con una clave que viene del entorno. Nunca salen en una respuesta, ni enmascaradas.
- Configuración por variables `OLT_API_*`, con `.env` ignorado por git y `.env.example` al día.
- SSH por defecto. Telnet solo si se activa en esa OLT. En producción, `ssh_strict=True` con claves de host conocidas.
- `session_log` de Netmiko solo en el laboratorio. CORS con lista explícita de orígenes.

## Código y pruebas

- Código, nombres y rutas en inglés; documentación, commits y textos para el usuario en español.
- Tipado completo, sin `Any` en interfaces públicas. Logs estructurados con `job_id` y `olt_id`.
- Cada parser se prueba con una captura en `tests/fixtures/<driver>/<firmware>/`, incluidos los casos vacío y con error.
- Cada constructor de comandos se prueba comparando la lista exacta y con un intento de inyección.
- Los servicios se prueban con un `FakeDriver`; las rutas, con sus códigos de error y sus permisos.
- El simulador exige la línea exacta y no guarda estado: un alta no aparece después en los `show`. La verificación posterior se prueba con `FakeDriver`. No aflojes la verificación para que pase contra el simulador.

## Terminado significa

`ruff`, `mypy` y `pytest` pasan; si tocaste `drivers/`, también `pytest -m sim`. Hay migración si cambió el modelo, y el resumen dice qué no se pudo probar. Commits con Conventional Commits (`feat(zte): ...`), una rama por tarea.

## Orden de construcción

1. Esqueleto, configuración, CI y simulador.
2. Drivers de solo lectura: versión, tarjetas, ONUs sin autorizar, estado y señal.
3. Base de datos, worker, sincronización y endpoints `GET`.
4. Autenticación, roles y auditoría.
5. Alta y baja de ONUs con `dry_run`, verificación y rollback.
6. Piloto en una OLT real, con autorización explícita del usuario.

No adelantes una fase sin que el usuario lo pida.
