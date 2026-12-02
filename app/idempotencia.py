"""
IDEMPOTENCIA
============

Una operación es IDEMPOTENTE si ejecutarla una vez o N veces deja el
servidor en el MISMO estado. Es clave en redes poco fiables: si el cliente
envía una petición, se corta la conexión y no recibe respuesta, no sabe si
el servidor la procesó. Lo natural es REINTENTAR... pero si la operación no
es idempotente, reintentar puede duplicar el efecto (¡dos pedidos, dos cobros!).

Según HTTP (RFC 9110):
  - GET, HEAD, OPTIONS ............ seguros (no cambian nada) => idempotentes
  - PUT, DELETE ................... idempotentes por definición
  - POST, PATCH ................... NO idempotentes en general

Para hacer idempotente un POST se usa la cabecera `Idempotency-Key`
(borrador IETF "The Idempotency-Key HTTP Header Field", popularizada por
Stripe):

  1. El cliente genera una clave única (normalmente un UUID v4) por cada
     OPERACIÓN lógica, y la reutiliza en todos los reintentos de esa operación.
  2. La primera vez, el servidor procesa la petición y GUARDA la respuesta
     asociada a la clave.
  3. Si llega otra petición con la misma clave:
       a) mismo cuerpo  -> devuelve la respuesta guardada SIN volver a ejecutar
                           (cabecera `Idempotent-Replayed: true`).
       b) cuerpo distinto -> 422: el cliente está reutilizando la clave mal.
       c) la primera aún se está procesando -> 409 Conflict: reintenta luego.

Este módulo implementa ese mecanismo de forma genérica para reutilizarlo
en cualquier endpoint.
"""

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from fastapi import HTTPException, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app import config

# Nombre de la cabecera que indica que una respuesta es una repetición
CABECERA_REPETIDA = "Idempotent-Replayed"


@dataclass
class Registro:
    """Lo que guardamos por cada Idempotency-Key."""
    huella: str                      # hash de método + ruta + cuerpo
    creado_en: float
    en_proceso: bool = True          # True mientras se ejecuta la 1ª petición
    status_code: int | None = None   # respuesta guardada...
    cuerpo: Any = None               # ...para poder repetirla
    cabeceras: dict[str, str] = field(default_factory=dict)


class AlmacenIdempotencia:
    """
    Guarda las respuestas por (usuario, clave).

    Incluimos al usuario en la clave del diccionario para que dos usuarios
    distintos que usen por casualidad la misma Idempotency-Key no vean
    la respuesta del otro (¡sería una fuga de datos!).

    En producción esto viviría en Redis o en una tabla de la base de datos
    con una restricción UNIQUE sobre (usuario, clave), para que funcione
    aunque haya varias instancias de la API.
    """

    def __init__(self, ttl_segundos: int = config.IDEMPOTENCY_TTL_SECONDS):
        self.ttl = ttl_segundos
        self.reloj: Callable[[], float] = time.time  # sustituible en los tests
        self._registros: dict[tuple[str, str], Registro] = {}
        self._lock = threading.Lock()

    def _purgar_caducados(self) -> None:
        ahora = self.reloj()
        caducados = [k for k, r in self._registros.items()
                     if not r.en_proceso and ahora - r.creado_en > self.ttl]
        for k in caducados:
            del self._registros[k]

    def reservar(self, usuario: str, clave: str, huella: str) -> Registro | None:
        """
        Intenta "reservar" la clave antes de ejecutar la operación.

        Devuelve:
          - None si la clave es nueva (hay que ejecutar la operación).
          - El Registro guardado si ya se completó (hay que repetir la respuesta).
        Lanza HTTPException en los casos de error.

        Todo ocurre dentro del lock: así, si llegan dos peticiones con la
        misma clave EXACTAMENTE a la vez, solo una puede reservarla.
        """
        with self._lock:
            self._purgar_caducados()
            existente = self._registros.get((usuario, clave))

            if existente is None:
                self._registros[(usuario, clave)] = Registro(
                    huella=huella, creado_en=self.reloj())
                return None

            if existente.huella != huella:
                raise HTTPException(
                    422,  # Unprocessable Content
                    "Esta Idempotency-Key ya se usó con una petición distinta. "
                    "Genera una clave nueva para cada operación diferente.",
                )
            if existente.en_proceso:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "Ya hay una petición con esta Idempotency-Key en curso. "
                    "Reinténtalo en unos instantes.",
                )
            return existente

    def completar(self, usuario: str, clave: str, status_code: int,
                  cuerpo: Any, cabeceras: dict[str, str] | None = None) -> None:
        """Guarda la respuesta final asociada a la clave."""
        with self._lock:
            registro = self._registros[(usuario, clave)]
            registro.en_proceso = False
            registro.status_code = status_code
            registro.cuerpo = cuerpo
            registro.cabeceras = cabeceras or {}
            registro.creado_en = self.reloj()

    def liberar(self, usuario: str, clave: str) -> None:
        """
        Borra la reserva. Se usa cuando la operación falla de forma
        inesperada (error 500): no sabemos si es un fallo transitorio, así
        que dejamos que el cliente reintente con la misma clave.
        """
        with self._lock:
            self._registros.pop((usuario, clave), None)

    def vaciar(self) -> None:
        with self._lock:
            self._registros.clear()


