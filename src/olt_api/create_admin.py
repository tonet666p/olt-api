"""Crea el primer administrador, o le devuelve el acceso si perdió su contraseña.

Se ejecuta en el servidor: ``uv run python -m olt_api.create_admin NOMBRE``.
"""

import argparse
import asyncio
import getpass
import sys

from pydantic import SecretStr, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.core.config import Settings, get_settings
from olt_api.db.engine import create_engine
from olt_api.schemas.users import UserCreate
from olt_api.services import users


async def create_admin(settings: Settings, data: UserCreate) -> bool:
    engine = create_engine(settings.database_url)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return await users.ensure_admin(session, data)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Crea o recupera un administrador.")
    parser.add_argument("username", help="nombre de usuario")
    username = parser.parse_args().username
    # Se pide aparte para que no quede en el historial de la terminal.
    password = getpass.getpass("Contraseña (mínimo 12 caracteres): ")
    if getpass.getpass("Repítela: ") != password:
        sys.exit("Las contraseñas no coinciden.")
    try:
        data = UserCreate(username=username, role="admin", password=SecretStr(password))
    except ValidationError as exc:
        # Sin mostrar el error original: incluye lo que se escribió.
        fields = {"username": "el nombre de usuario", "password": "la contraseña"}
        invalid = " y ".join(fields[str(error["loc"][0])] for error in exc.errors())
        sys.exit(f"No es válido: {invalid}.")
    created = asyncio.run(create_admin(get_settings(), data))
    print("Administrador creado." if created else "Acceso de administrador restablecido.")


if __name__ == "__main__":
    main()
