"""Testes da API: contas, sessão, permissões e páginas. Sem MongoDB real e sem Arduino.

    pytest backend -v
"""
import mongomock
from fastapi.testclient import TestClient

from backend import codigos, mensagens
from backend.api import criar_app
from backend.tests.conftest import SENHA, cliente_logado, comprar


# ---------- contas ----------

def test_criar_conta_abre_sessao_em_cookie_httponly(c):
    r = c.post("/api/contas", json={"nome": "Ana", "email": " Ana@Exemplo.com ", "senha": "senha-forte-123"})
    assert r.status_code == 201
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert c.get("/api/eu").json() == {"nome": "Ana", "email": "ana@exemplo.com"}


def test_senha_guardada_com_scrypt(c):
    cliente_logado(c, "Ana")
    salvo = c.banco.clientes.find_one({"_id": "ana@exemplo.com"})
    assert salvo["senha_hash"].startswith("scrypt$")
    assert "senha-forte-123" not in str(salvo)


def test_cadastro_invalido_ou_repetido(c):
    cliente_logado(c, "Ana")
    for corpo in [
        {"nome": "Ana", "email": "ana@exemplo.com", "senha": "senha-forte-123"},  # repetido
        {"nome": "Bia", "email": "sem-arroba", "senha": "senha-forte-123"},
        {"nome": "Bia", "email": "bia@exemplo.com", "senha": "curta"},
    ]:
        assert c.post("/api/contas", json=corpo).status_code == 400, corpo


def test_login_logout(c):
    cliente_logado(c, "Ana")
    navegador = TestClient(c.app)
    assert navegador.get("/api/eu").status_code == 401
    assert navegador.post("/api/login", json={"email": "ana@exemplo.com", "senha": "errada"}).status_code == 401
    assert navegador.post("/api/login", json={"email": "ana@exemplo.com", "senha": "senha-forte-123"}).status_code == 200
    assert navegador.get("/api/eu").status_code == 200
    navegador.post("/api/logout")
    assert navegador.get("/api/eu").status_code == 401


def test_cinco_senhas_erradas_bloqueiam_o_login(c):
    cliente_logado(c, "Bloq")
    for _ in range(5):
        c.post("/api/login", json={"email": "bloq@exemplo.com", "senha": "errada"})
    r = c.post("/api/login", json={"email": "bloq@exemplo.com", "senha": "senha-forte-123"})
    assert r.status_code == 429


# ---------- compra ----------

def test_compra_exige_login(c):
    assert c.post("/api/pedidos", json={"produto_id": "caneca"}).status_code == 401


def test_preco_vem_do_backend_e_produto_inventado_da_404(c):
    ana = cliente_logado(c)
    assert comprar(ana, "garrafa")["preco"] == 89.90
    assert ana.post("/api/pedidos", json={"produto_id": "playstation"}).status_code == 404


def test_banco_guarda_so_o_hmac(c):
    corpo = comprar(cliente_logado(c))
    salvo = c.banco.pedidos.find_one({"_id": corpo["id"]})
    assert corpo["codigo"] not in str(salvo)
    assert salvo["codigo_hmac"] == codigos.calcular_hmac(corpo["codigo"])


def test_cliente_nao_ve_pedido_de_outro(c):
    pedido = comprar(cliente_logado(c, "Ana"))
    bia = cliente_logado(c, "Bia")
    assert bia.get(f"/api/pedidos/{pedido['id']}").status_code == 404
    assert bia.post(f"/api/pedidos/{pedido['id']}/codigo").status_code == 404
    assert bia.get("/api/meus-pedidos").json() == []


def test_pedido_do_cliente_sem_codigo(c):
    ana = cliente_logado(c)
    criado = comprar(ana)
    r = ana.get(f"/api/pedidos/{criado['id']}").json()
    assert r["status"] == "RESERVADO" and r["porta_id"] == 1
    assert "codigo" not in r and "codigo_hmac" not in r


# ---------- painel ----------

