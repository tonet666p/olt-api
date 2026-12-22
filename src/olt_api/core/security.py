"""Cifrado de las credenciales de las OLTs, contraseñas de usuario y tokens de sesión."""

import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from cryptography.exceptions import InvalidKey
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from pydantic import SecretStr


class CredentialCipher:
    def __init__(self, key: SecretStr) -> None:
        self._fernet = Fernet(key.get_secret_value())

    def encrypt(self, secret: SecretStr) -> str:
        return self._fernet.encrypt(secret.get_secret_value().encode()).decode()

    def decrypt(self, token: str) -> SecretStr:
        return SecretStr(self._fernet.decrypt(token.encode()).decode())


def hash_password(password: SecretStr) -> str:
    """Argon2id con el mínimo que recomienda OWASP. Es lento a propósito: usa un hilo."""
    kdf = Argon2id(salt=os.urandom(16), length=32, iterations=2, lanes=1, memory_cost=19 * 1024)
    return kdf.derive_phc_encoded(password.get_secret_value().encode())


def verify_password(password: SecretStr, password_hash: str) -> bool:
    try:
        Argon2id.verify_phc_encoded(password.get_secret_value().encode(), password_hash)
    except InvalidKey:
        return False
    return True


@dataclass(frozen=True)
class TokenClaims:
    user_id: int
    token_version: int


class TokenIssuer:
    """Emite y lee los JWT de sesión. El rol no va dentro: se lee de la base en cada petición."""

    def __init__(self, key: SecretStr, lifetime: timedelta) -> None:
        self._key = key.get_secret_value()
        self.lifetime = lifetime

    def issue(self, claims: TokenClaims) -> str:
        now = datetime.now(UTC)
        payload = {
            "sub": str(claims.user_id),
            "ver": claims.token_version,
            "iat": now,
            "exp": now + self.lifetime,
        }
        return jwt.encode(payload, self._key, algorithm="HS256")

    def read(self, token: str) -> TokenClaims | None:
        """Devuelve ``None`` si el token venció o no lo emitió esta API."""
        try:
            payload = jwt.decode(
                token,
                self._key,
                algorithms=["HS256"],
                options={"require": ["sub", "ver", "exp"]},
            )
        except jwt.InvalidTokenError:
            return None
        return TokenClaims(user_id=int(payload["sub"]), token_version=payload["ver"])
