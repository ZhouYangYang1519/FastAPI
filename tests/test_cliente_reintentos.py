"""Pruebas del cliente HTTP con backoff exponencial."""

import httpx

from scripts import cliente_reintentos


def test_reintentos_con_backoff(monkeypatch):
    """Comprueba los reintentos y la reutilización de la misma clave."""

    claves = []
    esperas = []

    # 1. Simular dos fallos de red y una respuesta correcta.
    def responder(request):
        claves.append(request.headers["Idempotency-Key"])

        if len(claves) <= 2:
            raise httpx.ReadTimeout("Timeout simulado")

        return httpx.Response(201, json={"id": 1})

    # 2. Crear un cliente HTTP simulado.
    transporte = httpx.MockTransport(responder)
    cliente = httpx.Client(transport=transporte)

    monkeypatch.setattr(
        cliente_reintentos.httpx,
        "Client",
        lambda **kwargs: cliente
    )

    # 3. Registrar las esperas sin esperar realmente.
    monkeypatch.setattr(
        cliente_reintentos.time,
        "sleep",
        lambda segundos: esperas.append(segundos)
    )

    # 4. Ejecutar la operación.
    resultado = cliente_reintentos.crear_pedido_con_reintentos(
        token="token-de-prueba",
        datos={"lineas": [{"libro_id": 1, "cantidad": 2}]}
    )

    # 5. Verificar el resultado y los reintentos.
    assert resultado == {"id": 1}
    assert len(claves) == 3

    # 6. Comprobar que siempre se utiliza la misma clave.
    assert len(set(claves)) == 1

    # 7. Comprobar el backoff exponencial.
    assert esperas == [1.0, 2.0]