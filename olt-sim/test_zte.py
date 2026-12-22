"""Prueba de Netmiko contra la OLT ZTE C320 simulada (SIMNOS, plataforma zte_c320)."""
from netmiko import ConnectHandler

olt = {
    "device_type": "zte_zxros",
    "host": "127.0.0.1",
    "port": 6001,
    "username": "admin",
    "password": "admin",
}

with ConnectHandler(**olt) as conn:
    print("Prompt:", conn.find_prompt())

    for cmd in [
        "show card",
        "show gpon onu uncfg",
        "show gpon onu state gpon-olt_1/1/1",
        "show pon power attenuation gpon-onu_1/1/1:1",
    ]:
        print(f"\n### {cmd}")
        print(conn.send_command(cmd))

    # Alta de la ONU ZTEGC8B71234 como ONU 2 del puerto 1/1/1
    salida = conn.send_config_set(
        [
            "interface gpon-olt_1/1/1",
            "onu 2 type ZTE-F660 sn ZTEGC8B71234",
            "exit",
            "interface gpon-onu_1/1/1:2",
            "name cliente-prueba",
            "tcont 1 profile 1G",
            "gemport 1 tcont 1",
            "service-port 1 vport 1 user-vlan 100 vlan 100",
            "exit",
            "pon-onu-mng gpon-onu_1/1/1:2",
            "service 1 gemport 1 vlan 100",
        ]
    )
    print("\n### alta de ONU\n" + salida)
    print("\n### write\n" + conn.save_config())
