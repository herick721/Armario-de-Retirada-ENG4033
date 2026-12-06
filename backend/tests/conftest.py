"""Fixture comum: app com mongomock, Arduino simulado e relógio controlável.

Cada teste faz o papel do Arduino chamando c.ponte.tratar_linha("DOOR 1 OPEN")
e confere os comandos que o PC mandou de volta em c.enviados.
"""
import mongomock
import pytest
from fastapi.testclient import TestClient

from backend import config, db
from backend.api import criar_app

SENHA = (config.PAINEL_USUARIO, config.PAINEL_SENHA)


@pytest.fixture
def c():
    db.zerar_relogio()
    banco = mongomock.MongoClient(tz_aware=True).db
    app = criar_app(fake=True, database=banco, iniciar_serial=False)
    with TestClient(app) as cliente:
        cliente.banco = banco
        cliente.ponte = app.state.ponte
        cliente.armario = app.state.armario
        cliente.enviados = []
        enviar_original = cliente.ponte.enviar

        def enviar(comando):
            enviar_original(comando)  # continua validando o protocolo
            cliente.enviados.append(comando)

        cliente.ponte.enviar = enviar
        yield cliente
        # tratar_linha engole exceções para não derrubar a serial; aqui elas reprovam o teste
        erros = list(banco.eventos.find({"tipo": "ERRO_INTERNO"}))
        assert not erros, erros
    db.zerar_relogio()


def cliente_logado(c, nome="Ana", email=None) -> TestClient:
    """Outro navegador (cookies próprios) usando o mesmo servidor, já com conta."""
    navegador = TestClient(c.app)
    email = email or f"{nome.lower()}@exemplo.com"
    r = navegador.post("/api/contas", json={"nome": nome, "email": email, "senha": "senha-forte-123"})
    assert r.status_code == 201, r.text
    return navegador


def comprar(navegador, produto="caneca") -> dict:
    r = navegador.post("/api/pedidos", json={"produto_id": produto})
    assert r.status_code == 201, r.text
    return r.json()


def status(c, pedido_id) -> str:
    return c.banco.pedidos.find_one({"_id": pedido_id})["status"]


def tipos_eventos(c) -> list[str]:
    return [e["tipo"] for e in c.get("/api/painel", auth=SENHA).json()["eventos"]]


def depositar(c, pedido_id, porta_id):
    """Lojista na frente do armário: clica, a porta abre e fecha."""
    r = c.post(f"/api/pedidos/{pedido_id}/depositar", auth=SENHA)
    assert r.status_code == 200, r.text
    c.ponte.tratar_linha(f"DOOR {porta_id} OPEN")
    c.ponte.tratar_linha(f"DOOR {porta_id} CLOSED")
