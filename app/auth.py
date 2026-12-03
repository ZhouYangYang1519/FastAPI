"""
Autenticación con tokens JWT siguiendo el flujo OAuth2 "password".

Flujo completo:
  1. El cliente envía usuario y contraseña a POST /auth/token
     (como formulario, tal y como dice el estándar OAuth2).
  2. Si son correctos, la API devuelve un JWT firmado con su CLAVE PRIVADA
     (rama `asimetrica`, algoritmo RS256).
  3. En cada petición protegida el cliente envía la cabecera:
         Authorization: Bearer <token>
  4. La API verifica la firma con la CLAVE PÚBLICA y la caducidad. No necesita
     guardar sesiones: toda la información va dentro del propio token
     (por eso se dice que JWT es "stateless").

Un JWT tiene tres partes separadas por puntos: cabecera.payload.firma
El payload NO está cifrado, solo firmado: cualquiera puede leerlo
(pruébalo en https://jwt.io), pero nadie puede modificarlo sin la clave privada.
¡No metas datos sensibles en el payload!
"""

from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from cryptography.hazmat.primitives import serialization
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jwt.algorithms import RSAAlgorithm
from pwdlib import PasswordHash

from app import config
from app.claves import calcular_kid, cargar_claves
from app.schemas import Token, Usuario

router = APIRouter(prefix="/auth", tags=["Autenticación"])

# Algoritmo recomendado para guardar contraseñas (Argon2).
# Nunca guardes contraseñas en texto plano ni con MD5/SHA1.
password_hash = PasswordHash.recommended()

# Par de claves RSA: la privada FIRMA, la pública VERIFICA (ver app/claves.py)
CLAVE_PRIVADA, CLAVE_PUBLICA = cargar_claves()
KID = calcular_kid(CLAVE_PUBLICA)

# Le dice a FastAPI dónde se obtiene el token. Además hace que en /docs
# aparezca el botón "Authorize" para probar los endpoints protegidos.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")


# ---------------------------------------------------------------------------
# Usuarios de ejemplo (en un proyecto real estarían en la base de datos)
# ---------------------------------------------------------------------------

USUARIOS: dict[str, dict] = {
    "admin": {
        "username": "admin",
        "nombre": "Administradora",
        "rol": "admin",
        "hashed_password": password_hash.hash("admin123"),
    },
    "ana": {
        "username": "ana",
        "nombre": "Ana Lectora",
        "rol": "cliente",
        "hashed_password": password_hash.hash("ana123"),
    },
    "luis": {
        "username": "luis",
        "nombre": "Luis Lector",
        "rol": "cliente",
        "hashed_password": password_hash.hash("luis123"),
    },
}


def autenticar(username: str, password: str) -> Usuario | None:
    """Devuelve el usuario si las credenciales son correctas, o None."""
    datos = USUARIOS.get(username)
    if datos is None:
        # Calculamos un hash igualmente para tardar lo mismo exista o no el
        # usuario. Así un atacante no puede averiguar qué usuarios existen
        # midiendo el tiempo de respuesta (ataque de "timing").
        password_hash.hash(password)
        return None
    if not password_hash.verify(password, datos["hashed_password"]):
        return None
    return Usuario(**datos)


def crear_token(username: str, rol: str) -> str:
    """Genera un JWT firmado que caduca en ACCESS_TOKEN_EXPIRE_MINUTES."""
    ahora = datetime.now(timezone.utc)
    payload = {
        "sub": username,  # "subject": a quién pertenece el token
        "rol": rol,
        "iat": ahora,     # "issued at": cuándo se emitió
        "exp": ahora + timedelta(minutes=config.ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    # Firmamos con la clave PRIVADA. En la cabecera del JWT añadimos el "kid"
    # para que quien verifique sepa qué clave pública debe usar.
    return jwt.encode(payload, CLAVE_PRIVADA, algorithm=config.ALGORITHM,
                      headers={"kid": KID})


# ---------------------------------------------------------------------------
# Dependencias: FastAPI las ejecuta antes del endpoint
# ---------------------------------------------------------------------------

def usuario_actual(token: Annotated[str, Depends(oauth2_scheme)]) -> Usuario:
    """
    Dependencia que protege un endpoint.

    Si el token falta, es inválido o ha caducado -> 401 Unauthorized.
    """
    error_credenciales = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token inválido o caducado",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        # decode() comprueba la firma (con la clave PÚBLICA) y la caducidad ("exp").
        # IMPORTANTE: fijamos algorithms=["RS256"]. Si aceptáramos también
        # "HS256", un atacante podría firmar con HMAC usando nuestra clave
        # pública como secreto (ataque de "confusión de algoritmo").
        payload = jwt.decode(token, CLAVE_PUBLICA, algorithms=[config.ALGORITHM])
    except jwt.InvalidTokenError:
        raise error_credenciales
    datos = USUARIOS.get(payload.get("sub"))
    if datos is None:
        raise error_credenciales
    return Usuario(**datos)


def solo_admin(usuario: Annotated[Usuario, Depends(usuario_actual)]) -> Usuario:
    """
    Dependencia para endpoints de administración.

    401 = no sé quién eres. 403 = sé quién eres, pero no tienes permiso.
    """
    if usuario.rol != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Se necesita rol admin")
    return usuario


# Alias para escribir menos en los endpoints. Son solo "apodos":
#   def f(usuario: UsuarioActual)
# es EXACTAMENTE lo mismo que
#   def f(usuario: Annotated[Usuario, Depends(usuario_actual)])
# (routers/pedidos.py usa la forma larga para que se vea el Depends).
UsuarioActual = Annotated[Usuario, Depends(usuario_actual)]
Admin = Annotated[Usuario, Depends(solo_admin)]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/token", response_model=Token)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()]) -> Token:
    """
    Intercambia usuario y contraseña por un token de acceso.

    Se envía como formulario (application/x-www-form-urlencoded) con los
    campos `username` y `password`, tal y como define OAuth2.
    """
    usuario = autenticar(form.username, form.password)
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return Token(access_token=crear_token(usuario.username, usuario.rol))


@router.get("/yo", response_model=Usuario)
def quien_soy(usuario: UsuarioActual) -> Usuario:
    """Devuelve el usuario dueño del token. Útil para comprobar que funciona."""
    return usuario


# ---------------------------------------------------------------------------
# Publicación de la clave pública (JWKS)
# ---------------------------------------------------------------------------

router_jwks = APIRouter(tags=["Autenticación"])


@router_jwks.get("/.well-known/jwks.json")
def jwks() -> dict:
    """
    Publica nuestras claves PÚBLICAS en formato JWKS (JSON Web Key Set, RFC 7517).

    Es la ruta estándar donde los proveedores de identidad (Auth0, Keycloak,
    Google...) publican sus claves. Otro servicio puede descargarla y
    verificar nuestros tokens SIN poder fabricarlos. Publicarla es seguro:
    con la clave pública solo se verifica, no se firma.
    """
    clave_publica = serialization.load_pem_public_key(CLAVE_PUBLICA)
    # to_jwk convierte la clave RSA a JSON: "n" (módulo) y "e" (exponente)
    clave = RSAAlgorithm.to_jwk(clave_publica, as_dict=True)
    clave.update({"kid": KID, "use": "sig", "alg": config.ALGORITHM})
    return {"keys": [clave]}
