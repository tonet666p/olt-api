# olt-sim: OLTs simuladas con SIMNOS + Podman

| OLT | Puerto | Netmiko `device_type` | Prompt |
|---|---|---|---|
| Huawei (plugin `huawei_smartax` de SIMNOS) | 6000 | `huawei_smartax` | `olt-lab>` |
| ZTE C320 (plataforma propia `platforms/zte_c320/`) | 6001 | `zte_zxros` | `ZXAN#` |

Usuario y clave de ambas: `admin` / `admin`.

## Estructura

```
olt-sim/
├── Containerfile
├── inventory.yaml                    # las dos OLTs y los comandos de alta de ONU
├── overlay/huawei_smartax/           # salidas de una MA5800-X7 anonimizadas (.txt)
├── platforms/zte_c320/
│   ├── platform.yaml                 # modos y prompts de la C320
│   └── commands/                     # un .yaml por comando + su salida .txt
├── test_netmiko.py                   # prueba Huawei
└── test_zte.py                       # prueba ZTE C320
```

## Levantar

```bash
cd olt-sim
podman build -t olt-sim .
podman run -d --name olt-sim -p 6000:6000 -p 6001:6001 \
  -v ./overlay:/app/overlay:Z \
  -v ./platforms:/app/platforms:Z \
  olt-sim
podman logs -f olt-sim     # debe listar olt-lab (6000) y ZXAN (6001)
```

## Probar

```bash
ssh -p 6001 admin@127.0.0.1           # ZTE C320
ssh -p 6000 admin@127.0.0.1           # Huawei
python3 -m venv .venv && . .venv/bin/activate
pip install netmiko
python test_zte.py
python test_netmiko.py
```

## Agregar un comando a la ZTE C320

Crea dos archivos en `platforms/zte_c320/commands/` (el nombre de archivo es libre;
manda el campo `command`):

`show_gpon_onu_detail-info_1_1_1_1.yaml`
```yaml
command: show gpon onu detail-info gpon-onu_1/1/1:1
type: custom
mode: [enable, config, config_if]
output: show_gpon_onu_detail-info_1_1_1_1.txt
```

`show_gpon_onu_detail-info_1_1_1_1.txt` → pega la salida real de tu C320.

Luego `podman restart olt-sim`. Modos disponibles: `enable`, `config`, `config_if`, `onu_mng`.

## Agregar salidas reales a la Huawei

Guarda la salida en `overlay/huawei_smartax/` con el comando como nombre,
espacios → `_` (`display ont autofind all` → `display_ont_autofind_all.txt`)
y `podman restart olt-sim`.

Si el comando lleva `/` (`display ont info summary 0/1/0`) o solo existe en modo
configuración, va en `inventory.yaml`, y hay que reconstruir la imagen.

## Limitaciones

- SIMNOS compara líneas completas: cada comando con números de puerto, ONU o SN
  distintos se registra por separado (en `inventory.yaml` o en `commands/`).
- También acepta abreviaturas: si solo está registrado `... 0/1/12`, responde lo mismo
  a `... 0/1/1`. Un puerto que deba dar error no puede ser prefijo de uno registrado.
- No hay estado: un alta de ONU no cambia lo que muestran los `show`/`display`.

## Comandos útiles

```bash
podman restart olt-sim                                   # tras editar overlay/ o platforms/
podman stop olt-sim && podman rm olt-sim                 # borrar el contenedor
podman build -t olt-sim .                                # tras editar inventory.yaml o Containerfile
```
