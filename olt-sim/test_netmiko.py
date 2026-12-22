"""Prueba de Netmiko contra la OLT simulada (SIMNOS, huawei_smartax)."""
from netmiko import ConnectHandler

olt = {
    "device_type": "huawei_smartax",
    "host": "127.0.0.1",
    "port": 6000,
    "username": "admin",
    "password": "admin",
}

with ConnectHandler(**olt) as conn:
    print("Prompt:", conn.find_prompt())

    for cmd in ["display version", "display board", "display ont autofind all"]:
        print(f"\n### {cmd}")
        print(conn.send_command(cmd))

    # En Huawei se entra a "config" desde el modo enable (prompt #)
    conn.enable()

    # Autorizar una ONU (en el simulador solo devuelve una respuesta fija)
    salida = conn.send_config_set(
        [
            "interface gpon 0/0",
            'ont add 0 sn-auth "48575443A1B2C3D4" omci ont-lineprofile-id 10 '
            'ont-srvprofile-id 10 desc "cliente-prueba"',
            "quit",
        ],
        exit_config_mode=True,
    )
    print("\n### ont add\n" + salida)
