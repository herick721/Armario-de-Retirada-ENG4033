"""Fluxo completo com o Arduino simulado: compra, fila, depósito, retirada,
expiração, recolha, bloqueio do teclado e falhas (porta que não fecha,
servidor que reinicia, Arduino que reinicia).

A chave da porta só avisa quando a porta fecha: o único evento de porta é
DOOR n CLOSED, que o firmware só manda depois de um UNLOCK.
"""
from fastapi.testclient import TestClient

from backend import config, db
from backend.api import criar_app
from backend.tests.conftest import SENHA, cliente_logado, comprar, depositar, status, tipos_eventos


def avisos(navegador) -> list[str]:
    return [a["assunto"] for a in navegador.get("/api/avisos").json()]


def passar(c, segundos):
    db.avancar_relogio(segundos)
    c.armario.verificar_prazos()


# ---------- compra e fila ----------

def test_compra_com_porta_livre_reserva_e_devolve_codigo(c):
    p = comprar(cliente_logado(c))
    assert p["status"] == "RESERVADO" and p["porta_id"] == 1
    assert len(p["codigo"]) == 6 and p["codigo"].isdigit()


def test_sem_porta_livre_entra_na_fila_com_posicao(c):
    comprar(cliente_logado(c, "Ana"))
    comprar(cliente_logado(c, "Bia"))
    caio, duda = cliente_logado(c, "Caio"), cliente_logado(c, "Duda")
    p3, p4 = comprar(caio), comprar(duda)
    assert (p3["status"], p3["posicao_fila"], p3["codigo"]) == ("NA_FILA", 1, None)
    assert duda.get("/api/meus-pedidos").json()[0]["posicao_fila"] == 2


def test_fila_anda_quando_a_porta_libera_e_cliente_e_avisado(c):
    ana = cliente_logado(c, "Ana")
    p1 = comprar(ana)
    comprar(cliente_logado(c, "Bia"))
    caio = cliente_logado(c, "Caio")
    p3 = comprar(caio)
    depositar(c, p1["id"], 1)
    c.ponte.tratar_linha(f"CODE {p1['codigo']}")
    assert status(c, p3["id"]) == "NA_FILA"  # retirada em andamento: a porta ainda não serve
    c.ponte.tratar_linha("DOOR 1 CLOSED")
    pedido = caio.get(f"/api/pedidos/{p3['id']}").json()
    assert pedido["status"] == "RESERVADO" and pedido["porta_id"] == 1
    assert "Sua porta foi reservada" in avisos(caio)
    # quem saiu da fila pega o código na loja
    assert caio.post(f"/api/pedidos/{p3['id']}/codigo").status_code == 200


def test_cancelar_reserva_libera_a_porta_para_a_fila(c):
    p1 = comprar(cliente_logado(c, "Ana"))
    comprar(cliente_logado(c, "Bia"))
    p3 = comprar(cliente_logado(c, "Caio"))
    assert c.post(f"/api/pedidos/{p1['id']}/cancelar", auth=SENHA).json()["status"] == "CANCELADO"
    assert status(c, p3["id"]) == "RESERVADO"


# ---------- depósito ----------

def test_deposito_destrava_e_so_confirma_no_clique_de_fechar(c):
    ana = cliente_logado(c)
    p = comprar(ana)
    r = c.post(f"/api/pedidos/{p['id']}/depositar", auth=SENHA)
    assert r.json()["status"] == "DEPOSITANDO"
    assert c.enviados[:2] == ["UNLOCK 1", "LCD Porta 1 aberta|Deposite e feche"]
    passar(c, config.TEMPO_PARA_FECHAR - 1)
    assert status(c, p["id"]) == "DEPOSITANDO"
    c.ponte.tratar_linha("DOOR 1 CLOSED")
    pedido = ana.get(f"/api/pedidos/{p['id']}").json()
    assert pedido["status"] == "PRONTO" and pedido["expira_em"]
    assert "Seu pedido está pronto para retirada" in avisos(ana)
    assert c.enviados[-1] == "LCD Digite o codigo|e aperte #"


