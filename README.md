# 📚 Librería API — Autenticación JWT e Idempotencia con FastAPI

Proyecto **educativo**: una API REST de una tienda de libros pensada para
aprender dos conceptos fundamentales del diseño de APIs:

1. **Autenticación con token** (JWT + OAuth2 *password flow*).
2. **Idempotencia**: qué es, qué métodos HTTP la cumplen y cómo conseguirla
   en un `POST` con la cabecera `Idempotency-Key`.

Todo el código está comentado en español. Los tests (`tests/`) están escritos
como **experimentos** que demuestran cada propiedad: léelos junto a este README.

## 🌿 Dos ramas, dos formas de firmar el token

El repositorio tiene **dos ramas** con la misma API, los mismos endpoints, la misma
idempotencia y **este mismo README**. Solo cambia **cómo se firma el JWT**:

| Rama          | Algoritmo | Criptografía  | Firma con…             | Verifica con…          |
|---------------|-----------|---------------|------------------------|------------------------|
| `simetrica`   | **HS256** | simétrica     | `SECRET_KEY`           | la misma `SECRET_KEY`  |
| `asimetrica`  | **RS256** | asimétrica    | clave **privada** RSA  | clave **pública** RSA  |

```bash
git switch simetrica     # versión HS256 (rama por defecto)
git switch asimetrica    # versión RS256
git diff simetrica asimetrica --stat   # ¿qué ficheros cambian entre las dos?
```

> 💡 Ejercicio: ejecuta `git diff simetrica asimetrica -- app/auth.py` y comprueba
> que el cambio de algoritmo apenas toca unas líneas del código.

Lo explicamos con detalle en el apartado *¿Con qué se firma el token?* de la Parte 1.

---

## 🚀 Puesta en marcha

