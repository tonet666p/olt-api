# Capturas de Huawei SmartAX

| Carpeta | Origen |
|---|---|
| `V100R018/` | Capturas de una MA5800-X7 (V100R018C00, SPH613) del 2026-12-22. Seriales, MAC y nombres son ficticios, con el mismo ancho que los reales; se conserva el prefijo de fabricante de cada serial. |
| `ntc_templates/` | Copia sin cambios de las muestras de [ntc-templates](https://github.com/networktocode/ntc-templates/tree/master/tests/huawei_smartax) (Apache 2.0). Son salidas reales anonimizadas, sin modelo ni firmware indicados; la de versión es de una MA5608T. |
| `sintetica/` | **Escritas a mano**: el caso de autofind vacío, con el texto de la lista de errores enlazada abajo. |

## De dónde sale cada comando

Todos los comandos del driver están en las capturas de `V100R018/`: `display version`, `display board 0`, `display ont autofind all`, `display ont info summary 0/1/0`, `interface gpon 0/1` y `display ont optical-info 0 all`.

`onu_summary_empty.txt` es la respuesta de un puerto sin ONUs.

Falta por capturar la respuesta de un puerto con todas las ONUs apagadas y de autofind sin pendientes.

Los textos de error que reconoce `find_error` salen de la [lista de errores](https://github.com/miaolink/allinpol-skills/blob/main/HUAWEI-OLT-ERROR-DATABASE.md) de una referencia pública, observada en una MA5800-X7 con V100R018 SPH507.