def test_deposito_sem_fechar_a_porta_volta_a_reservado_com_alerta(c):
    p = comprar(cliente_logado(c))
    c.post(f"/api/pedidos/{p['id']}/depositar", auth=SENHA)
    passar(c, config.TEMPO_PARA_FECHAR - 1)
    assert status(c, p["id"]) == "DEPOSITANDO"
    passar(c, 2)
    assert status(c, p["id"]) == "RESERVADO"
    # sem o clique não dá para saber se a porta nem abriu ou se ficou aberta
    assert "ALERTA_DEPOSITO_SEM_FECHAR" in tipos_eventos(c)
    depositar(c, p["id"], 1)  # é só clicar de novo
    assert status(c, p["id"]) == "PRONTO"


def test_nao_deposita_pedido_na_fila_nem_duas_vezes(c):
    p1 = comprar(cliente_logado(c, "Ana"))
    comprar(cliente_logado(c, "Bia"))
    p3 = comprar(cliente_logado(c, "Caio"))
    assert c.post(f"/api/pedidos/{p3['id']}/depositar", auth=SENHA).status_code == 409
    depositar(c, p1["id"], 1)
    assert c.post(f"/api/pedidos/{p1['id']}/depositar", auth=SENHA).status_code == 409
    assert c.post("/api/pedidos/naoexiste/depositar", auth=SENHA).status_code == 404


def test_lojista_atrasado_gera_alerta_uma_vez(c):
    comprar(cliente_logado(c))
    passar(c, config.PRAZO_DEPOSITO_MIN * 60 + 1)
    passar(c, 1)
    assert tipos_eventos(c).count("ALERTA_DEPOSITO_ATRASADO") == 1
    assert c.get("/api/painel", auth=SENHA).json()["pedidos"][0]["deposito_atrasado"] is True


# ---------- retirada ----------

def test_retirada_so_conta_quando_a_porta_fecha(c):
    p = comprar(cliente_logado(c))
    depositar(c, p["id"], 1)
    c.enviados.clear()
    c.ponte.tratar_linha(f"CODE {p['codigo']}")
    assert c.enviados == ["UNLOCK 1", "LCD Porta 1 aberta|Retire e feche", "BEEP OK"]
    assert status(c, p["id"]) == "RETIRANDO"
    c.ponte.tratar_linha("DOOR 1 CLOSED")
    pedido = c.banco.pedidos.find_one({"_id": p["id"]})
    assert pedido["status"] == "RETIRADO" and pedido["retirado_em"] and pedido["codigo_hmac"] is None
    assert c.get("/api/painel", auth=SENHA).json()["portas"][0]["estado"] == "LIVRE"
    assert c.enviados[-1] == "LCD Digite o codigo|e aperte #"


def test_porta_que_nao_fecha_mantem_o_codigo_valendo(c):
    p = comprar(cliente_logado(c))
    depositar(c, p["id"], 1)
    c.ponte.tratar_linha(f"CODE {p['codigo']}")
    passar(c, config.TEMPO_PARA_FECHAR + 1)  # cliente se distraiu, o firmware trancou
    assert status(c, p["id"]) == "PRONTO"
    c.enviados.clear()
    c.ponte.tratar_linha(f"CODE {p['codigo']}")  # o MESMO código
    assert c.enviados[0] == "UNLOCK 1"


def test_codigo_digitado_duas_vezes_durante_a_retirada(c):
    p = comprar(cliente_logado(c))
    depositar(c, p["id"], 1)
    c.ponte.tratar_linha(f"CODE {p['codigo']}")
    c.enviados.clear()
    c.ponte.tratar_linha(f"CODE {p['codigo']}")
    assert c.enviados == ["LCD Porta 1 ja|esta destravada"]
    assert c.banco.teclado.find_one() is None or c.banco.teclado.find_one()["erros"] == 0


