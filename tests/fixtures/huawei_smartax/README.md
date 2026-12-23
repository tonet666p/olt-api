# Capturas de Huawei SmartAX

| Carpeta | Origen |
|---|---|
| `V100R018/` | Capturas de una MA5800-X7 (V100R018C00, SPH613) del 2026-12-22. Seriales, MAC, nombres, usuarios y contraseñas son ficticios, con el mismo ancho que los reales; se conserva el prefijo de fabricante de cada serial. |
| `ntc_templates/` | Copia sin cambios de las muestras de [ntc-templates](https://github.com/networktocode/ntc-templates/tree/master/tests/huawei_smartax) (Apache 2.0). Son salidas reales anonimizadas, sin modelo ni firmware indicados; la de versión es de una MA5608T. |
| `sintetica/` | **Escritas a mano**: autofind vacío, sin servicios, baja y confirmación. Siguen los textos públicos enlazados abajo; falta contrastarlas con el equipo. |

## De dónde sale cada comando

Los comandos de lectura del inventario están en las capturas de `V100R018/`: `display version`, `display board 0`, `display ont autofind all`, `display ont info summary 0/1/0`, `interface gpon 0/1` y `display ont optical-info 0 all`.

`onu_config_dhcp.txt` es de otra OLT con el mismo firmware, una MA5800-X17, del 2026-12-23.

`onu_summary_empty.txt` es la respuesta de un puerto sin ONUs.

Falta por capturar la respuesta de un puerto con todas las ONUs apagadas y de autofind sin pendientes.

Los textos de error que reconoce `find_error` salen de la [lista de errores](https://github.com/miaolink/allinpol-skills/blob/main/HUAWEI-OLT-ERROR-DATABASE.md) de una referencia pública, observada en una MA5800-X7 con V100R018 SPH507.

## Comandos de alta y baja

La forma de `ont add` y `service-port`, y las lecturas `display service-port port ... ont ...` y `display current-configuration ont`, coinciden con las capturas `V100R018/onu_config.txt` y `V100R018/service_port.txt`, de una ONU que registró SmartOLT.

Los comandos PPPoE (`ont ipconfig ... pppoe`, `internet-config`, `wan-config`, `policy-route-config`, `port route`) copian los de esa ONU. La captura trae la contraseña cifrada; que se envíe en claro sale de [un script de migración](https://github.com/jagallegos4/scritpts_migracion).

La variante `ont ipconfig ... dhcp vlan ... priority 0` sale de [ops-conext-backend](https://github.com/CesarSanch1998/ops-conext-backend/blob/main/scripts/RC.py). Falta una captura de una ONU con DHCP.

**Falta comprobar en la MA5800-X7** la respuesta al enviar el alta, la baja y `save`. Eso sale de fuentes públicas:

| Comando | Fuente |
|---|---|
| `ont delete` | [Splynx: configuración de Huawei GPON](https://wiki.splynx.com/networking/huawei/config) |
| `save` | [Notas de una MA5800-X17](https://blog.csdn.net/qq_24037197/article/details/147490016) |
| `undo service-port port ... ont ...` y su orden antes de `ont delete` | [switcher-core](https://github.com/meklis/switcher-core/blob/master/src/Modules/HuaweiOLT/OntDelete.php) |
| Texto de la confirmación y respuesta de `ont delete` | [Perfiles de una EA5800-X2](https://github.com/internetServiceProvider/infrastructure/blob/main/docs/profiles/README.md) |

`ntc_templates/ont_add.txt` y `ntc_templates/service_port.txt` se copiaron del paquete SIMNOS 3.0.1, que incluye esas muestras.
