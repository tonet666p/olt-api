"""Contraseñas, tokens y roles, sin base de datos."""

from datetime import timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from olt_api.core.config import Settings
from olt_api.core.security import TokenClaims, TokenIssuer, hash_password, verify_password
from olt_api.main import create_app
from olt_api.schemas.users import UserCreate

KEY = SecretStr("k" * 32)
CLAIMS = TokenClaims(user_id=7, token_version=2)
PUBLIC = {("/health", "get"), ("/api/v1/auth/token", "post")}


def test_passwords_are_hashed_with_argon2id_and_a_random_salt() -> None:
    password = SecretStr("contraseña ñandú")
    first, second = hash_password(password), hash_password(password)
    assert first.startswith("$argon2id$")
    assert first != second
    assert verify_password(password, first)
    assert not verify_password(SecretStr("otra"), first)


def test_a_token_returns_what_it_was_issued_for() -> None:
    issuer = TokenIssuer(KEY, timedelta(minutes=1))
    assert issuer.read(issuer.issue(CLAIMS)) == CLAIMS


@pytest.mark.parametrize(
    "token",
    [
        TokenIssuer(KEY, timedelta(minutes=-1)).issue(CLAIMS),
        TokenIssuer(SecretStr("x" * 32), timedelta(minutes=1)).issue(CLAIMS),
        jwt.encode({"sub": "7", "ver": 2, "exp": 9999999999}, "", algorithm="none"),
        jwt.encode({"sub": "7", "ver": 2}, KEY.get_secret_value(), algorithm="HS256"),
        "no-es-un-token",
    ],
    ids=["vencido", "otra_clave", "sin_firma", "sin_vencimiento", "basura"],
)
def test_an_untrusted_token_is_rejected(token: str) -> None:
    assert TokenIssuer(KEY, timedelta(minutes=1)).read(token) is None


def test_a_short_signing_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, jwt_key=SecretStr("corta"))


def test_every_route_except_health_and_login_requires_a_token() -> None:
    schema = TestClient(create_app(Settings(_env_file=None))).get("/openapi.json").json()
    unprotected = {
        (path, method)
        for path, methods in schema["paths"].items()
        for method, operation in methods.items()
        if not operation.get("security")
    }
    assert unprotected == PUBLIC


@pytest.mark.parametrize("username", ["Ana@Example.com", "  ana@example.com "])
def test_usernames_are_normalized(username: str) -> None:
    user = UserCreate(username=username, role="viewer", password=SecretStr("x" * 12))
    assert user.username == "ana@example.com"


@pytest.mark.parametrize("username", ["ab", "ana maría", "ana\n", "ana\x00b", "-ana", "ñandu"])
def test_invalid_usernames_are_rejected(username: str) -> None:
    # Los espacios y saltos de los extremos se quitan, así que se prueban dentro del nombre.
    with pytest.raises(ValidationError):
        UserCreate(
            username=username.replace("\n", "\nb"), role="viewer", password=SecretStr("x" * 12)
        )
