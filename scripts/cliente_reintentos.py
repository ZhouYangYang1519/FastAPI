"""
Cliente HTTP con reintentos automáticos,
backoff exponencial e Idempotency-Key.
"""

import time
import uuid

import httpx


def crear_pedido_con_reintentos(
    token: str,
    datos: dict,
    max_intentos: int = 5,
    espera_inicial: float = 1.0,
    base_url: str = "http://127.0.0.1:8000",
) -> dict:
    """Envía un pedido y reintenta ante errores transitorios."""

    # Comprobar la configuración de los reintentos.
    if max_intentos < 1:
        raise ValueError("Debe realizarse al menos un intento.")

    # 1. Generar UNA única clave para toda la operación.
    clave = str(uuid.uuid4())

    cabeceras = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": clave,
    }

    # 2. Establecer el tiempo de espera inicial.
    espera = espera_inicial

    with httpx.Client(timeout=5.0) as client:

        # 3. Enviar la petición varias veces si es necesario.
        for intento in range(1, max_intentos + 1):

            try:
                respuesta = client.post(
                    f"{base_url}/pedidos",
                    json=datos,
                    headers=cabeceras,
                )

                # Devolver el pedido si la operación tiene éxito.
                if respuesta.status_code == 201:
                    return respuesta.json()

                # Reintentar únicamente ante errores transitorios
                # o cuando la misma petición sigue en proceso.
                en_proceso = (
                    respuesta.status_code == 409
                    and "en curso" in respuesta.text
                )

                if respuesta.status_code not in (
                    500, 502, 503, 504
                ) and not en_proceso:
                    respuesta.raise_for_status()
                    raise RuntimeError("Respuesta inesperada.")

                # No realizar más intentos si se alcanza el límite.
                if intento == max_intentos:
                    respuesta.raise_for_status()

            except httpx.TransportError:
                # Reintentar ante errores de conexión o timeout.
                if intento == max_intentos:
                    raise

            # 4. Esperar antes de volver a enviar la petición.
            time.sleep(espera)

            # 5. Duplicar el tiempo de espera.
            espera *= 2

    raise RuntimeError("No se pudo completar el pedido.")