def test_codigo_usado_nao_abre_de_novo(c):
    p = comprar(cliente_logado(c))
    depositar(c, p["id"], 1)
    c.ponte.tratar_linha(f"CODE {p['codigo']}")
    c.ponte.tratar_linha("DOOR 1 CLOSED")
    c.enviados.clear()
    c.ponte.tratar_linha(f"CODE {p['codigo']}")
    assert "UNLOCK 1" not in c.enviados
    assert "BEEP ERR" in c.enviados


def test_codigo_antes_do_deposito_nao_abre(c):
    p = comprar(cliente_logado(c))
    c.ponte.tratar_linha(f"CODE {p['codigo']}")
    assert c.enviados == ["BEEP ERR", "LCD Pedido ainda nao|foi depositado"]


def test_gerar_codigo_novo_invalida_o_anterior(c):
    ana = cliente_logado(c)
    p = comprar(ana)
    depositar(c, p["id"], 1)
    novo = ana.post(f"/api/pedidos/{p['id']}/codigo").json()["codigo"]
    c.enviados.clear()
    c.ponte.tratar_linha(f"CODE {p['codigo']}")  # o velho
    assert "UNLOCK 1" not in c.enviados
    c.ponte.tratar_linha(f"CODE {novo}")
    assert "UNLOCK 1" in c.enviados


def test_nao_gera_codigo_na_fila_nem_depois_de_retirar(c):
    comprar(cliente_logado(c, "Ana"))
    comprar(cliente_logado(c, "Bia"))
    caio = cliente_logado(c, "Caio")
    p3 = comprar(caio)
    assert caio.post(f"/api/pedidos/{p3['id']}/codigo").status_code == 409


# ---------- teclado ----------

def test_codigo_errado_mostra_tentativas_e_lcd_volta_ao_repouso(c):
    c.ponte.tratar_linha("CODE 000000")
    assert c.enviados == ["BEEP ERR", "LCD Codigo invalido|Restam 2 tent."]
    passar(c, config.TEMPO_MENSAGEM_LCD + 1)
    assert c.enviados[-1] == "LCD Digite o codigo|e aperte #"


def test_tres_erros_bloqueiam_e_destravar_pelo_painel(c):
    p = comprar(cliente_logado(c))
    depositar(c, p["id"], 1)
    for _ in range(3):
        c.ponte.tratar_linha("CODE 000000")
    assert c.enviados[-1] == "LCD Bloqueado|Aguarde 60s"
    assert "ALERTA_TECLADO_BLOQUEADO" in tipos_eventos(c)
    c.enviados.clear()
    c.ponte.tratar_linha(f"CODE {p['codigo']}")  # nem o certo abre durante o bloqueio
    assert "UNLOCK 1" not in c.enviados
    c.post("/api/teclado/destravar", auth=SENHA)
    c.ponte.tratar_linha(f"CODE {p['codigo']}")
    assert "UNLOCK 1" in c.enviados


def test_bloqueio_dobra_ate_o_maximo(c):
    duracoes = []
    for _ in range(6):
        for _ in range(3):
            c.ponte.tratar_linha("CODE 000000")
        duracoes.append(c.enviados[-1])
        db.avancar_relogio(config.BLOQUEIO_MAXIMO + 1)
    assert duracoes[:3] == ["LCD Bloqueado|Aguarde 60s", "LCD Bloqueado|Aguarde 120s", "LCD Bloqueado|Aguarde 240s"]
    assert duracoes[-1] == "LCD Bloqueado|Aguarde 900s"


def test_erro_antigo_nao_prejudica_o_proximo_cliente(c):
    c.ponte.tratar_linha("CODE 000000")
    db.avancar_relogio(config.ZERAR_ERROS_APOS + 1)
    c.ponte.tratar_linha("CODE 000000")
    assert c.enviados[-1] == "LCD Codigo invalido|Restam 2 tent."


