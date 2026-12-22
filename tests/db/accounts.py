"""Inicio de sesión para las pruebas."""

from fastapi.testclient import TestClient

PASSWORD = "una-clave-de-prueba"  # noqa: S105


def log_in(client: TestClient, username: str, password: str = PASSWORD) -> dict[str, str]:
    """Devuelve las cabeceras de una sesión nueva."""
    response = client.post("/api/v1/auth/token", data={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
