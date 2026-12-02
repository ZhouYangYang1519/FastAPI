"""
Punto de entrada de la aplicación.

Arranca el servidor con:
    uvicorn app.main:app --reload

Y abre la documentación interactiva en http://127.0.0.1:8000/docs
"""

from fastapi import FastAPI

from app import auth
from app.routers import libros, pedidos

app = FastAPI(
    title="Librería API",
    description=(
        "API educativa de una tienda de libros para aprender **autenticación "
        "con JWT** e **idempotencia** en APIs REST.\n\n"
        "Rama **asimetrica**: los tokens se firman con **RS256** (clave privada RSA) "
        "y se verifican con la clave pública publicada en `/.well-known/jwks.json`.\n\n"
        "Usuarios de prueba: `admin/admin123` (admin), `ana/ana123` y "
        "`luis/luis123` (clientes). Pulsa **Authorize** para iniciar sesión."
    ),
    version="1.0.0",
)

app.include_router(auth.router)
app.include_router(auth.router_jwks)
app.include_router(libros.router)
app.include_router(pedidos.router)


@app.get("/", tags=["Inicio"])
def inicio() -> dict:
    return {"mensaje": "Bienvenido a la Librería API", "docs": "/docs"}
