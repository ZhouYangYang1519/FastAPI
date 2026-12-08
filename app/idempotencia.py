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

import sqlite3
from pathlib import Path
from contextlib import contextmanager



import hashlib
import json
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

    def __init__(
        self,
        ttl_segundos: int = config.IDEMPOTENCY_TTL_SECONDS,
        ruta_db: Path = config.RUTA_DB_IDEMPOTENCIA,
    ):
        # Tiempo de vida de las claves de idempotencia.
        self.ttl = ttl_segundos

        # Reloj configurable para facilitar las pruebas.
        self.reloj: Callable[[], float] = time.time

        # Ruta de la base de datos SQLite.
        self.ruta_db = Path(ruta_db)

        # Crear el directorio si todavía no existe.
        self.ruta_db.parent.mkdir(parents=True, exist_ok=True)

        # Inicializar la base de datos.
        self._inicializar_db()


    @contextmanager
    def _conexion(self):
        """Gestiona una conexión SQLite y su transacción."""

        # Abrir una conexión independiente.
        conexion = sqlite3.connect(self.ruta_db, timeout=30)

        # Permitir el acceso a las columnas por nombre.
        conexion.row_factory = sqlite3.Row

        try:
            # Iniciar la transacción y reservar el acceso de escritura.
            conexion.execute("BEGIN IMMEDIATE")

            yield conexion

            # Confirmar los cambios si no hay errores.
            conexion.commit()

        except Exception:
            # Deshacer los cambios si ocurre un error.
            conexion.rollback()
            raise

        finally:
            # Cerrar siempre la conexión.
            conexion.close()



    def _inicializar_db(self) -> None:
        """Crea la tabla de idempotencia si no existe."""

        with self._conexion() as conexion:

            conexion.execute("""
                CREATE TABLE IF NOT EXISTS claves_idempotencia (
                    usuario TEXT NOT NULL,
                    clave TEXT NOT NULL,
                    huella TEXT NOT NULL,
                    creado_en REAL NOT NULL,
                    en_proceso INTEGER NOT NULL DEFAULT 1,
                    status_code INTEGER,
                    cuerpo TEXT,
                    cabeceras TEXT NOT NULL DEFAULT '{}',
                    UNIQUE (usuario, clave)
                )
            """)


    

    def _purgar_caducados(self, conexion) -> None:
        """Elimina los registros caducados que ya han finalizado."""

        # Calcular el límite temporal de validez.
        limite = self.reloj() - self.ttl

        # No eliminar las operaciones que todavía están en proceso.
        conexion.execute("""
            DELETE FROM claves_idempotencia
            WHERE en_proceso = 0
            AND creado_en < ?
        """, (limite,))




    def reservar(
        self, usuario: str, clave: str, huella: str
    ) -> Registro | None:
        """Reserva una clave o recupera una respuesta anterior."""

        # Iniciar una transacción SQLite.
        with self._conexion() as conexion:

            # 1. Eliminar registros caducados.
            self._purgar_caducados(conexion)

            # 2. Buscar la combinación usuario + clave.
            existente = conexion.execute("""
                SELECT *
                FROM claves_idempotencia
                WHERE usuario = ? AND clave = ?
            """, (usuario, clave)).fetchone()

            # 3. Si no existe, reservar una nueva clave.
            if existente is None:
                conexion.execute("""
                    INSERT INTO claves_idempotencia (
                        usuario,
                        clave,
                        huella,
                        creado_en,
                        en_proceso
                    )
                    VALUES (?, ?, ?, ?, 1)
                """, (
                    usuario,
                    clave,
                    huella,
                    self.reloj()
                ))

                return None

            # 4. Rechazar la reutilización con otra petición.
            if existente["huella"] != huella:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "Esta Idempotency-Key ya se usó "
                    "con una petición distinta."
                )

            # 5. Comprobar si la operación sigue en proceso.
            if existente["en_proceso"]:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "Ya hay una petición con esta "
                    "Idempotency-Key en curso."
                )

            # 6. Reconstruir el registro guardado.
            return Registro(
                huella=existente["huella"],
                creado_en=existente["creado_en"],
                en_proceso=bool(existente["en_proceso"]),
                status_code=existente["status_code"],
                cuerpo=json.loads(existente["cuerpo"]),
                cabeceras=json.loads(existente["cabeceras"]),
            )






    def completar(
        self,
        usuario: str,
        clave: str,
        status_code: int,
        cuerpo: Any,
        cabeceras: dict[str, str] | None = None,
    ) -> None:
        """Guarda el resultado de una operación finalizada."""

        with self._conexion() as conexion:

            # Actualizar el registro reservado anteriormente.
            resultado = conexion.execute("""
                UPDATE claves_idempotencia
                SET en_proceso = 0,
                    status_code = ?,
                    cuerpo = ?,
                    cabeceras = ?,
                    creado_en = ?
                WHERE usuario = ? AND clave = ?
            """, (
                status_code,
                json.dumps(cuerpo, ensure_ascii=False),
                json.dumps(cabeceras or {}),
                self.reloj(),
                usuario,
                clave,
            ))

            # Comprobar que la reserva existe.
            if resultado.rowcount != 1:
                raise RuntimeError(
                    "No existe la reserva de idempotencia."
                )









    def liberar(self, usuario: str, clave: str) -> None:
        """Libera una clave tras un error inesperado."""

        with self._conexion() as conexion:

            # Eliminar únicamente la reserva correspondiente.
            conexion.execute("""
                DELETE FROM claves_idempotencia
                WHERE usuario = ? AND clave = ?
            """, (usuario, clave))




    def vaciar(self) -> None:
        """Elimina todos los registros del almacén."""

        with self._conexion() as conexion:

            # Limpiar la tabla, principalmente para las pruebas.
            conexion.execute("""
                DELETE FROM claves_idempotencia
            """)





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
