"""
Configuración de la aplicación (rama `asimetrica`: firma RS256).

En un proyecto real estos valores vendrían de variables de entorno
(o de un gestor de secretos). Aquí leemos de variables de entorno
con valores por defecto pensados SOLO para desarrollo.
"""

import os
from pathlib import Path

# Algoritmo de firma del token.
# RS256 = firma RSA + SHA-256 (criptografía ASIMÉTRICA):
#   - se FIRMA con la clave PRIVADA (solo la tiene este servidor)
#   - se VERIFICA con la clave PÚBLICA (se puede repartir a quien quiera)
# Compáralo con la rama `simetrica`, que usa HS256 y una única SECRET_KEY.
ALGORITHM: str = "RS256"

# Dónde están las claves. La carpeta claves/ está en .gitignore:
# ¡una clave privada NUNCA se sube a un repositorio!
CARPETA_CLAVES: Path = Path(os.getenv("CARPETA_CLAVES", Path(__file__).parent.parent / "claves"))
RUTA_CLAVE_PRIVADA: Path = CARPETA_CLAVES / "privada.pem"
RUTA_CLAVE_PUBLICA: Path = CARPETA_CLAVES / "publica.pem"

# Minutos que dura un token antes de caducar.
ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))

# Segundos que guardamos una respuesta asociada a una Idempotency-Key.
# Stripe, por ejemplo, las guarda 24 horas.
IDEMPOTENCY_TTL_SECONDS: int = int(os.getenv("IDEMPOTENCY_TTL_SECONDS", str(24 * 60 * 60)))
