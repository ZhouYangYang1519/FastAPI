"""Tests de autenticación con JWT firmados con ES256 (rama `asimetrica`)."""

import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.auth import CLAVE_PRIVADA, CLAVE_PUBLICA, KID


def test_login_correcto_devuelve_token(client):
    resp = client.post("/auth/token", data={"username": "ana", "password": "ana123"})
    assert resp.status_code == 200
    cuerpo = resp.json()
    assert cuerpo["token_type"] == "bearer"
    # Con la clave PÚBLICA podemos verificar y leer el token
    payload = jwt.decode(cuerpo["access_token"], CLAVE_PUBLICA, algorithms=["ES256"])
    assert payload["sub"] == "ana"
    assert payload["rol"] == "cliente"


def test_cabecera_del_token_indica_algoritmo_y_kid(client):
    token = client.post("/auth/token", data={"username": "ana", "password": "ana123"}).json()["access_token"]
    cabecera = jwt.get_unverified_header(token)
    assert cabecera["alg"] == "ES256"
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
    clave_atacante = ec.generate_private_key(ec.SECP256R1())
    falso = jwt.encode({"sub": "admin", "rol": "admin"}, clave_atacante, algorithm="ES256")
    resp = client.get("/auth/yo", headers={"Authorization": f"Bearer {falso}"})
    assert resp.status_code == 401


def test_con_la_clave_publica_no_se_puede_firmar():
    """La clave pública solo verifica: la librería se niega a firmar con ella."""
    with pytest.raises(Exception):
        jwt.encode({"sub": "admin"}, CLAVE_PUBLICA, algorithm="ES256")


