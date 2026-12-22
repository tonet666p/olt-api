"""Cifrado de las credenciales de las OLTs."""

from cryptography.fernet import Fernet
from pydantic import SecretStr


class CredentialCipher:
    def __init__(self, key: SecretStr) -> None:
        self._fernet = Fernet(key.get_secret_value())

    def encrypt(self, secret: SecretStr) -> str:
        return self._fernet.encrypt(secret.get_secret_value().encode()).decode()

    def decrypt(self, token: str) -> SecretStr:
        return SecretStr(self._fernet.decrypt(token.encode()).decode())
