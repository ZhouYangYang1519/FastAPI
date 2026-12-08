"""
Fixtures compartidas por todos los tests.

Una fixture es una función que prepara algo que los tests necesitan
(un cliente HTTP, un token...). pytest las inyecta por nombre.
"""

import os
import tempfile
import uuid

# Las claves EC de los tests se generan en una carpeta temporal, así no
# tocamos las de la carpeta claves/ del proyecto. Debe hacerse ANTES de
# importar la app, porque las claves se cargan al importar app.claves.
os.environ.setdefault("CARPETA_CLAVES", tempfile.mkdtemp(prefix="claves-test-"))

import pytest
from fastapi.testclient import TestClient

from app import db
from app.idempotencia import almacen
from app.main import app


@pytest.fixture(autouse=True)
def estado_limpio(tmp_path, monkeypatch):
    """Prepara un entorno independiente para cada prueba."""

    # 1. Crear una ruta temporal para la base de datos de pruebas.
    ruta_test = tmp_path / "test_idempotencia.sqlite3"

    # 2. Redirigir el almacén hacia la base de datos temporal.
    monkeypatch.setattr(almacen, "ruta_db", ruta_test)

    # 3. Crear la tabla en la base de datos temporal.
    almacen._inicializar_db()

    # 4. Reiniciar los datos de libros y pedidos.
    db.reiniciar()

    # 5. Garantizar que el almacén de pruebas esté vacío.
    almacen.vaciar()

    # 6. Ejecutar la prueba.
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
