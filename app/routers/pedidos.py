"""
Endpoints de pedidos (compras).

Crear un pedido es la operación donde la idempotencia más importa:
descuenta stock y (en una tienda real) cobra dinero. Imagina:

    Cliente ──POST /pedidos──▶ Servidor   (crea el pedido, cobra 30 €)
    Cliente ◀── ✖ timeout ──── Servidor   (la respuesta se pierde)
    Cliente ──POST /pedidos──▶ Servidor   (¿otro pedido? ¿otros 30 €?)

Por eso aquí la cabecera Idempotency-Key es OBLIGATORIA.
"""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from app import db
from app.auth import usuario_actual
from app.idempotencia import ejecutar_idempotente
from app.schemas import CambioEstado, EstadoPedido, Pedido, PedidoCrear, Usuario

router = APIRouter(prefix="/pedidos", tags=["Pedidos"])

# SEGURIDAD CON Depends
# ---------------------
# En estas rutas escribimos la dependencia de forma EXPLÍCITA:
#
#     usuario: Annotated[Usuario, Depends(usuario_actual)]
#
# Se lee: "el parámetro `usuario` es de tipo Usuario y FastAPI lo obtiene
# ejecutando ANTES la función usuario_actual" (app/auth.py). Esa función
# comprueba el token y, si no es válido, lanza un 401: el endpoint ni
# siquiera llega a ejecutarse. Por eso dentro no hace falta ningún `if`.
#
# En routers/libros.py verás el atajo `Admin`, un alias definido en
# app/auth.py que significa exactamente lo mismo pero con otra dependencia:
#     Admin = Annotated[Usuario, Depends(solo_admin)]


def _buscar_pedido_propio(pedido_id: int, usuario) -> Pedido:
    pedido = db.pedidos.get(pedido_id)
    # Si el pedido es de otra persona respondemos 404 (y no 403) para no
    # revelar que ese id existe.
    if pedido is None or (pedido.usuario != usuario.username and usuario.rol != "admin"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pedido no encontrado")
    return pedido


@router.post(
    "", response_model=Pedido, status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "Falta la cabecera Idempotency-Key"},
        409: {"description": "Stock insuficiente, o petición con la misma clave en curso"},
        422: {"description": "Datos inválidos o Idempotency-Key reutilizada con otro cuerpo"},
    },
)
def crear_pedido(
    datos: PedidoCrear,
    request: Request,
    usuario: Annotated[Usuario, Depends(usuario_actual)],
    idempotency_key: Annotated[str | None, Header(
        alias="Idempotency-Key", min_length=1, max_length=255,
        description="OBLIGATORIA. Genera un UUID nuevo por cada compra y "
                    "reutilízalo si tienes que reintentar.")] = None,
):
    """
    Crea un pedido y descuenta el stock.

    Respuestas posibles con la misma Idempotency-Key:
      - 1ª vez: 201 + pedido (cabecera `Idempotent-Replayed: false`)
      - Reintento con el mismo cuerpo: 201 + el MISMO pedido
        (cabecera `Idempotent-Replayed: true`), sin descontar stock otra vez.
      - Reintento con otro cuerpo: 422.
    """
    if idempotency_key is None:
        # El borrador IETF recomienda 400 cuando la cabecera es obligatoria.
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Falta la cabecera Idempotency-Key (p. ej. un UUID v4)",
        )

    def operacion():
        with db.lock:
            # 1) Validamos TODO antes de tocar nada: o se aplica el pedido
            #    entero o no se aplica nada (atomicidad).
            total = 0.0
            for linea in datos.lineas:
                libro = db.libros.get(linea.libro_id)
                if libro is None:
                    raise HTTPException(status.HTTP_404_NOT_FOUND,
                                        f"El libro {linea.libro_id} no existe")
                if libro.stock < linea.cantidad:
                    raise HTTPException(
                        status.HTTP_409_CONFLICT,
                        f"Stock insuficiente de '{libro.titulo}' "
                        f"(quedan {libro.stock})")
                total += libro.precio * linea.cantidad

            # 2) Aplicamos los cambios
            for linea in datos.lineas:
                db.libros[linea.libro_id].stock -= linea.cantidad

            pedido = Pedido(
                id=db.nuevo_id_pedido(),
                usuario=usuario.username,
                lineas=datos.lineas,
                total=round(total, 2),
                estado=EstadoPedido.confirmado,
                creado_en=datetime.now(timezone.utc),
            )
            db.pedidos[pedido.id] = pedido
        return status.HTTP_201_CREATED, pedido, {"Location": f"/pedidos/{pedido.id}"}

    return ejecutar_idempotente(
        usuario=usuario.username, clave=idempotency_key,
        metodo=request.method, ruta=request.url.path,
        cuerpo=datos, operacion=operacion,
    )


@router.get("", response_model=list[Pedido])
def mis_pedidos(usuario: Annotated[Usuario, Depends(usuario_actual)]) -> list[Pedido]:
    """Pedidos del usuario del token (el admin ve todos)."""
    return [p for p in db.pedidos.values()
            if usuario.rol == "admin" or p.usuario == usuario.username]


@router.get("/{pedido_id}", response_model=Pedido)
def obtener_pedido(pedido_id: int, usuario: Annotated[Usuario, Depends(usuario_actual)]) -> Pedido:
    return _buscar_pedido_propio(pedido_id, usuario)


@router.put("/{pedido_id}/estado", response_model=Pedido)
def cambiar_estado(
    pedido_id: int,
    cambio: CambioEstado,
    usuario: Annotated[Usuario, Depends(usuario_actual)],
) -> Pedido:
    """
    Cambia el estado de un pedido (p. ej. cancelarlo).

    Ejemplo de operación DISEÑADA para ser idempotente sin necesidad de
    Idempotency-Key: el cliente dice el estado FINAL que quiere
    ("cancelado"), no la acción ("cancela"). Si el pedido ya está
    cancelado no hacemos nada: así el stock NO se devuelve dos veces
    aunque el cliente repita la petición.
    """
    with db.lock:
        pedido = _buscar_pedido_propio(pedido_id, usuario)

        if pedido.estado == cambio.estado:
            return pedido  # ya está como se pide: no hay nada que hacer

        if pedido.estado == EstadoPedido.cancelado:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "Un pedido cancelado no se puede reactivar")

        # confirmado -> cancelado: devolvemos el stock (solo pasa UNA vez)
        for linea in pedido.lineas:
            if linea.libro_id in db.libros:
                db.libros[linea.libro_id].stock += linea.cantidad
        pedido.estado = EstadoPedido.cancelado
    return pedido