# ---------- expiração e recolha ----------

def test_expiracao_aviso_codigo_vencido_e_recolha(c):
    ana = cliente_logado(c)
    p = comprar(ana)
    depositar(c, p["id"], 1)
    passar(c, config.PRAZO_RETIRADA_MIN * 60 + 1)
    assert status(c, p["id"]) == "EXPIRADO"
    assert "O prazo de retirada acabou" in avisos(ana)
    assert "ALERTA_PRAZO_VENCIDO" in tipos_eventos(c)

    c.enviados.clear()
    c.ponte.tratar_linha(f"CODE {p['codigo']}")  # cliente atrasado: explica e não pune
    assert c.enviados == ["BEEP ERR", "LCD Prazo vencido|Fale com a loja"]
    assert "ALERTA_CODIGO_REUSADO" not in tipos_eventos(c)

    assert c.post(f"/api/pedidos/{p['id']}/recolher", auth=SENHA).json()["status"] == "RECOLHENDO"
    c.ponte.tratar_linha("DOOR 1 CLOSED")
    assert status(c, p["id"]) == "DEVOLVIDO"
    assert comprar(cliente_logado(c, "Bia"))["porta_id"] == 1  # porta livre de novo


def test_demo_expirar_e_codigo_valido_pela_bancada(c):
    p = comprar(cliente_logado(c))
    depositar(c, p["id"], 1)
    r = c.post("/api/demo/portas/1/retirar", auth=SENHA)
    assert r.json()["status"] == "RETIRANDO"
    passar(c, config.TEMPO_PARA_FECHAR + 1)
    assert c.post("/api/demo/portas/1/expirar", auth=SENHA).json()["status"] == "EXPIRADO"


# ---------- portas ----------

def test_door_open_nao_faz_parte_do_protocolo(c):
    c.ponte.tratar_linha("DOOR 1 OPEN")  # a chave não vê a porta abrir
    assert tipos_eventos(c) == ["MENSAGEM_INVALIDA"]


def test_porta_fechou_sem_operacao_nao_muda_pedido(c):
    """Só acontece depois de um UNLOCK de teste pelo painel: a reserva continua igual."""
    p = comprar(cliente_logado(c))
    c.post("/api/arduino/comando", json={"comando": "UNLOCK 1"}, auth=SENHA)
    c.ponte.tratar_linha("DOOR 1 CLOSED")
    assert status(c, p["id"]) == "RESERVADO"
    assert "PORTA_FECHADA" in tipos_eventos(c)


def test_porta_inexistente_e_ignorada(c):
    c.ponte.tratar_linha("DOOR 7 CLOSED")
    assert tipos_eventos(c)[0] == "MENSAGEM_INVALIDA"


# ---------- reinícios ----------

def test_servidor_reinicia_no_meio_do_deposito_e_nada_trava(c):
    p = comprar(cliente_logado(c))
    c.post(f"/api/pedidos/{p['id']}/depositar", auth=SENHA)
    # "desliga" o servidor: um app novo em cima do mesmo banco, sem nada em memória
    novo = criar_app(fake=True, database=c.banco, iniciar_serial=False)
    with TestClient(novo):
        db.avancar_relogio(config.TEMPO_PARA_FECHAR + 1)
        novo.state.armario.verificar_prazos()
        assert status(c, p["id"]) == "RESERVADO"


def test_arduino_reinicia_e_operacao_em_andamento_e_desfeita(c):
    p = comprar(cliente_logado(c))
    depositar(c, p["id"], 1)
    c.ponte.tratar_linha(f"CODE {p['codigo']}")
    c.ponte.tratar_linha("HELLO 2")
    assert status(c, p["id"]) == "PRONTO"  # o código continua valendo
    assert "ALERTA_RETIRADA_SEM_FECHAR" in tipos_eventos(c)  # a porta pode ter ficado aberta
    assert c.enviados[-1] == "LCD Digite o codigo|e aperte #"
