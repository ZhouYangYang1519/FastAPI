"""
Esquemas Pydantic: definen la "forma" de los datos que entran y salen de la API.

FastAPI los usa para:
  1. Validar automáticamente el cuerpo de las peticiones (si falta un campo -> 422).
  2. Serializar las respuestas a JSON.
  3. Generar la documentación interactiva en /docs.
"""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Autenticación
# ---------------------------------------------------------------------------

class Token(BaseModel):
    """Respuesta de autenticación con ambos tokens."""

    # Token de corta duración para acceder a la API.
    access_token: str

    # Token de larga duración para renovar el acceso.
    refresh_token: str

    # Tipo de autenticación.
    token_type: str = "bearer"


class SolicitudRefresh(BaseModel):
    """Datos necesarios para renovar el Access Token."""

    # Refresh Token recibido durante la autenticación.
    refresh_token: str


class TokenRenovado(BaseModel):
    """Respuesta después de renovar el Access Token."""

    access_token: str
    token_type: str = "bearer"



class Usuario(BaseModel):
    """Datos públicos de un usuario (¡nunca devolvemos la contraseña!)."""
    username: str
    nombre: str
    rol: str  # "admin" o "cliente"


# ---------------------------------------------------------------------------
# Libros
# ---------------------------------------------------------------------------

class LibroBase(BaseModel):
    titulo: str = Field(min_length=1, examples=["Cien años de soledad"])
    autor: str = Field(min_length=1, examples=["Gabriel García Márquez"])
    isbn: str = Field(min_length=10, max_length=17, examples=["978-8497592208"])
    precio: float = Field(gt=0, examples=[19.95])
    stock: int = Field(ge=0, examples=[10])


class LibroCrear(LibroBase):
    """Cuerpo para crear un libro (POST)."""


class LibroReemplazar(LibroBase):
    """
    Cuerpo para reemplazar un libro COMPLETO (PUT).

    PUT envía la representación completa del recurso: por eso todos los
    campos son obligatorios. Enviar lo mismo dos veces deja el mismo
    estado -> PUT es idempotente.
    """


class Reposicion(BaseModel):
    """Cuerpo para sumar unidades al stock (operación NO idempotente)."""
    cantidad: int = Field(gt=0, examples=[5])

class CambioPrecio(BaseModel):
    """Modelo para modificar únicamente el precio de un libro."""

    # El precio debe ser estrictamente positivo.
    precio: float = Field(gt=0)




class Libro(LibroBase):
    id: int


# ---------------------------------------------------------------------------
# Pedidos
# ---------------------------------------------------------------------------

class LineaPedido(BaseModel):
    libro_id: int
    cantidad: int = Field(gt=0)


class PedidoCrear(BaseModel):
    lineas: list[LineaPedido] = Field(min_length=1)


class EstadoPedido(str, Enum):
    confirmado = "confirmado"
    cancelado = "cancelado"


class CambioEstado(BaseModel):
    estado: EstadoPedido


class Pedido(BaseModel):
    id: int
    usuario: str
    lineas: list[LineaPedido]
    total: float
    estado: EstadoPedido
    creado_en: datetime
