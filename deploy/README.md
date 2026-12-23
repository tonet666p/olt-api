# Despliegue en Rocky Linux 10

Instala la API, el worker y PostgreSQL en un solo servidor, para el piloto con una OLT Huawei. La API escucha solo en `127.0.0.1`: desde tu equipo se entra por un túnel SSH, así que no hace falta abrir puertos ni instalar certificados.

Necesitas un usuario con `sudo`, salida a Internet durante la instalación y que el servidor alcance la IP de gestión de la OLT. En los comandos, cambia `IP_OLT`, `USUARIO_OLT`, `USUARIO` y `SERVIDOR` por los tuyos.

## 1. Comprobar que la OLT acepta la conexión

La API usa Paramiko 5, que ya no admite los algoritmos SSH basados en SHA-1. Antes de instalar nada, mira qué ofrece la OLT. Este comando no inicia sesión ni cambia nada:

```bash
ssh -vv -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
  USUARIO_OLT@IP_OLT 2>&1 | grep -A 4 'peer server KEXINIT'
```

Tiene que aparecer al menos un valor de cada fila:

| Línea | Sirve cualquiera de estos |
|---|---|
| `KEX algorithms` | `curve25519-sha256@libssh.org`, `ecdh-sha2-nistp256`, `-384` o `-521`, `diffie-hellman-group14-sha256`, `diffie-hellman-group16-sha512`, `diffie-hellman-group-exchange-sha256` |
| `host key algorithms` | `rsa-sha2-256`, `rsa-sha2-512`, `ecdsa-sha2-nistp256`, `-384` o `-521`, `ssh-ed25519` |

Si en una fila no hay ninguno (por ejemplo, solo `ssh-rsa`), **detente aquí**: la API no podrá conectarse hasta resolverlo.

Comprueba también que el usuario entra con su contraseña:

```bash
ssh USUARIO_OLT@IP_OLT
```

Conviene que la API tenga su propio usuario en la OLT, para distinguir en los registros del equipo lo que hace ella de lo que hacen las personas o SmartOLT.

## 2. Paquetes y base de datos

```bash
sudo dnf install -y git curl jq openssh-clients postgresql-server
psql --version                           # debe ser 15 o posterior
sudo postgresql-setup --initdb
sudo systemctl enable --now postgresql

sudo useradd --system --create-home --home-dir /var/lib/olt-api --shell /sbin/nologin oltapi
cd /tmp
sudo -u postgres createuser oltapi
sudo -u postgres createdb -O oltapi -E UTF8 -T template0 olt_api
```

La API entra a PostgreSQL por el socket local con el usuario del sistema `oltapi`, sin contraseña.

## 3. Código y dependencias

El repositorio es privado, así que el servidor necesita una clave de solo lectura:

```bash
sudo install -d -m 700 /root/.ssh
sudo ssh-keygen -t ed25519 -N '' -C olt-api -f /root/.ssh/olt-api-deploy
sudo cat /root/.ssh/olt-api-deploy.pub
```

Pega lo que imprime el último comando en <https://github.com/tonet666p/olt-api/settings/keys/new>, sin marcar *Allow write access*. Luego:

```bash
sudo git clone -b main -c core.sshCommand='ssh -i /root/.ssh/olt-api-deploy' \
  git@github.com:tonet666p/olt-api.git /opt/olt-api

curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_UNMANAGED_INSTALL=/usr/local/bin sh

sudo tee /etc/olt-api-uv.env >/dev/null <<'EOF'
UV_PYTHON_INSTALL_DIR=/opt/uv-python
UV_PYTHON_PREFERENCE=only-managed
UV_LINK_MODE=copy
EOF
sudo sh -c 'cd /opt/olt-api && set -a && . /etc/olt-api-uv.env && /usr/local/bin/uv sync --locked --no-dev'
sudo restorecon -RF /opt/olt-api /opt/uv-python      # etiquetas de SELinux
```

