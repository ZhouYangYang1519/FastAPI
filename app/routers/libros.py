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
from app.schemas import Libro, LibroCrear, LibroReemplazar, Reposicion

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
# DELETE: borrar. Idempotente por naturaleza
# ---------------------------------------------------------------------------

@router.delete("/{libro_id}", status_code=status.HTTP_204_NO_CONTENT)
def borrar_libro(libro_id: int, _: Admin) -> Response:
    """
    Borra un libro (solo admin).

    Idempotencia != misma respuesta. La 1ª llamada devuelve 204 y las
    siguientes 404, pero el ESTADO del servidor es el mismo tras 1 o N
    llamadas: el libro no existe. Eso es lo que exige la idempotencia.

    (Algunas APIs prefieren devolver 204 también en los reintentos;
    ambas opciones son válidas mientras el efecto sea el mismo.)
    """
    with db.lock:
        _buscar(libro_id)
        del db.libros[libro_id]
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Contraejemplo: operación relativa => NO idempotente
# ---------------------------------------------------------------------------

@router.post("/{libro_id}/reposiciones", response_model=Libro)
def reponer_stock(libro_id: int, datos: Reposicion, _: Admin) -> Libro:
    """
    Suma `cantidad` unidades al stock (solo admin).

    "Suma 5" es una operación RELATIVA: cada llamada cambia el estado otra
    vez (10 -> 15 -> 20...). Por eso es un POST y NO es idempotente.

    Compara con PUT /libros/{id} enviando `"stock": 15`, que es ABSOLUTO
    y sí es idempotente. Diseñar operaciones absolutas en vez de relativas
    es una forma sencilla de conseguir idempotencia sin cabeceras extra.
    """
    with db.lock:
        libro = _buscar(libro_id)
        libro.stock += datos.cantidad
    return libro
