"""
Tests de IDEMPOTENCIA.

Cada test es un pequeño experimento que demuestra una propiedad.
Léelos como si fueran ejemplos de la teoría del README.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app import db
from app.idempotencia import almacen
from app.main import app

LIBRO_NUEVO = {"titulo": "Rayuela", "autor": "Julio Cortázar",
               "isbn": "978-8437604572", "precio": 15.0, "stock": 4}
PEDIDO = {"lineas": [{"libro_id": 1, "cantidad": 2}]}  # 2 x "Cien años de soledad"


def stock(libro_id: int) -> int:
    return db.libros[libro_id].stock


# ===========================================================================
# 1. Métodos idempotentes "por naturaleza": GET, PUT, DELETE
# ===========================================================================

def test_get_es_seguro_e_idempotente(client):
    primera = client.get("/libros").json()
    segunda = client.get("/libros").json()
    assert primera == segunda


def test_put_repetido_deja_el_mismo_estado(client, cabeceras_admin):
    nuevo = {**LIBRO_NUEVO, "stock": 7}
    r1 = client.put("/libros/1", json=nuevo, headers=cabeceras_admin)
    r2 = client.put("/libros/1", json=nuevo, headers=cabeceras_admin)
    r3 = client.put("/libros/1", json=nuevo, headers=cabeceras_admin)
    assert r1.status_code == r2.status_code == r3.status_code == 200
    assert r1.json() == r2.json() == r3.json()
    assert stock(1) == 7  # da igual cuántas veces: el stock es 7


def test_delete_repetido_devuelve_siempre_204(
    client, cabeceras_admin
):
    """Comprueba que eliminar un libro varias veces devuelve 204."""

    # 1. Eliminar el libro por primera vez.
    r1 = client.delete("/libros/2", headers=cabeceras_admin)

    # 2. Repetir la misma petición.
    r2 = client.delete("/libros/2", headers=cabeceras_admin)

    # 3. Ambas peticiones deben devolver 204.
    assert r1.status_code == 204
    assert r2.status_code == 204

    # 4. Comprobar que el libro ya no existe.
    assert 2 not in db.libros

    # 5. Comprobar que no se han eliminado otros libros.
    assert len(db.libros) == 2



# ===========================================================================
# 2. Métodos NO idempotentes: el problema
# ===========================================================================

def test_post_sin_clave_duplica_recursos(client, cabeceras_admin):
    """Simulamos un reintento tras un timeout: ¡se crean DOS libros!"""
    r1 = client.post("/libros", json=LIBRO_NUEVO, headers=cabeceras_admin)
    r2 = client.post("/libros", json=LIBRO_NUEVO, headers=cabeceras_admin)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["id"] != r2.json()["id"]
    assert len(db.libros) == 5  # 3 iniciales + 2 duplicados


def test_operacion_relativa_no_es_idempotente(client, cabeceras_admin):
    """"Suma 5" aplicado dos veces suma 10."""
    inicial = stock(1)
    client.post("/libros/1/reposiciones", json={"cantidad": 5}, headers=cabeceras_admin)
    client.post("/libros/1/reposiciones", json={"cantidad": 5}, headers=cabeceras_admin)
    assert stock(1) == inicial + 10


# ===========================================================================
# 3. La solución: Idempotency-Key
# ===========================================================================

def test_post_con_clave_no_duplica(client, cabeceras_admin, nueva_clave):
    cab = {**cabeceras_admin, "Idempotency-Key": nueva_clave}
    r1 = client.post("/libros", json=LIBRO_NUEVO, headers=cab)
    r2 = client.post("/libros", json=LIBRO_NUEVO, headers=cab)
    assert r1.status_code == r2.status_code == 201
    assert r1.json() == r2.json()                 # misma respuesta, mismo id
    assert r1.headers["Location"] == r2.headers["Location"]
    assert r1.headers["Idempotent-Replayed"] == "false"
    assert r2.headers["Idempotent-Replayed"] == "true"
    assert len(db.libros) == 4                    # solo se creó uno


def test_pedido_sin_clave_se_rechaza_400(client, cabeceras_ana):
    resp = client.post("/pedidos", json=PEDIDO, headers=cabeceras_ana)
    assert resp.status_code == 400
    assert stock(1) == 10  # no se tocó nada


def test_reintento_de_pedido_no_cobra_dos_veces(client, cabeceras_ana, nueva_clave):
    cab = {**cabeceras_ana, "Idempotency-Key": nueva_clave}

    respuestas = [client.post("/pedidos", json=PEDIDO, headers=cab) for _ in range(5)]

    assert all(r.status_code == 201 for r in respuestas)
    assert len({r.json()["id"] for r in respuestas}) == 1  # todas el MISMO pedido
    assert len(db.pedidos) == 1
    assert stock(1) == 10 - 2  # el stock se descontó UNA sola vez
    assert [r.headers["Idempotent-Replayed"] for r in respuestas] == \
        ["false", "true", "true", "true", "true"]


def test_claves_distintas_son_pedidos_distintos(client, cabeceras_ana):
    """Comprar dos veces lo mismo A PROPÓSITO es legítimo: usa claves distintas."""
    for _ in range(2):
        cab = {**cabeceras_ana, "Idempotency-Key": str(uuid.uuid4())}
        assert client.post("/pedidos", json=PEDIDO, headers=cab).status_code == 201
    assert len(db.pedidos) == 2
    assert stock(1) == 10 - 4


def test_misma_clave_con_otro_cuerpo_da_422(client, cabeceras_ana, nueva_clave):
    cab = {**cabeceras_ana, "Idempotency-Key": nueva_clave}
    client.post("/pedidos", json=PEDIDO, headers=cab)

    otro = {"lineas": [{"libro_id": 1, "cantidad": 5}]}
    resp = client.post("/pedidos", json=otro, headers=cab)

    assert resp.status_code == 422
    assert len(db.pedidos) == 1
    assert stock(1) == 8  # el segundo cuerpo NO se aplicó


def test_la_clave_es_por_usuario(client, cabeceras_ana, cabeceras_luis):
    """Si dos usuarios usan la misma clave, no deben ver el pedido del otro."""
    clave = "misma-clave-por-casualidad"
    r_ana = client.post("/pedidos", json=PEDIDO,
                        headers={**cabeceras_ana, "Idempotency-Key": clave})
    r_luis = client.post("/pedidos", json=PEDIDO,
                         headers={**cabeceras_luis, "Idempotency-Key": clave})
    assert r_ana.json()["usuario"] == "ana"
    assert r_luis.json()["usuario"] == "luis"
    assert r_luis.headers["Idempotent-Replayed"] == "false"
    assert len(db.pedidos) == 2


def test_errores_de_negocio_tambien_se_repiten(client, cabeceras_ana, cabeceras_admin, nueva_clave):
    """
    Si la primera respuesta fue "no hay stock", reintentar con la MISMA
    clave devuelve lo mismo aunque luego se reponga stock. Para intentarlo
    de nuevo como operación nueva, el cliente usa una clave nueva.
    """
    grande = {"lineas": [{"libro_id": 3, "cantidad": 5}]}  # solo hay 3
    cab = {**cabeceras_ana, "Idempotency-Key": nueva_clave}

    r1 = client.post("/pedidos", json=grande, headers=cab)
    assert r1.status_code == 409

    client.post("/libros/3/reposiciones", json={"cantidad": 10}, headers=cabeceras_admin)

    r2 = client.post("/pedidos", json=grande, headers=cab)
    assert r2.status_code == 409
    assert r2.headers["Idempotent-Replayed"] == "true"

    r3 = client.post("/pedidos", json=grande,
                     headers={**cabeceras_ana, "Idempotency-Key": str(uuid.uuid4())})
    assert r3.status_code == 201


def test_error_inesperado_libera_la_clave(cabeceras_ana, nueva_clave, monkeypatch):
    """Un 500 no se guarda: el cliente puede reintentar con la misma clave."""
    client = TestClient(app, raise_server_exceptions=False)
    cab = {**cabeceras_ana, "Idempotency-Key": nueva_clave}

    original = db.nuevo_id_pedido
    def falla_una_vez():
        monkeypatch.setattr(db, "nuevo_id_pedido", original)
        raise RuntimeError("¡Se cayó la base de datos!")
    monkeypatch.setattr(db, "nuevo_id_pedido", falla_una_vez)

    r1 = client.post("/pedidos", json=PEDIDO, headers=cab)
    assert r1.status_code == 500

    r2 = client.post("/pedidos", json=PEDIDO, headers=cab)
    assert r2.status_code == 201
    assert r2.headers["Idempotent-Replayed"] == "false"


def test_peticion_en_curso_da_409(client, cabeceras_ana, nueva_clave):
    """Simulamos que la primera petición todavía se está procesando."""
    from app.idempotencia import calcular_huella
    from app.schemas import PedidoCrear
    huella = calcular_huella("POST", "/pedidos", PedidoCrear(**PEDIDO))
    almacen.reservar("ana", nueva_clave, huella)  # queda "en proceso"

    resp = client.post("/pedidos", json=PEDIDO,
                       headers={**cabeceras_ana, "Idempotency-Key": nueva_clave})
    assert resp.status_code == 409
    assert len(db.pedidos) == 0


def test_reintentos_simultaneos_crean_un_solo_pedido(cabeceras_ana, nueva_clave):
    """10 hilos envían el mismo pedido con la misma clave a la vez."""
    cab = {**cabeceras_ana, "Idempotency-Key": nueva_clave}

    def enviar(_):
        return TestClient(app).post("/pedidos", json=PEDIDO, headers=cab).status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        codigos = list(pool.map(enviar, range(10)))

    # Cada respuesta es 201 (original o repetida) o 409 (la original aún en curso)
    assert set(codigos) <= {201, 409}
    assert len(db.pedidos) == 1
    assert stock(1) == 8


def test_las_claves_caducan(client, cabeceras_ana, nueva_clave):
    """Pasado el TTL la clave se olvida y vuelve a ejecutarse la operación."""
    ahora = [1_000_000.0]
    almacen.reloj = lambda: ahora[0]
    try:
        cab = {**cabeceras_ana, "Idempotency-Key": nueva_clave}
        client.post("/pedidos", json=PEDIDO, headers=cab)
        ahora[0] += almacen.ttl + 1  # "viajamos" al futuro
        r = client.post("/pedidos", json=PEDIDO, headers=cab)
        assert r.headers["Idempotent-Replayed"] == "false"
        assert len(db.pedidos) == 2
    finally:
        import time
        almacen.reloj = time.time


# ===========================================================================
# 4. Diseñar operaciones idempotentes sin cabecera: estado absoluto
# ===========================================================================

def test_cancelar_dos_veces_devuelve_el_stock_una_vez(client, cabeceras_ana, nueva_clave):
    cab = {**cabeceras_ana, "Idempotency-Key": nueva_clave}
    pedido_id = client.post("/pedidos", json=PEDIDO, headers=cab).json()["id"]
    assert stock(1) == 8

    for _ in range(3):
        r = client.put(f"/pedidos/{pedido_id}/estado",
                       json={"estado": "cancelado"}, headers=cabeceras_ana)
        assert r.status_code == 200
        assert r.json()["estado"] == "cancelado"

    assert stock(1) == 10  # devuelto una sola vez, no 3

def test_reposicion_con_clave_no_duplica(
    client, cabeceras_admin, nueva_clave
):
    """Comprueba que una reposición repetida solo incrementa el stock una vez."""

    # 1. Guardar el stock inicial.
    inicial = stock(1)

    # 2. Preparar las cabeceras de autenticación e idempotencia.
    cab = {
        **cabeceras_admin,
        "Idempotency-Key": nueva_clave
    }

    # 3. Enviar dos peticiones idénticas.
    r1 = client.post(
        "/libros/1/reposiciones",
        json={"cantidad": 5},
        headers=cab
    )

    r2 = client.post(
        "/libros/1/reposiciones",
        json={"cantidad": 5},
        headers=cab
    )

    # 4. Comprobar las respuestas HTTP.
    assert r1.status_code == r2.status_code == 200
    assert r1.json() == r2.json()

    # 5. Comprobar la protección de idempotencia.
    assert r1.headers["Idempotent-Replayed"] == "false"
    assert r2.headers["Idempotent-Replayed"] == "true"

    # 6. Verificar que el stock solo aumentó una vez.
    assert stock(1) == inicial + 5

def test_patch_precio_es_idempotente(client, cabeceras_admin):
    """Modificar el precio varias veces deja el mismo estado."""

    # 1. Guardar los datos originales del libro.
    original = client.get("/libros/1").json()

    # 2. Definir el nuevo precio.
    datos = {"precio": 25.0}

    # 3. Repetir la misma petición PATCH.
    r1 = client.patch(
        "/libros/1", json=datos, headers=cabeceras_admin
    )

    r2 = client.patch(
        "/libros/1", json=datos, headers=cabeceras_admin
    )

    # 4. Comprobar las respuestas.
    assert r1.status_code == r2.status_code == 200
    assert r1.json() == r2.json()

    # 5. Comprobar que solo ha cambiado el precio.
    esperado = {**original, "precio": 25.0}

    assert client.get("/libros/1").json() == esperado



def test_persistencia_sqlite(tmp_path):
    """Comprueba que los registros sobreviven a una nueva instancia."""

    from app.idempotencia import AlmacenIdempotencia

    # 1. Crear una base de datos temporal.
    ruta = tmp_path / "persistencia.sqlite3"

    # 2. Crear la primera instancia del almacén.
    almacen1 = AlmacenIdempotencia(ruta_db=ruta)

    # 3. Reservar una clave nueva.
    assert almacen1.reservar(
        "ana", "clave-001", "huella-001"
    ) is None

    # 4. Guardar el resultado de la operación.
    almacen1.completar(
        usuario="ana",
        clave="clave-001",
        status_code=201,
        cuerpo={"id": 1},
        cabeceras={"Location": "/pedidos/1"},
    )

    # 5. Crear otra instancia conectada a la misma base de datos.
    almacen2 = AlmacenIdempotencia(ruta_db=ruta)

    # 6. Recuperar el registro almacenado anteriormente.
    registro = almacen2.reservar(
        "ana", "clave-001", "huella-001"
    )

    # 7. Verificar la persistencia de los datos.
    assert registro is not None
    assert registro.en_proceso is False
    assert registro.status_code == 201
    assert registro.cuerpo == {"id": 1}
    assert registro.cabeceras == {"Location": "/pedidos/1"}



    