`uv` descarga Python 3.15 en `/opt/uv-python`; el Python del sistema no se toca.

## 4. Configuración

```bash
sudo install -m 640 -g oltapi /dev/null /opt/olt-api/.env
sudo tee /opt/olt-api/.env >/dev/null <<EOF
OLT_API_LOG_LEVEL=INFO
OLT_API_CORS_ORIGINS=[]
OLT_API_DATABASE_URL=postgresql:///olt_api?host=/run/postgresql
OLT_API_CREDENTIALS_KEY=$(/opt/olt-api/.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')
OLT_API_JWT_KEY=$(/opt/olt-api/.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(48))')
OLT_API_SSH_STRICT=true
EOF
```

Ejecuta ese bloque una sola vez: repetirlo cambia las claves, y sin `OLT_API_CREDENTIALS_KEY` no se pueden leer las contraseñas de las OLTs. Guarda una copia de `.env` en un lugar seguro.

Crea las tablas y tu administrador, que pide la contraseña:

```bash
cd /opt/olt-api
sudo -u oltapi .venv/bin/python -m alembic upgrade heads
sudo -u oltapi .venv/bin/python -m olt_api.create_admin admin
```

## 5. Clave de host de la OLT

La API solo se conecta si ya conoce la clave SSH de la OLT:

```bash
sudo -u oltapi mkdir -p -m 700 /var/lib/olt-api/.ssh
ssh-keyscan IP_OLT | sudo -u oltapi tee -a /var/lib/olt-api/.ssh/known_hosts
sudo -u oltapi ssh-keygen -lf /var/lib/olt-api/.ssh/known_hosts
```

Compara la huella con la que ves desde otro equipo que ya se conecta a la OLT (`ssh-keygen -l -F IP_OLT`). Deben ser iguales.

## 6. Servicios

```bash
sudo cp /opt/olt-api/deploy/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now olt-api olt-worker
systemctl status olt-api olt-worker
curl http://127.0.0.1:8000/health
```

Los registros se ven con `journalctl -u olt-api -u olt-worker -f`.

Desde tu equipo, abre el túnel y deja esa terminal abierta:

```bash
ssh -L 8000:127.0.0.1:8000 USUARIO@SERVIDOR
```

La documentación interactiva queda en <http://127.0.0.1:8000/docs>. Pulsa *Authorize* para entrar.

## 7. Piloto, parte A: solo lectura

Los comandos se ejecutan en el servidor o en tu equipo con el túnel abierto. Piden las contraseñas para que no queden en el historial:

```bash
API=http://127.0.0.1:8000/api/v1
read -rsp 'Contraseña de la API: ' CLAVE; echo
TOKEN=$(printf %s "$CLAVE" | curl -s $API/auth/token -d username=admin --data-urlencode password@- | jq -r .access_token)
api() { curl -s -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' "$@"; }

read -rsp 'Contraseña de la OLT: ' OLT_CLAVE; echo
export OLT_CLAVE
jq -n '{name: "Piloto", platform: "huawei_smartax", host: "IP_OLT", username: "USUARIO_OLT", password: env.OLT_CLAVE}' \
  | api $API/olts -d @- | jq
unset CLAVE OLT_CLAVE
```

La sesión dura 60 minutos: si una respuesta dice que el token no es válido, repite las líneas de `CLAVE` y `TOKEN`.

La respuesta trae el `id` de la OLT y `"write_enabled": false`: con ese valor, la API rechaza cualquier alta o baja. Si el `id` no es 1, cámbialo en lo que sigue.

```bash
api -X POST $API/olts/1/sync | jq '{id, status}'
api $API/jobs/1 | jq                       # el id del trabajo; repite hasta "succeeded" o "failed"
api $API/olts/1 | jq                       # modelo y versión
api "$API/onus?limit=5" | jq               # total y las primeras ONUs
api $API/olts/1/unconfigured-onus | jq     # detectadas sin autorizar
api -X POST $API/onus/ID/signal-readings | jq      # ID: el de una ONU en línea
api "$API/audit-events?limit=5" | jq       # comandos que se enviaron
```

