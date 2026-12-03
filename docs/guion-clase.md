# Rutas protegidas con token

## Ejemplo de pedidos con y sin token

| # | Petición | Resultado |
| --- | --- | --- |
| 1 | `GET /pedidos` sin token | `401 Not authenticated` |
| 2 | `POST /auth/token` con `ana` / `ana123` | `200` + `access_token` |
| 3 | `GET /pedidos` con *Bearer Token* | `200 []`: aún no hay pedidos |

Misma URL y método; solo cambia `Authorization`. *¿Dónde decide el servidor qué responder?*

## Sobre la petición: Una petición HTTP es texto

HTTP es **petición–respuesta** y **sin estado**: el servidor no recuerda nada, así que el token va en *cada* petición.

```http
POST /pedidos HTTP/1.1                      ← método + ruta
Authorization: Bearer eyJhbGciOiJIUzI1NiIs... ← cabeceras
Content-Type: application/json
                                            ← línea en blanco
{"lineas": [{"libro_id": 1, "cantidad": 2}]} ← cuerpo
```


| Lugar | Ejemplo | Para qué |
| --- | --- | --- |
| Ruta | `/libros/1` | **Qué** recurso |
| Query string | `google.com/search?q=fastapi` | Filtrar, buscar |
| Cabeceras | `Authorization: Bearer ...` | **Quién** soy, formato |
| Cuerpo | `{"titulo": "..."}` | Los **datos** |

**Cuidado:** la URL queda en historiales y logs. Tokens y contraseñas nunca en la query string.

`Content-Type` dice el formato del cuerpo:

- **JSON** (`application/json`): lo normal. Postman: *Body → raw → JSON*.
- **Formulario** (`application/x-www-form-urlencoded`): `username=ana&password=ana123`. Lo exige OAuth2 para pedir el token. Postman: *Body → x-www-form-urlencoded*.

### Sobre la respuesta: El código

```python
@router.get("", response_model=list[Pedido])
def mis_pedidos(usuario: Annotated[Usuario, Depends(usuario_actual)]) -> list[Pedido]:
    return [p for p in db.pedidos.values()
            if usuario.rol == "admin" or p.usuario == usuario.username]
```

**1. Ruta.** El decorador une la función con `GET /pedidos` (el router ya tiene `prefix="/pedidos"`; `""` no añade nada).

**2. Token.** Opciones para comprobarlo: un `if` en cada ruta (se repite), una función que llamamos (se olvida), **`Depends`** (FastAPI la llama solo; es lo que usa pedidos) o un alias como `UsuarioActual` (lo mismo, más corto). `usuario_actual` está en `app/auth.py` linea 98 (pedidos la importa con `from app.auth import usuario_actual`): lee el Bearer, verifica firma y caducidad y, si falla, responde `401` sin ejecutar `mis_pedidos` (paso 1). Si va bien, entrega el `Usuario`.
