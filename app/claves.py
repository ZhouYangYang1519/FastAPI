"""
Gestión del par de claves RSA (solo en la rama `asimetrica`).

Criptografía asimétrica en dos frases:
  - La clave PRIVADA firma. Quien la tiene puede emitir tokens.
  - La clave PÚBLICA verifica. Se puede publicar sin riesgo: con ella
    se comprueba una firma, pero NO se puede crear una nueva.

Las claves se guardan en formato PEM (texto Base64 entre líneas
-----BEGIN ...----- y -----END ...-----). Ábrelas con un editor y míralas.
"""

import base64
import hashlib
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app import config


def generar_par_claves(ruta_privada: Path, ruta_publica: Path) -> None:
    """Genera un par RSA de 2048 bits y lo guarda en dos ficheros PEM."""
    # 65537 es el exponente público estándar; 2048 bits es el mínimo recomendado hoy.
    privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    ruta_privada.parent.mkdir(parents=True, exist_ok=True)
    ruta_privada.write_bytes(privada.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        # En producción la cifraríamos con una contraseña o la guardaríamos
        # en un gestor de secretos (AWS KMS, Vault...).
        encryption_algorithm=serialization.NoEncryption(),
    ))
    ruta_privada.chmod(0o600)  # solo el propietario puede leerla

    ruta_publica.write_bytes(privada.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ))


def cargar_claves() -> tuple[bytes, bytes]:
    """
    Devuelve (privada_pem, publica_pem).

    Si todavía no existen, las genera. Es cómodo para clase; en producción
    las claves se crean una vez, de forma controlada, y no "al vuelo".
    """
    if not config.RUTA_CLAVE_PRIVADA.exists():
        print(f"🔑 Generando par de claves RSA en {config.CARPETA_CLAVES}/")
        generar_par_claves(config.RUTA_CLAVE_PRIVADA, config.RUTA_CLAVE_PUBLICA)
    return config.RUTA_CLAVE_PRIVADA.read_bytes(), config.RUTA_CLAVE_PUBLICA.read_bytes()


def calcular_kid(publica_pem: bytes) -> str:
    """
    Identificador de la clave ("key id"): un resumen SHA-256 de la clave pública.

    Va en la cabecera de cada JWT para que quien verifique sepa qué clave
    pública usar (útil cuando se rotan claves y conviven varias).
    """
    resumen = hashlib.sha256(publica_pem).digest()
    return base64.urlsafe_b64encode(resumen[:12]).decode().rstrip("=")