# Instancia única que usa toda la aplicación
almacen = AlmacenIdempotencia()


def calcular_huella(metodo: str, ruta: str, cuerpo: Any) -> str:
    """
    Resume la petición en un hash SHA-256.

    Ordenamos las claves del JSON (sort_keys) para que {"a":1,"b":2} y
    {"b":2,"a":1} den la misma huella: son la misma petición.
    """
    contenido = json.dumps(
        {"metodo": metodo, "ruta": ruta, "cuerpo": jsonable_encoder(cuerpo)},
        sort_keys=True, ensure_ascii=False,
    )
    return hashlib.sha256(contenido.encode()).hexdigest()


def ejecutar_idempotente(
    *,
    usuario: str,
    clave: str,
    metodo: str,
    ruta: str,
    cuerpo: Any,
    operacion: Callable[[], tuple[int, Any, dict[str, str]]],
) -> JSONResponse:
    """
    Ejecuta `operacion` como máximo UNA vez por (usuario, clave).

    `operacion` debe devolver (status_code, cuerpo_respuesta, cabeceras).

    Qué guardamos:
      - Respuestas correctas (2xx): sí.
      - Errores de negocio (HTTPException, p. ej. "no hay stock"): sí.
        Son deterministas: reintentar con la misma clave debe dar lo mismo.
        Si el cliente quiere intentarlo de nuevo como operación NUEVA,
        debe usar una clave nueva.
      - Errores inesperados (excepciones -> 500): NO. Liberamos la clave
        para permitir un reintento.
    """
    huella = calcular_huella(metodo, ruta, cuerpo)
    guardado = almacen.reservar(usuario, clave, huella)

    # --- Caso 1: ya la conocíamos -> repetimos la respuesta sin ejecutar nada
    if guardado is not None:
        return JSONResponse(
            status_code=guardado.status_code,
            content=guardado.cuerpo,
            headers={**guardado.cabeceras, CABECERA_REPETIDA: "true"},
        )

    # --- Caso 2: clave nueva -> ejecutamos la operación de verdad
    try:
        status_code, respuesta, cabeceras = operacion()
    except HTTPException as exc:
        cuerpo_error = {"detail": exc.detail}
        almacen.completar(usuario, clave, exc.status_code, cuerpo_error)
        return JSONResponse(status_code=exc.status_code, content=cuerpo_error)
    except Exception:
        almacen.liberar(usuario, clave)
        raise

    respuesta_json = jsonable_encoder(respuesta)
    almacen.completar(usuario, clave, status_code, respuesta_json, cabeceras)
    return JSONResponse(status_code=status_code, content=respuesta_json,
                        headers={**cabeceras, CABECERA_REPETIDA: "false"})