Comprueba que:

- El trabajo termina en `succeeded` y sin avisos (`warnings`).
- El total de ONUs coincide con el de la OLT o SmartOLT.
- El estado y la señal de tres o cuatro ONUs coinciden con lo que muestra la OLT.

| `error_code` | Qué revisar |
|---|---|
| `olt_unreachable` | Ruta, firewall o ACL entre el servidor y la OLT, o los algoritmos del paso 1 |
| `olt_host_key_invalid` | El paso 5 |
| `olt_authentication_failed` | Usuario y contraseña de la OLT |
| `olt_output_unexpected`, `olt_command_rejected` | Una salida que el driver no conoce: guarda `error_detail` y corrígelo antes de seguir |

**No pases a la parte B hasta que la A salga bien.**

## 8. Piloto, parte B: alta y baja de una ONU de prueba

Usa una ONU **sin cliente**, conectada y sin autorizar. Hazlo en un horario de poco uso, con otra sesión abierta en la OLT y sin dar altas desde SmartOLT al mismo tiempo. La API guarda la configuración de la OLT (`save`) al terminar cada cambio, y eso incluye cualquier otro cambio pendiente de guardar.

1. Sincroniza y confirma que la ONU aparece en `unconfigured-onus`.
2. Prepara `alta.json` con sus datos y los perfiles, la VLAN y el gemport que usas en una ONU del mismo modelo. El [README](../README.md#alta-y-baja-de-onus) explica cada campo.
3. Habilita la escritura y pide la vista previa, que no envía nada a la OLT:

   ```bash
   api -X PATCH $API/olts/1 -d '{"write_enabled": true}' | jq .write_enabled
   api "$API/onus?dry_run=true" -d @alta.json | jq
   ```

4. Lee cada comando y compáralo con la configuración de una ONU que ya funciona. **Si algo no te cuadra, no sigas.**
5. Da de alta la ONU, espera el resultado y comprueba que navega:

   ```bash
   api $API/onus -H "Idempotency-Key: $(uuidgen)" -d @alta.json | jq '{id, status}'
   api $API/jobs/ID_TRABAJO | jq
   ```

6. Da de baja la misma ONU, primero con la vista previa. Confirma que la posición es la de la ONU de prueba:

   ```bash
   api "$API/onus?search=SERIAL" | jq
   api -X DELETE "$API/onus/ID?dry_run=true" | jq
   api -X DELETE "$API/onus/ID" | jq '{id, status}'
   ```

7. Vuelve a bloquear la escritura:

   ```bash
   api -X PATCH $API/olts/1 -d '{"write_enabled": false}' | jq .write_enabled
   ```

Si un trabajo termina en `unknown`, no lo repitas: mira en la OLT cómo quedó la ONU y lee `error_detail`. La auditoría conserva la respuesta de la OLT a cada comando.

## Actualizar

```bash
sudo -u postgres pg_dump -Fc olt_api | sudo sh -c 'umask 077; cat > /root/olt_api-$(date +%F).dump'
sudo systemctl stop olt-api olt-worker       # espera a que termine el trabajo en curso
sudo git -C /opt/olt-api pull --ff-only
sudo sh -c 'cd /opt/olt-api && set -a && . /etc/olt-api-uv.env && /usr/local/bin/uv sync --locked --no-dev'
sudo restorecon -RF /opt/olt-api /opt/uv-python
sudo cp /opt/olt-api/deploy/*.service /etc/systemd/system/ && sudo systemctl daemon-reload
cd /opt/olt-api && sudo -u oltapi .venv/bin/python -m alembic upgrade heads
sudo systemctl start olt-api olt-worker
```

## Detener todo

```bash
sudo systemctl disable --now olt-api olt-worker
```

La OLT sigue funcionando igual: la API no interviene en el servicio de los clientes.
