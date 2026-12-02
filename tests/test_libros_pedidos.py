"""Tests funcionales básicos del catálogo y los pedidos."""

import uuid


def test_catalogo_es_publico(client):
    resp = client.get("/libros")
    assert resp.status_code == 200
    assert len(resp.json()) == 3


def test_libro_inexistente_404(client):
    assert client.get("/libros/999").status_code == 404


def test_datos_invalidos_422(client, cabeceras_admin):
    resp = client.post("/libros", json={"titulo": "Sin precio"}, headers=cabeceras_admin)
    assert resp.status_code == 422


def test_pedido_calcula_total(client, cabeceras_ana):
    pedido = {"lineas": [{"libro_id": 1, "cantidad": 2}, {"libro_id": 2, "cantidad": 1}]}
    resp = client.post("/pedidos", json=pedido,
                       headers={**cabeceras_ana, "Idempotency-Key": str(uuid.uuid4())})
    assert resp.status_code == 201
    assert resp.json()["total"] == round(19.95 * 2 + 12.50, 2)


def test_cada_cliente_solo_ve_sus_pedidos(client, cabeceras_ana, cabeceras_luis):
    resp = client.post("/pedidos", json={"lineas": [{"libro_id": 1, "cantidad": 1}]},
                       headers={**cabeceras_ana, "Idempotency-Key": str(uuid.uuid4())})
    pedido_id = resp.json()["id"]
    assert client.get(f"/pedidos/{pedido_id}", headers=cabeceras_luis).status_code == 404
    assert client.get("/pedidos", headers=cabeceras_luis).json() == []
    assert len(client.get("/pedidos", headers=cabeceras_ana).json()) == 1
