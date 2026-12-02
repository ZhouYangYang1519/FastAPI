"""
Genera (o regenera) el par de claves RSA que usa la API para firmar tokens.

Uso:
    uv run python scripts/generar_claves.py

¡Ojo! Al regenerar las claves, todos los tokens emitidos antes dejan de
ser válidos (se firmaron con la clave privada antigua).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402
from app.claves import generar_par_claves  # noqa: E402

if __name__ == "__main__":
    generar_par_claves(config.RUTA_CLAVE_PRIVADA, config.RUTA_CLAVE_PUBLICA)
    print(f"✔ Clave privada: {config.RUTA_CLAVE_PRIVADA}  (¡no la compartas!)")
    print(f"✔ Clave pública: {config.RUTA_CLAVE_PUBLICA}  (puedes repartirla)")
    print()
    print(config.RUTA_CLAVE_PUBLICA.read_text())
