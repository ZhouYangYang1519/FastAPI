"""Tests de autenticación con JWT."""

from datetime import datetime, timedelta, timezone

import jwt

from app import config


def test_login_correcto_devuelve_token(client):
    resp = client.post("/auth/token", data={"username": "ana", "password": "ana123"})
    assert resp.status_code == 200
    cuerpo = resp.json()
    assert cuerpo["token_type"] == "bearer"
    # El payload de un JWT se puede leer (¡no está cifrado!)
    payload = jwt.decode(cuerpo["access_token"], config.SECRET_KEY,
                         algorithms=[config.ALGORITHM])
    assert payload["sub"] == "ana"
    assert payload["rol"] == "cliente"


def test_login_con_contrasena_incorrecta_da_401(client):
    resp = client.post("/auth/token", data={"username": "ana", "password": "mal"})
    assert resp.status_code == 401


def test_login_usuario_inexistente_da_401(client):
    resp = client.post("/auth/token", data={"username": "nadie", "password": "x"})
    assert resp.status_code == 401


def test_endpoint_protegido_sin_token_da_401(client):
    assert client.get("/auth/yo").status_code == 401
    assert client.get("/pedidos").status_code == 401


def test_endpoint_protegido_con_token_funciona(client, cabeceras_ana):
    resp = client.get("/auth/yo", headers=cabeceras_ana)
    assert resp.status_code == 200
    assert resp.json()["username"] == "ana"


def test_token_manipulado_da_401(client, cabeceras_ana):
    # Cambiamos un carácter de la firma: la verificación debe fallar
    token = cabeceras_ana["Authorization"].removeprefix("Bearer ")
    manipulado = token[:-2] + ("AA" if token[-2:] != "AA" else "BB")
    resp = client.get("/auth/yo", headers={"Authorization": f"Bearer {manipulado}"})
    assert resp.status_code == 401


def test_token_firmado_con_otra_clave_da_401(client):
    falso = jwt.encode({"sub": "admin", "rol": "admin"}, "otra-clave-secreta-que-no-es-la-del-servidor", algorithm="HS256")
    resp = client.get("/auth/yo", headers={"Authorization": f"Bearer {falso}"})
    assert resp.status_code == 401


def test_token_caducado_da_401(client):
    caducado = jwt.encode(
        {"sub": "ana", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        config.SECRET_KEY, algorithm=config.ALGORITHM)
    resp = client.get("/auth/yo", headers={"Authorization": f"Bearer {caducado}"})
    assert resp.status_code == 401


def test_cliente_no_puede_crear_libros_403(client, cabeceras_ana):
    libro = {"titulo": "X", "autor": "Y", "isbn": "1234567890", "precio": 1, "stock": 1}
    resp = client.post("/libros", json=libro, headers=cabeceras_ana)
    assert resp.status_code == 403
