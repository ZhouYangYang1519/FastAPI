"""
Endpoints del catálogo de libros.

Aquí se ven, uno al lado del otro, métodos idempotentes y no idempotentes:

  GET    /libros               seguro + idempotente
  GET    /libros/{id}          seguro + idempotente
  POST   /libros               NO idempotente (salvo que mandes Idempotency-Key)
  PUT    /libros/{id}          idempotente (reemplaza el recurso entero)
  DELETE /libros/{id}          idempotente (el efecto final es "no existe")
  POST   /libros/{id}/reposiciones   NO idempotente (suma unidades al stock)
"""

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, Response, status

from app import db
from app.auth import Admin
from app.idempotencia import ejecutar_idempotente
from app.schemas import (
    Libro,
    LibroCrear,
    LibroReemplazar,
    Reposicion,
    CambioPrecio,
)


router = APIRouter(prefix="/libros", tags=["Libros"])


def _buscar(libro_id: int) -> Libro:
    libro = db.libros.get(libro_id)
    if libro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Libro no encontrado")
    return libro


# ---------------------------------------------------------------------------
# Lectura: pública, segura e idempotente
# ---------------------------------------------------------------------------

@router.get("", response_model=list[Libro])
def listar_libros() -> list[Libro]:
    """Catálogo completo. No necesita token."""
    return list(db.libros.values())


@router.get("/{libro_id}", response_model=Libro)
def obtener_libro(libro_id: int) -> Libro:
    return _buscar(libro_id)


# ---------------------------------------------------------------------------
# POST: crear. NO idempotente... salvo con Idempotency-Key
# ---------------------------------------------------------------------------

@router.post("", response_model=Libro, status_code=status.HTTP_201_CREATED,
             responses={422: {"description": "Datos inválidos o Idempotency-Key reutilizada con otro cuerpo"},
                        409: {"description": "Petición con la misma clave en curso"}})
def crear_libro(
    datos: LibroCrear,
    request: Request,
    response: Response,
    admin: Admin,
    idempotency_key: Annotated[str | None, Header(
        alias="Idempotency-Key", min_length=1, max_length=255,
        description="Opcional. Si la envías, los reintentos no crean duplicados.")] = None,
):
    """
    Crea un libro (solo admin).

    Sin `Idempotency-Key`: cada llamada crea un libro NUEVO con un id nuevo.
    Si el cliente reintenta tras un timeout, tendrás libros duplicados.

    Con `Idempotency-Key`: el primer intento crea el libro y los reintentos
    con la misma clave devuelven exactamente la misma respuesta.
    """

    def operacion():
        with db.lock:
            libro_id = db.nuevo_id_libro()
            libro = Libro(id=libro_id, **datos.model_dump())
            db.libros[libro_id] = libro
        return status.HTTP_201_CREATED, libro, {"Location": f"/libros/{libro_id}"}

    if idempotency_key is None:
        # Camino "normal": sin protección frente a reintentos
        _, libro, cabeceras = operacion()
        response.headers.update(cabeceras)
        return libro

    return ejecutar_idempotente(
        usuario=admin.username, clave=idempotency_key,
        metodo=request.method, ruta=request.url.path,
        cuerpo=datos, operacion=operacion,
    )


# ---------------------------------------------------------------------------
# PUT: reemplazar. Idempotente por naturaleza
# ---------------------------------------------------------------------------

@router.put("/{libro_id}", response_model=Libro)
def reemplazar_libro(libro_id: int, datos: LibroReemplazar, _: Admin) -> Libro:
    """
    Reemplaza TODOS los datos del libro (solo admin).

    Es idempotente porque el resultado no depende del estado anterior:
    "el libro 1 pasa a ser X". Hacerlo 1 o 100 veces deja el libro igual.
    Por eso NO necesita Idempotency-Key.
    """
    with db.lock:
        _buscar(libro_id)
        libro = Libro(id=libro_id, **datos.model_dump())
        db.libros[libro_id] = libro
    return libro
# ---------------------------------------------------------------------------
# PATCH: modificar únicamente el precio.
# ---------------------------------------------------------------------------

@router.patch("/{libro_id}", response_model=Libro)
def cambiar_precio(
    libro_id: int,
    datos: CambioPrecio,
    _: Admin
) -> Libro:
    """
    Modifica únicamente el precio de un libro (solo admin).

    Es idempotente porque establece un valor absoluto:
    repetir la petición deja siempre el mismo precio.
    """

    with db.lock:

        # Comprobar que el libro existe.
        libro = _buscar(libro_id)

        # Asignar el nuevo precio sin modificar los demás campos.
        libro.precio = datos.precio

        # Devolver el libro actualizado.
        return libro

# ---------------------------------------------------------------------------
# DELETE: borrar. Idempotente por naturaleza
# ---------------------------------------------------------------------------

@router.delete("/{libro_id}", status_code=status.HTTP_204_NO_CONTENT)
def borrar_libro(libro_id: int, _: Admin) -> Response:
    """
    Borra un libro (solo admin).

    Si el libro ya no existe, también devuelve 204.
    La operación sigue siendo idempotente.
    """

    with db.lock:

        # Eliminar el libro si existe.
        # Si no existe, no se genera ninguna excepción.
        db.libros.pop(libro_id, None)

    # Devolver 204 tanto en la primera petición
    # como en los reintentos.
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Contraejemplo: operación relativa => NO idempotente
# ---------------------------------------------------------------------------

@router.post("/{libro_id}/reposiciones", response_model=Libro)
def reponer_stock(
    libro_id: int,
    datos: Reposicion,
    request: Request,
    admin: Admin,
    idempotency_key: Annotated[str | None, Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=255,
        description="Opcional. Evita incrementar el stock varias veces."
    )] = None,
):
    """
    Incrementa el stock de un libro (solo admin).

    Sin Idempotency-Key:
        Cada petición incrementa el stock.

    Con Idempotency-Key:
        Los reintentos con la misma clave y los mismos datos
        no incrementan el stock de nuevo.
    """

    # 1. Encapsular la lógica de negocio.
    def operacion():

        # Proteger la modificación del stock frente a
        # accesos concurrentes.
        with db.lock:

            # Comprobar que el libro existe.
            libro = _buscar(libro_id)

            # Incrementar el stock.
            libro.stock += datos.cantidad

            # Devolver una copia de los datos actualizados.
            return status.HTTP_200_OK, libro.model_dump(), {}

    # 2. Ejecución sin protección de idempotencia.
    if idempotency_key is None:
        _, libro, _ = operacion()
        return libro

    # 3. Ejecución con protección de idempotencia.
    # Reutilizamos el mecanismo definido en idempotencia.py.
    return ejecutar_idempotente(

        # Identificar al usuario que realiza la operación.
        usuario=admin.username,

        # Identificar la operación concreta.
        clave=idempotency_key,

        # Datos necesarios para calcular la huella.
        metodo=request.method,
        ruta=request.url.path,
        cuerpo=datos,

        # Pasar la función sin ejecutarla.
        operacion=operacion,
    )
