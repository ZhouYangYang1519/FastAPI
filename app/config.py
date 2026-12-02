"""
Configuración de la aplicación.

En un proyecto real estos valores vendrían de variables de entorno
(o de un gestor de secretos). Aquí leemos de variables de entorno
con valores por defecto pensados SOLO para desarrollo.
"""

import os

# Clave con la que se firman los JWT. ¡Nunca la subas a un repositorio en producción!
# Puedes generar una segura con:  python -c "import secrets; print(secrets.token_hex(32))"
SECRET_KEY: str = os.getenv("SECRET_KEY", "clave-de-desarrollo-cambiala-en-produccion")

# Algoritmo de firma del token. HS256 = HMAC + SHA-256 (clave simétrica).
ALGORITHM: str = "HS256"

# Minutos que dura un token antes de caducar.
ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))

# Segundos que guardamos una respuesta asociada a una Idempotency-Key.
# Stripe, por ejemplo, las guarda 24 horas.
IDEMPOTENCY_TTL_SECONDS: int = int(os.getenv("IDEMPOTENCY_TTL_SECONDS", str(24 * 60 * 60)))
