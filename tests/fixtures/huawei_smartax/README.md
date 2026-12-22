# Capturas de Huawei SmartAX

Todavía no hay ninguna captura de la OLT con prioridad, una MA5800-X7 con firmware V100R018. Cuando llegue, va en `V100R018/` y los parsers se prueban también con ella.

| Carpeta | Origen |
|---|---|
| `ntc_templates/` | Copia sin cambios de las muestras de [ntc-templates](https://github.com/networktocode/ntc-templates/tree/master/tests/huawei_smartax) (Apache 2.0). Son salidas reales anonimizadas, sin modelo ni firmware indicados; la de versión es de una MA5608T. |
| `sintetica/` | **Escritas a mano** con el formato de las anteriores y los datos de una MA5800-X7. No prueban que el equipo real responda así. |

## De dónde sale cada comando

| Comando | Fuente | ¿Visto en MA5800-X7 R018? |
|---|---|---|
| `display version` | ntc-templates | No |
| `display board 0` | [Instalación de una MA5800](https://ixnfo.com/?p=42901), con las tarjetas usadas en `sintetica/` | No |
| `display ont autofind all` | [Referencia de comandos](https://github.com/miaolink/allinpol-skills/blob/main/HUAWEI-OLT-CLI-COMMANDS.md) | Sí, según esa referencia |
| `display ont info summary 0/1/0` | La misma referencia; formato de ntc-templates | Sí, según esa referencia |
| `interface gpon 0/1` y `display ont optical-info 0 all` | [Notas sobre MA5800](https://blog.csdn.net/qq_24037197/article/details/147490016); formato de ntc-templates | No |

Los textos de error que reconoce `find_error` salen de la [lista de errores](https://github.com/miaolink/allinpol-skills/blob/main/HUAWEI-OLT-ERROR-DATABASE.md) de la misma referencia, observada en una MA5800-X7 con V100R018 SPH507.