def test_rotas_do_painel_exigem_senha(c):
    for rota in ["/api/painel", "/painel"]:
        assert c.get(rota).status_code == 401
        assert c.get(rota, auth=("lojista", "errada")).status_code == 401
        assert c.get(rota, auth=SENHA).status_code == 200
    pedido = comprar(cliente_logado(c))
    for acao in ["depositar", "recolher", "cancelar"]:
        assert c.post(f"/api/pedidos/{pedido['id']}/{acao}").status_code == 401


def test_painel_no_formato_da_interface(c):
    pedido = comprar(cliente_logado(c))
    c.post(f"/api/pedidos/{pedido['id']}/depositar", auth=SENHA)
    dados = c.get("/api/painel", auth=SENHA).json()
    assert dados["portas"][0]["operacao"] == {"tipo": "DEPÓSITO", "pedido_id": pedido["id"], "alerta": False}
    assert dados["portas"][1] == {"id": 2, "estado": "LIVRE", "pedido_id": None, "operacao": None}
    assert dados["pedidos"][0]["cliente"] == "Ana"
    assert all(e["detalhe"] for e in dados["eventos"])  # nenhuma linha em branco no painel
    assert dados["demo"] is True


def test_comando_arduino_valido_e_invalido(c):
    assert c.post("/api/arduino/comando", json={"comando": "UNLOCK 1"}, auth=SENHA).status_code == 200
    for ruim in ["UNLOCK 9", "rm -rf", "LCD texto|grande demais para o lcd", "UNLOCK 1\nUNLOCK 2"]:
        r = c.post("/api/arduino/comando", json={"comando": ruim}, auth=SENHA)
        assert r.status_code == 400, ruim


def test_codigo_digitado_nao_vai_para_o_log(c):
    c.ponte.tratar_linha("CODE 482913")
    dados = c.get("/api/painel", auth=SENHA).json()
    assert dados["eventos"][0]["tipo"] == "CODIGO_RECUSADO"
    assert "482913" not in str(dados)
    c.post("/api/demo/linha", json={"linha": "CODE 482913"}, auth=SENHA)
    assert "482913" not in str(c.get("/api/painel", auth=SENHA).json())


def test_rotas_de_demo_so_existem_no_modo_fake():
    app = criar_app(fake=False, database=mongomock.MongoClient(tz_aware=True).db, iniciar_serial=False)
    with TestClient(app) as cliente:
        assert cliente.post("/api/demo/reiniciar", auth=SENHA).status_code == 404
        assert cliente.post("/api/demo/linha", json={"linha": "DOOR 1 CLOSED"}, auth=SENHA).status_code == 404


def test_sem_pong_o_deposito_da_503():
    app = criar_app(fake=False, database=mongomock.MongoClient(tz_aware=True).db, iniciar_serial=False)
    with TestClient(app) as cliente:
        pedido = comprar(cliente_logado(cliente))
        r = cliente.post(f"/api/pedidos/{pedido['id']}/depositar", auth=SENHA)
        assert r.status_code == 503
        assert cliente.app.state.ponte.status()["respondendo"] is False


# ---------- páginas ----------

def test_paginas_e_arquivos_da_interface(c):
    assert c.get("/loja").status_code == 200
    for arquivo in ["/loja.js", "/painel.css", "/painel.js", "/painel-emergencia.js", "/imagens/caneca.jpg"]:
        assert c.get(arquivo).status_code == 200, arquivo
    assert c.get("/simulador.js").status_code == 404  # removido: o painel fala com o backend
    assert c.get("/loja.html").status_code == 404     # só .css e .js são servidos soltos
    assert c.get("/", follow_redirects=False).headers["location"] == "/loja"


def test_mensagens_cabem_no_lcd():
    valores = {"porta": 2, "restantes": 2, "segundos": 900, "quais": "todas as portas"}
    for nome in dir(mensagens):
        mensagem = getattr(mensagens, nome)
        if isinstance(mensagem, tuple):
            for linha in mensagem:
                assert len(linha.format(**valores)) <= 16, (nome, linha)
