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
from jwt.algorithms import ECAlgorithm
from pwdlib import PasswordHash

from app import config
from app.claves import calcular_kid, cargar_claves
from app.schemas import (
    Token,
    Usuario,
    SolicitudRefresh,
    TokenRenovado,
)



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
    """Genera un Access Token de corta duración."""

    ahora = datetime.now(timezone.utc)

    # Datos incluidos en el Access Token.
    payload = {
        "sub": username,
        "rol": rol,

        # Identificar el tipo de token.
        "tipo": "access",

        # Fecha de emisión y caducidad.
        "iat": ahora,
        "exp": ahora + timedelta(
            minutes=config.ACCESS_TOKEN_EXPIRE_MINUTES
        ),
    }

    # Firmar el token con la clave privada.
    return jwt.encode(
        payload,
        CLAVE_PRIVADA,
        algorithm=config.ALGORITHM,
        headers={"kid": KID},
    )



def crear_refresh_token(username: str) -> str:
    """Genera un Refresh Token de larga duración."""

    ahora = datetime.now(timezone.utc)

    payload = {
        # Identificar al propietario del token.
        "sub": username,

        # Distinguirlo del Access Token.
        "tipo": "refresh",

        # Fecha de emisión y caducidad.
        "iat": ahora,
        "exp": ahora + timedelta(
            days=config.REFRESH_TOKEN_EXPIRE_DAYS
        ),
    }

    # Firmar el Refresh Token con la clave privada.
    return jwt.encode(
        payload,
        CLAVE_PRIVADA,
        algorithm=config.ALGORITHM,
        headers={"kid": KID},
    )









# ---------------------------------------------------------------------------
# Dependencias: FastAPI las ejecuta antes del endpoint
# ---------------------------------------------------------------------------

def usuario_actual(
    token: Annotated[str, Depends(oauth2_scheme)]
) -> Usuario:
    """Valida el Access Token y recupera al usuario actual."""

    error_credenciales = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token inválido o caducado",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        # 1. Verificar la firma y la caducidad del token.
        payload = jwt.decode(
            token,
            CLAVE_PUBLICA,
            algorithms=[config.ALGORITHM],
            options={"require": ["sub", "exp", "tipo"]},
        )

    except jwt.InvalidTokenError:
        raise error_credenciales

    # 2. Solo permitir Access Tokens en endpoints protegidos.
    if payload.get("tipo") != "access":
        raise error_credenciales

    # 3. Recuperar los datos actuales del usuario.
    datos = USUARIOS.get(payload.get("sub"))

    # 4. Comprobar que el usuario sigue existiendo.
    if datos is None:
        raise error_credenciales

    # 5. Devolver el usuario autenticado.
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
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()]
) -> Token:
    """Autentica al usuario y devuelve ambos tokens."""

    # 1. Comprobar el usuario y la contraseña.
    usuario = autenticar(form.username, form.password)

    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 2. Generar los dos tokens.
    return Token(
        access_token=crear_token(
            usuario.username,
            usuario.rol
        ),
        refresh_token=crear_refresh_token(
            usuario.username
        ),
    )



@router.post("/refresh", response_model=TokenRenovado)
def renovar_token(datos: SolicitudRefresh) -> TokenRenovado:
    """Genera un nuevo Access Token mediante un Refresh Token."""

    error_credenciales = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Refresh Token inválido o caducado",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        # 1. Verificar la firma y la caducidad.
        payload = jwt.decode(
            datos.refresh_token,
            CLAVE_PUBLICA,
            algorithms=[config.ALGORITHM],
            options={"require": ["sub", "exp", "tipo"]},
        )

    except jwt.InvalidTokenError:
        raise error_credenciales

    # 2. Solo aceptar Refresh Tokens.
    if payload.get("tipo") != "refresh":
        raise error_credenciales

    # 3. Recuperar los datos actuales del usuario.
    usuario_datos = USUARIOS.get(payload.get("sub"))

    if usuario_datos is None:
        raise error_credenciales

    usuario = Usuario(**usuario_datos)

    # 4. Generar un nuevo Access Token con el rol actual.
    return TokenRenovado(
        access_token=crear_token(
            usuario.username,
            usuario.rol
        )
    )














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
    """Publica la clave pública EC en formato JWKS."""

    # 1. Cargar la clave pública desde el formato PEM.
    clave_publica = serialization.load_pem_public_key(
        CLAVE_PUBLICA
    )

    # 2. Convertir la clave EC al formato JWK.
    clave = ECAlgorithm.to_jwk(
        clave_publica,
        as_dict=True
    )

    # 3. Añadir los metadatos de la clave.
    clave.update({
        "kid": KID,
        "use": "sig",
        "alg": config.ALGORITHM
    })

    # 4. Publicar el conjunto de claves públicas.
    return {"keys": [clave]}

