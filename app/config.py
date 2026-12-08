"""
Configuración de la aplicación.
Firma asimétrica ES256 y persistencia SQLite.
"""

import os
from pathlib import Path


# Algoritmo de firma JWT.
# ES256: ECDSA con curva P-256 y SHA-256.
ALGORITHM: str = "ES256"


# Directorio donde se almacenan las claves.
CARPETA_CLAVES: Path = Path(
    os.getenv(
        "CARPETA_CLAVES",
        Path(__file__).parent.parent / "claves"
    )
)


# Rutas de las claves EC.
RUTA_CLAVE_PRIVADA: Path = CARPETA_CLAVES / "privada_ec.pem"
RUTA_CLAVE_PUBLICA: Path = CARPETA_CLAVES / "publica_ec.pem"


# Tiempo de validez del Access Token (30 minutos).
ACCESS_TOKEN_EXPIRE_MINUTES: int = int(
    os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
)


# Tiempo de validez de las claves de idempotencia (24 horas).
IDEMPOTENCY_TTL_SECONDS: int = int(
    os.getenv("IDEMPOTENCY_TTL_SECONDS", str(24 * 60 * 60))
)


# Ruta de la base de datos SQLite.
RUTA_DB_IDEMPOTENCIA: Path = Path(
    os.getenv(
        "RUTA_DB_IDEMPOTENCIA",
        Path(__file__).parent.parent / "idempotencia.sqlite3"
    )
)


# ---------------------------------------------------------------------------
# Configuración del Refresh Token.
# ---------------------------------------------------------------------------

# Tiempo de validez del Refresh Token (7 días por defecto).
REFRESH_TOKEN_EXPIRE_DAYS: int = int(
    os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7")
)