El proyecto usa **[uv](https://docs.astral.sh/uv/)**, el gestor de proyectos Python
de Astral (sustituye a `pip` + `venv` + `pip-tools` y es muchísimo más rápido).

```bash
# Instalar uv (una sola vez)
curl -LsSf https://astral.sh/uv/install.sh | sh     # macOS / Linux
# powershell -c "irm https://astral.sh/uv/install.ps1 | iex"   # Windows

uv sync                 # crea .venv e instala las versiones EXACTAS de uv.lock
uv run fastapi dev      # arranca el servidor en modo desarrollo (recarga al guardar)
uv run pytest -v        # ejecuta los tests
```

Ficheros relacionados:

| Fichero            | Para qué sirve                                                       |
|--------------------|----------------------------------------------------------------------|
| `pyproject.toml`   | Dependencias del proyecto (estándar PEP 621) y configuración         |
| `uv.lock`          | Versiones exactas de TODO el árbol de dependencias → mismo entorno en todos los ordenadores. ¡Súbelo a git! |
| `.python-version`  | Versión de Python del proyecto (uv la descarga si no la tienes)      |
| `requirements.txt` | Solo por si alguien prefiere `pip` (ver abajo)                       |

Comandos útiles de uv: `uv add <paquete>` (añadir dependencia),
`uv add --dev <paquete>` (solo desarrollo), `uv remove <paquete>`, `uv lock --upgrade`
(actualizar versiones).

<details>
<summary>Alternativa sin uv (pip clásico)</summary>

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
fastapi dev                        # o: uvicorn app.main:app --reload
pytest -v
```
</details>

Abre **http://127.0.0.1:8000/docs**: es la documentación interactiva (Swagger)
que FastAPI genera sola. Pulsa **Authorize** e inicia sesión con un usuario de prueba:

| Usuario | Contraseña | Rol     | Puede…                               |
|---------|------------|---------|--------------------------------------|
| `admin` | `admin123` | admin   | gestionar el catálogo                |
| `ana`   | `ana123`   | cliente | comprar y ver sus pedidos            |
| `luis`  | `luis123`  | cliente | comprar y ver sus pedidos            |

> Los datos viven en memoria: al reiniciar el servidor vuelven al estado inicial.

## 🗂️ Estructura

```
app/
├── main.py            # crea la app y registra los routers
├── config.py          # claves de firma, caducidad del token, TTL de idempotencia
├── auth.py            # login, creación/verificación de JWT, dependencias
├── claves.py          # (solo rama asimetrica) genera y carga el par RSA
├── idempotencia.py    # ⭐ el mecanismo Idempotency-Key (reutilizable)
├── schemas.py         # modelos Pydantic (validación de entrada/salida)
├── db.py              # "base de datos" en memoria
└── routers/
    ├── libros.py      # catálogo: GET, POST, PUT, DELETE…
    └── pedidos.py     # compras: POST con Idempotency-Key obligatoria
tests/
├── test_auth.py
├── test_idempotencia.py   # ⭐ los experimentos de idempotencia
└── test_libros_pedidos.py
scripts/generar_claves.py  # (solo rama asimetrica) genera el par de claves RSA
claves/                    # (solo rama asimetrica, ignorada por git) privada.pem y publica.pem
peticiones.http            # ejemplos listos para lanzar (VS Code REST Client)
pyproject.toml · uv.lock   # dependencias gestionadas con uv
```

## 🧭 Endpoints

| Método | Ruta                          | Auth     | ¿Idempotente?                          |
|--------|-------------------------------|----------|----------------------------------------|
| POST   | `/auth/token`                 | —        | —  (login)                             |
| GET    | `/auth/yo`                    | token    | ✅ (seguro)                             |
| GET    | `/.well-known/jwks.json`      | —        | ✅ (seguro) · **solo rama asimetrica**  |
| GET    | `/libros`, `/libros/{id}`     | —        | ✅ (seguro)                             |
| POST   | `/libros`                     | admin    | ❌ … ✅ si envías `Idempotency-Key`      |
| PUT    | `/libros/{id}`                | admin    | ✅                                      |
| DELETE | `/libros/{id}`                | admin    | ✅                                      |
| POST   | `/libros/{id}/reposiciones`   | admin    | ❌ (contraejemplo: "suma N")            |
| POST   | `/pedidos`                    | token    | ✅ gracias a `Idempotency-Key` (obligatoria) |
| GET    | `/pedidos`, `/pedidos/{id}`   | token    | ✅ (seguro)                             |
| PUT    | `/pedidos/{id}/estado`        | token    | ✅ (por diseño: estado absoluto)        |

---

# Parte 1 · Autenticación con JWT

### El flujo

```
 Cliente                                   API
   │  POST /auth/token                      │
   │  username=ana&password=ana123  ──────▶ │  comprueba la contraseña (hash Argon2)
   │                                        │  firma un JWT (SECRET_KEY o clave privada, según la rama)
   │  ◀──────  {"access_token": "eyJ…"}     │
   │                                        │
   │  GET /pedidos                          │
   │  Authorization: Bearer eyJ…   ───────▶ │  verifica firma + caducidad
   │  ◀──────  200 [ … ]                    │  (no guarda sesión: es stateless)
```

### ¿Qué es un JWT?

Tres trozos en Base64 separados por puntos: `cabecera.payload.firma`.

```json
{ "sub": "ana", "rol": "cliente", "iat": 1764584000, "exp": 1764585800 }
```

- El payload **se puede leer** (pégalo en https://jwt.io). No está cifrado, solo **firmado**.
- Si alguien cambia una letra, la firma deja de cuadrar → **401**.
- `exp` hace que el token caduque (30 min por defecto) → **401**.
- ⚠️ No metas datos sensibles en el payload.

### 401 vs 403

- **401 Unauthorized**: *no sé quién eres* (falta token, es falso o ha caducado).
- **403 Forbidden**: *sé quién eres, pero no tienes permiso* (un cliente intentando crear libros).

### Buenas prácticas aplicadas
- Contraseñas guardadas con **Argon2** (`pwdlib`), nunca en texto plano.
- Mismo tiempo de respuesta exista o no el usuario (evita ataques de *timing*).
- Las claves no están en el código: `SECRET_KEY` se lee de variable de entorno
  (rama `simetrica`) y la clave privada vive en un fichero ignorado por git
  (rama `asimetrica`).
- Un cliente que pide un pedido ajeno recibe **404**, no 403, para no revelar que existe.

### 🔑 ¿Con qué se firma el token? Simétrico vs asimétrico

La contraseña del usuario **solo sirve para obtener el token** (se compara con su
hash). El token **no se firma con ella** ni la contiene: se firma con una clave
del **servidor**. Cómo es esa clave depende de la rama.

#### Rama `simetrica` · HS256 (HMAC + SHA-256)

Hay **un único secreto compartido**, la `SECRET_KEY` (`app/config.py`), que sirve
para **firmar y verificar**. Quien tenga esa clave puede fabricar tokens válidos.

```python
jwt.encode(payload, SECRET_KEY, algorithm="HS256")    # firmar
jwt.decode(token, SECRET_KEY, algorithms=["HS256"])   # verificar
```

#### Rama `asimetrica` · RS256 (RSA + SHA-256)

Hay un **par de claves** RSA de 2048 bits:
- La **clave privada** (`claves/privada.pem`) solo la tiene quien emite los tokens → **firma**.
- La **clave pública** (`claves/publica.pem`) se puede repartir → **verifica**, pero no puede crear tokens.

```python
jwt.encode(payload, CLAVE_PRIVADA, algorithm="RS256")   # firmar
jwt.decode(token, CLAVE_PUBLICA, algorithms=["RS256"])  # verificar
```

El par se genera solo la primera vez que arrancas la API (o los tests). También
puedes generarlo a mano con `uv run python scripts/generar_claves.py`. La carpeta
`claves/` está en `.gitignore`: **una clave privada nunca se sube a git**.

La API publica su clave pública en **`GET /.well-known/jwks.json`** (formato JWKS,
RFC 7517). Así cualquier otro servicio puede verificar nuestros tokens sin poder
emitirlos. Cada token lleva en su cabecera un `kid` (*key id*) que indica con qué
clave se firmó; sirve para **rotar claves** publicando varias a la vez.

#### Comparativa

| | HS256 (simétrico) | RS256 / ES256 (asimétrico) |
|---|---|---|
| Claves | 1 secreto compartido | par privada / pública |
| Firmar | `SECRET_KEY` | clave privada |
| Verificar | la misma `SECRET_KEY` | clave pública |
| ¿Quién puede crear tokens? | cualquiera con la clave | solo quien tiene la privada |
| Tamaño de la firma | 32 bytes | 256 bytes (RSA 2048) |
| Velocidad | muy rápido | firmar con RSA es bastante más lento |
| Cuándo usarlo | un único servicio emite y verifica | varios microservicios, o un proveedor de identidad externo (Auth0, Keycloak, Google…) que publica sus claves en un endpoint **JWKS** |

> [!WARNING]
> **Ataque de confusión de algoritmo.** Al verificar, indica SIEMPRE el algoritmo
> esperado (`algorithms=["RS256"]`). Si el servidor aceptara también HS256, un
> atacante podría firmar un token con HMAC usando la clave **pública** (¡que es
> pública!) como si fuera el secreto. La rama `asimetrica` tiene un test que lo
> demuestra: `test_ataque_confusion_de_algoritmo_falla`.

En ambos casos el payload **no va cifrado**, solo firmado: la firma garantiza
**integridad y autenticidad**, no confidencialidad (para cifrarlo existe JWE).

---

# Parte 2 · Idempotencia ⭐

## ¿Qué es?

> Una operación es **idempotente** si ejecutarla **1 vez o N veces** deja el
> servidor en el **mismo estado**.

Ejemplo de la vida real: el botón del ascensor. Pulsarlo 5 veces no trae 5 ascensores.
Contraejemplo: el botón de "Pagar". Si se pulsa dos veces… 💸💸

## ¿Por qué importa?

Las redes fallan. El caso clásico:

```
 Cliente ──POST /pedidos──────▶ Servidor   ✔ crea el pedido y cobra 30 €
 Cliente ◀──── ✖ timeout ────── Servidor   (la respuesta se pierde)
 Cliente  ¿Se hizo o no? Reintento…
 Cliente ──POST /pedidos──────▶ Servidor   ✔ ¿¡otro pedido y otros 30 €!?
```

El cliente **no puede saber** si el servidor procesó la petición. La única forma
segura de reintentar es que la operación sea idempotente.

## Métodos HTTP (RFC 9110)

| Método  | Seguro (no modifica) | Idempotente |
|---------|:--------------------:|:-----------:|
| GET     | ✅ | ✅ |
| HEAD    | ✅ | ✅ |
| OPTIONS | ✅ | ✅ |
| PUT     | ❌ | ✅ |
| DELETE  | ❌ | ✅ |
| POST    | ❌ | ❌ |
| PATCH   | ❌ | ❌ (puede serlo, depende del diseño) |

### PUT es idempotente
`PUT /libros/1` con `{"stock": 7, …}` significa *"el libro 1 pasa a ser esto"*.
Da igual cuántas veces lo envíes: el resultado es el mismo.
→ `test_put_repetido_deja_el_mismo_estado`

### DELETE es idempotente… aunque la respuesta cambie
La 1ª llamada devuelve `204`, la 2ª `404`. **Idempotencia habla del estado, no de
la respuesta**: tras 1 o N llamadas el libro no existe.
→ `test_delete_repetido_mismo_estado_aunque_distinto_codigo`

### POST no lo es
Dos `POST /libros` iguales crean **dos** libros con ids distintos.
→ `test_post_sin_clave_duplica_recursos`

### Relativo vs absoluto
`POST /libros/1/reposiciones {"cantidad": 5}` (*"suma 5"*) aplicado dos veces suma 10.
`PUT /libros/1 {"stock": 15, …}` (*"deja 15"*) aplicado dos veces deja 15.
→ `test_operacion_relativa_no_es_idempotente`

💡 **Truco de diseño**: siempre que puedas, expresa las operaciones como un
**estado final** en lugar de una **acción**. Por eso cancelar un pedido es
`PUT /pedidos/{id}/estado {"estado": "cancelado"}` y no `POST /pedidos/{id}/cancelar`:
si ya está cancelado no se hace nada y el stock no se devuelve dos veces.
→ `test_cancelar_dos_veces_devuelve_el_stock_una_vez`

## La cabecera `Idempotency-Key`

¿Y si la operación tiene que ser un `POST` (crear un pedido)? Se usa la cabecera
`Idempotency-Key` (borrador IETF *draft-ietf-httpapi-idempotency-key-header*,
popularizada por Stripe, PayPal, Adyen…).

### El contrato

1. El **cliente** genera una clave única (un UUID v4) por cada **operación lógica**
   y la **reutiliza en todos los reintentos** de esa operación.
2. El **servidor** procesa la primera petición y **guarda la respuesta** junto a la clave.
3. Si llega otra petición con la misma clave:

| Situación                                     | Respuesta                                   |
|-----------------------------------------------|---------------------------------------------|
| Clave nueva                                   | Se ejecuta. `Idempotent-Replayed: false`    |
| Misma clave + **mismo cuerpo**                | La respuesta guardada, sin re-ejecutar. `Idempotent-Replayed: true` |
| Misma clave + **cuerpo distinto**             | **422** — estás reutilizando mal la clave   |
| Misma clave y la 1ª **todavía en proceso**    | **409** — reintenta en un momento           |
| Falta la clave (en `POST /pedidos`)           | **400**                                     |

### Cómo está implementado (`app/idempotencia.py`)

```
                 ┌──────────────── reservar(usuario, clave, huella) ───────────────┐
 petición ──▶    │ ¿existe?  no ──▶ guardar "en proceso" ──▶ EJECUTAR ──▶ guardar   │
                 │           sí ──▶ ¿misma huella? no ──▶ 422                       │
                 │                  ¿en proceso?   sí ──▶ 409                       │
                 │                  si no          ──▶ devolver respuesta guardada  │
                 └──────────────────────────────────────────────────────────────────┘
```

Detalles importantes (y preguntas típicas de examen 😉):

- **La huella** (`calcular_huella`) es un SHA-256 de método + ruta + cuerpo.
  Así detectamos que se reutiliza una clave con otra petición.
- **Las claves son por usuario**: se guardan como `(usuario, clave)`. Si Ana y Luis
  usan la misma clave por casualidad, Luis no recibe el pedido de Ana.
  → `test_la_clave_es_por_usuario`
- **Reserva atómica con un lock**: comprobar y reservar ocurre a la vez, así dos
  peticiones simultáneas con la misma clave no se ejecutan las dos.
  → `test_reintentos_simultaneos_crean_un_solo_pedido`
- **Errores de negocio se guardan** (p. ej. `409 Stock insuficiente`): reintentar
  con la misma clave da el mismo resultado. Para volver a intentarlo como compra
  nueva, el cliente usa una **clave nueva**.
  → `test_errores_de_negocio_tambien_se_repiten`
- **Errores inesperados (500) NO se guardan**: se libera la clave para poder reintentar.
  → `test_error_inesperado_libera_la_clave`
- **Las claves caducan** (24 h por defecto, `IDEMPOTENCY_TTL_SECONDS`).
  → `test_las_claves_caducan`

### En producción…
Este proyecto guarda las claves en memoria. En un sistema real:
- Se guardarían en **Redis** (con `SET NX` + expiración) o en una **tabla** con
  restricción `UNIQUE(usuario, clave)`, para que funcione con varias instancias.
- Guardar la respuesta y aplicar el cambio deberían ir en la **misma transacción**.

---

## 🧪 Pruébalo a mano

Con `curl` (o abre `peticiones.http` en VS Code con la extensión *REST Client*):

```bash
# 1. Obtener token
TOKEN=$(curl -s -X POST localhost:8000/auth/token \
  -d "username=ana&password=ana123" | uv run python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 2. Comprar con una Idempotency-Key
CLAVE=$(uuidgen)
curl -i -X POST localhost:8000/pedidos \
  -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: $CLAVE" \
  -H "Content-Type: application/json" \
  -d '{"lineas":[{"libro_id":1,"cantidad":2}]}'

# 3. Repite EXACTAMENTE el comando anterior: mismo pedido, Idempotent-Replayed: true
# 4. Mira el stock: solo se descontó una vez
curl localhost:8000/libros/1
```

## 📝 Ejercicios propuestos

1. Haz que `POST /libros/{id}/reposiciones` acepte también `Idempotency-Key`
   (pista: reutiliza `ejecutar_idempotente`).
2. Añade un endpoint `PATCH /libros/{id}` para cambiar solo el precio. ¿Es idempotente? ¿Por qué?
3. Cambia `DELETE /libros/{id}` para que devuelva `204` también en los reintentos. ¿Sigue siendo idempotente?
4. Sustituye el almacén en memoria por SQLite con una tabla `claves_idempotencia`
   y una restricción `UNIQUE`.
5. En la rama `asimetrica`, cambia RS256 por **ES256** (curva elíptica P-256).
   ¿Qué tamaño tienen ahora las claves y la firma?
6. Añade *refresh tokens* para no tener que volver a hacer login cada 30 minutos.
7. Escribe un cliente en Python que reintente automáticamente con *backoff*
   exponencial reutilizando la misma `Idempotency-Key`.

## 📖 Para saber más
- RFC 9110 §9.2.2 — Idempotent Methods
- IETF draft — *The Idempotency-Key HTTP Header Field*
- Stripe Docs — *Idempotent requests*
- FastAPI Docs — *Security → OAuth2 with Password (and hashing), Bearer with JWT tokens*
