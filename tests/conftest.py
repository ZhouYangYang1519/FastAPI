"""
Fixtures compartidas por todos los tests.

Una fixture es una función que prepara algo que los tests necesitan
(un cliente HTTP, un token...). pytest las inyecta por nombre.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app import db
from app.idempotencia import almacen
from app.main import app


@pytest.fixture(autouse=True)
def estado_limpio():
    """Antes de CADA test: base de datos inicial y almacén vacío."""
    db.reiniciar()
    almacen.vaciar()
    yield


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def obtener_token(client: TestClient, username: str, password: str) -> str:
    resp = client.post("/auth/token", data={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.fixture
def cabeceras_admin(client) -> dict:
    return {"Authorization": f"Bearer {obtener_token(client, 'admin', 'admin123')}"}


@pytest.fixture
def cabeceras_ana(client) -> dict:
    return {"Authorization": f"Bearer {obtener_token(client, 'ana', 'ana123')}"}


@pytest.fixture
def cabeceras_luis(client) -> dict:
    return {"Authorization": f"Bearer {obtener_token(client, 'luis', 'luis123')}"}


@pytest.fixture
def nueva_clave() -> str:
    """Una Idempotency-Key nueva, como haría un cliente real."""
    return str(uuid.uuid4())