def test_ataque_confusion_de_algoritmo_falla(client):
    """
    El atacante firma con HS256 usando nuestra clave PÚBLICA como secreto.
    Si el servidor aceptara HS256, verificaría con esa misma clave pública
    y el token falso sería válido. Como solo aceptamos ES256, se rechaza.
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
        CLAVE_PRIVADA, algorithm="ES256")
    resp = client.get("/auth/yo", headers={"Authorization": f"Bearer {caducado}"})
    assert resp.status_code == 401






def test_jwks_publica_la_clave_y_permite_verificar(
    client, cabeceras_ana
):
    """Verifica el token ES256 utilizando únicamente la clave pública."""

    # 1. Obtener las claves públicas del endpoint JWKS.
    jwks = client.get("/.well-known/jwks.json").json()

    assert len(jwks["keys"]) == 1

    jwk = jwks["keys"][0]

    # 2. Comprobar el tipo de clave, la curva y el algoritmo.
    assert jwk["kty"] == "EC"
    assert jwk["crv"] == "P-256"
    assert jwk["kid"] == KID
    assert jwk["alg"] == "ES256"

    # 3. Comprobar las coordenadas públicas.
    assert "x" in jwk
    assert "y" in jwk

    # 4. La clave privada nunca debe publicarse.
    assert "d" not in jwk

    # 5. Reconstruir la clave pública desde el JWK.
    clave_publica = jwt.PyJWK(jwk).key

    # 6. Verificar el token utilizando la clave pública.
    token = cabeceras_ana["Authorization"].removeprefix("Bearer ")

    assert jwt.decode(
        token,
        clave_publica,
        algorithms=["ES256"]
    )["sub"] == "ana"







def test_la_clave_privada_es_realmente_privada():
    privada = serialization.load_pem_private_key(CLAVE_PRIVADA, password=None)
    assert privada.key_size == 256
    assert b"PRIVATE KEY" in CLAVE_PRIVADA and b"PRIVATE" not in CLAVE_PUBLICA


def test_cliente_no_puede_crear_libros_403(client, cabeceras_ana):
    libro = {"titulo": "X", "autor": "Y", "isbn": "1234567890", "precio": 1, "stock": 1}
    resp = client.post("/libros", json=libro, headers=cabeceras_ana)
    assert resp.status_code == 403




def test_tamano_claves_y_firma_es256(client):
    """Comprueba el tamaño de las claves y de la firma ES256."""

    # 1. Cargar las claves.
    privada = serialization.load_pem_private_key(
        CLAVE_PRIVADA, password=None
    )

    publica = serialization.load_pem_public_key(
        CLAVE_PUBLICA
    )

    # 2. Comprobar el tamaño de las claves EC.
    assert privada.key_size == 256
    assert publica.key_size == 256

    # 3. Obtener un JWT válido.
    token = client.post(
        "/auth/token",
        data={"username": "ana", "password": "ana123"}
    ).json()["access_token"]

    # 4. Extraer y decodificar la firma del JWT.
    firma_b64 = token.split(".")[2]

    firma = base64.urlsafe_b64decode(
        firma_b64 + "=" * (-len(firma_b64) % 4)
    )

    # 5. ES256 genera una firma JWT de 64 bytes.
    assert len(firma) == 64

    # 6. Mostrar los tamaños obtenidos.
    print(f"\nClave privada PEM: {len(CLAVE_PRIVADA)} bytes")
    print(f"Clave pública PEM: {len(CLAVE_PUBLICA)} bytes")
    print(f"Firma ES256: {len(firma)} bytes")


def test_login_devuelve_dos_tokens(client):
    """Comprueba que el login devuelve Access y Refresh Token."""

    resp = client.post(
        "/auth/token",
        data={"username": "ana", "password": "ana123"}
    )

    assert resp.status_code == 200

    cuerpo = resp.json()

    # Comprobar que existen ambos tokens.
    assert "access_token" in cuerpo
    assert "refresh_token" in cuerpo

    # Verificar que los tokens tienen tipos diferentes.
    access = jwt.decode(
        cuerpo["access_token"],
        CLAVE_PUBLICA,
        algorithms=["ES256"]
    )

    refresh = jwt.decode(
        cuerpo["refresh_token"],
        CLAVE_PUBLICA,
        algorithms=["ES256"]
    )

    assert access["tipo"] == "access"
    assert refresh["tipo"] == "refresh"
    assert access["sub"] == refresh["sub"] == "ana"


def test_refresh_genera_access_token(client):
    """Renueva el acceso sin volver a introducir la contraseña."""

    # 1. Iniciar sesión.
    login = client.post(
        "/auth/token",
        data={"username": "ana", "password": "ana123"}
    ).json()

    # 2. Solicitar un nuevo Access Token.
    resp = client.post(
        "/auth/refresh",
        json={"refresh_token": login["refresh_token"]}
    )

    assert resp.status_code == 200

    nuevo_token = resp.json()["access_token"]

    # 3. Acceder a un endpoint protegido con el token renovado.
    resultado = client.get(
        "/auth/yo",
        headers={"Authorization": f"Bearer {nuevo_token}"}
    )

    assert resultado.status_code == 200
    assert resultado.json()["username"] == "ana"



def test_refresh_no_permite_acceder_a_endpoints(client):
    """Un Refresh Token no puede utilizarse como Access Token."""

    login = client.post(
        "/auth/token",
        data={"username": "ana", "password": "ana123"}
    ).json()

    # Intentar acceder utilizando el tipo de token incorrecto.
    resp = client.get(
        "/auth/yo",
        headers={
            "Authorization": f"Bearer {login['refresh_token']}"
        }
    )

    assert resp.status_code == 401


def test_access_token_no_permite_renovar(client):
    """Un Access Token no puede utilizarse como Refresh Token."""

    login = client.post(
        "/auth/token",
        data={"username": "ana", "password": "ana123"}
    ).json()

    # Intentar renovar el acceso con un token incorrecto.
    resp = client.post(
        "/auth/refresh",
        json={"refresh_token": login["access_token"]}
    )

    assert resp.status_code == 401


def test_refresh_token_caducado_da_401(client):
    """Un Refresh Token caducado no permite renovar el acceso."""

    # Generar deliberadamente un token caducado.
    caducado = jwt.encode(
        {
            "sub": "ana",
            "tipo": "refresh",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1)
        },
        CLAVE_PRIVADA,
        algorithm="ES256"
    )

    # Intentar renovar el acceso.
    resp = client.post(
        "/auth/refresh",
        json={"refresh_token": caducado}
    )

    assert resp.status_code == 401


