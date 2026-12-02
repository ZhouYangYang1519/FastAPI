"""
"Base de datos" en memoria.

Para que el proyecto sea fácil de arrancar usamos diccionarios de Python.
Todo se pierde al reiniciar el servidor. En un proyecto real usaríamos
PostgreSQL, SQLite, etc. (por ejemplo con SQLAlchemy o SQLModel).
"""

import threading
from itertools import count

from app.schemas import Libro, Pedido

# Un cerrojo (lock) global. FastAPI ejecuta los endpoints síncronos (def)
# en varios hilos a la vez, así que protegemos las modificaciones del stock
# para que dos pedidos simultáneos no vendan el mismo último ejemplar.
lock = threading.RLock()

libros: dict[int, Libro] = {}
pedidos: dict[int, Pedido] = {}

_ids_libros = count(1)
_ids_pedidos = count(1)


def nuevo_id_libro() -> int:
    return next(_ids_libros)


def nuevo_id_pedido() -> int:
    return next(_ids_pedidos)


def reiniciar() -> None:
    """Deja la base de datos con los datos iniciales (útil en los tests)."""
    global _ids_libros, _ids_pedidos
    with lock:
        libros.clear()
        pedidos.clear()
        _ids_libros = count(1)
        _ids_pedidos = count(1)
        for datos in LIBROS_INICIALES:
            libro_id = nuevo_id_libro()
            libros[libro_id] = Libro(id=libro_id, **datos)


LIBROS_INICIALES = [
    {"titulo": "Cien años de soledad", "autor": "Gabriel García Márquez",
     "isbn": "978-8497592208", "precio": 19.95, "stock": 10},
    {"titulo": "La sombra del viento", "autor": "Carlos Ruiz Zafón",
     "isbn": "978-8408163381", "precio": 12.50, "stock": 5},
    {"titulo": "El Quijote", "autor": "Miguel de Cervantes",
     "isbn": "978-8424116262", "precio": 24.00, "stock": 3},
]

reiniciar()
