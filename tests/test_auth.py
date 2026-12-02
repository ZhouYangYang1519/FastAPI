"""Tests de autenticación con JWT firmados con RS256 (rama `asimetrica`)."""

import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth import CLAVE_PRIVADA, CLAVE_PUBLICA, KID


def test_login_correcto_devuelve_token(client):
    resp = client.post("/auth/token", data={"username": "ana", "password": "ana123"})
    assert resp.status_code == 200
    cuerpo = resp.json()
    assert cuerpo["token_type"] == "bearer"
    # Con la clave PÚBLICA podemos verificar y leer el token
    payload = jwt.decode(cuerpo["access_token"], CLAVE_PUBLICA, algorithms=["RS256"])
    assert payload["sub"] == "ana"
    assert payload["rol"] == "cliente"


def test_cabecera_del_token_indica_algoritmo_y_kid(client):
    token = client.post("/auth/token", data={"username": "ana", "password": "ana123"}).json()["access_token"]
    cabecera = jwt.get_unverified_header(token)
    assert cabecera["alg"] == "RS256"
    assert cabecera["kid"] == KID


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


def test_token_firmado_con_otra_clave_privada_da_401(client):
    """Un atacante genera SU PROPIO par de claves: su firma no cuadra con nuestra pública."""
    clave_atacante = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    falso = jwt.encode({"sub": "admin", "rol": "admin"}, clave_atacante, algorithm="RS256")
    resp = client.get("/auth/yo", headers={"Authorization": f"Bearer {falso}"})
    assert resp.status_code == 401


def test_con_la_clave_publica_no_se_puede_firmar():
    """La clave pública solo verifica: la librería se niega a firmar con ella."""
    with pytest.raises(Exception):
        jwt.encode({"sub": "admin"}, CLAVE_PUBLICA, algorithm="RS256")


def test_ataque_confusion_de_algoritmo_falla(client):
    """
    El atacante firma con HS256 usando nuestra clave PÚBLICA como secreto.
    Si el servidor aceptara HS256, verificaría con esa misma clave pública
    y el token falso sería válido. Como solo aceptamos RS256, se rechaza.
    """
    def b64(datos: bytes) -> str:
        return base64.urlsafe_b64encode(datos).decode().rstrip("=")

    # Lo construimos "a mano" porque PyJWT, sabiamente, se niega a usar
    # una clave PEM como secreto HMAC.
    cabecera = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    cuerpo = b64(json.dumps({"sub": "admin", "rol": "admin",
                             "exp": 9999999999}).encode())
    firma = b64(hmac.new(CLAVE_PUBLICA, f"{cabecera}.{cuerpo}".encode(),
                         hashlib.sha256).digest())
    falso = f"{cabecera}.{cuerpo}.{firma}"

    resp = client.get("/auth/yo", headers={"Authorization": f"Bearer {falso}"})
    assert resp.status_code == 401


def test_token_caducado_da_401(client):
    caducado = jwt.encode(
        {"sub": "ana", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        CLAVE_PRIVADA, algorithm="RS256")
    resp = client.get("/auth/yo", headers={"Authorization": f"Bearer {caducado}"})
    assert resp.status_code == 401


def test_jwks_publica_la_clave_y_permite_verificar(client, cabeceras_ana):
    """Otro servicio descarga el JWKS y verifica nuestro token sin conocer la privada."""
    jwks = client.get("/.well-known/jwks.json").json()
    assert len(jwks["keys"]) == 1
    jwk = jwks["keys"][0]
    assert jwk["kty"] == "RSA" and jwk["kid"] == KID and jwk["alg"] == "RS256"
    assert "d" not in jwk  # "d" es el exponente PRIVADO: nunca debe publicarse

    clave_publica = jwt.PyJWK(jwk).key
    token = cabeceras_ana["Authorization"].removeprefix("Bearer ")
    assert jwt.decode(token, clave_publica, algorithms=["RS256"])["sub"] == "ana"


def test_la_clave_privada_es_realmente_privada():
    privada = serialization.load_pem_private_key(CLAVE_PRIVADA, password=None)
    assert privada.key_size == 2048
    assert b"PRIVATE KEY" in CLAVE_PRIVADA and b"PRIVATE" not in CLAVE_PUBLICA


def test_cliente_no_puede_crear_libros_403(client, cabeceras_ana):
    libro = {"titulo": "X", "autor": "Y", "isbn": "1234567890", "precio": 1, "stock": 1}
    resp = client.post("/libros", json=libro, headers=cabeceras_ana)
    assert resp.status_code == 403
