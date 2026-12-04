"""Máquina de estados do pedido.

Toda mudança de status passa por transicionar(). Se o evento não é permitido
no status atual, a mudança é recusada. Os estados "em andamento"
(DEPOSITANDO, RETIRANDO, RECOLHENDO) ficam gravados no banco junto com o
campo `desde`, então nada importante vive só na memória: se o servidor
reiniciar no meio de uma operação, a tarefa de prazos desfaz sozinha.

    compra -> NA_FILA --reservar--> RESERVADO --iniciar_deposito--> DEPOSITANDO
                                        ^                               |  porta abriu e fechou
                                        +------- deposito_falhou -------+--> PRONTO
                                                                              |
                        RETIRADO <--porta_abriu-- RETIRANDO <--iniciar_retirada
                                                     |  porta não abriu
                                                     +--retirada_falhou--> PRONTO (código continua valendo)

             DEVOLVIDO <--recolher-- RECOLHENDO <--iniciar_recolha-- EXPIRADO <--expirar-- PRONTO

    NA_FILA e RESERVADO --cancelar--> CANCELADO (estorno simulado)

    As operações "-ANDO" que não abrem a porta a tempo voltam ao status anterior
    (deposito_falhou, retirada_falhou, recolha_falhou).

aplicar() é a versão que grava no banco: calcula o novo status com
transicionar() e só salva se ninguém mudou o pedido no meio do caminho.
"""

# (status atual, evento) -> novo status
TRANSICOES = {
    ("NA_FILA", "reservar"): "RESERVADO",
    ("RESERVADO", "iniciar_deposito"): "DEPOSITANDO",
    ("DEPOSITANDO", "depositar"): "PRONTO",
    ("DEPOSITANDO", "deposito_falhou"): "RESERVADO",
    ("PRONTO", "iniciar_retirada"): "RETIRANDO",
    ("RETIRANDO", "porta_abriu"): "RETIRADO",
    ("RETIRANDO", "retirada_falhou"): "PRONTO",
    ("PRONTO", "expirar"): "EXPIRADO",
    ("EXPIRADO", "iniciar_recolha"): "RECOLHENDO",
    ("RECOLHENDO", "recolher"): "DEVOLVIDO",
    ("RECOLHENDO", "recolha_falhou"): "EXPIRADO",
    ("NA_FILA", "cancelar"): "CANCELADO",
    ("RESERVADO", "cancelar"): "CANCELADO",
}

STATUS_INICIAL = "NA_FILA"

# Pedidos nesses status "moram" numa porta: é a ÚNICA fonte de ocupação.
OCUPAM_PORTA = ["RESERVADO", "DEPOSITANDO", "PRONTO", "RETIRANDO", "EXPIRADO", "RECOLHENDO"]
# A porta foi destravada pelo PC e espera o sensor.
EM_OPERACAO = ["DEPOSITANDO", "RETIRANDO", "RECOLHENDO"]
# O cliente pode pedir um código novo.
PODE_GERAR_CODIGO = ["RESERVADO", "DEPOSITANDO", "PRONTO"]
FINAIS = ["RETIRADO", "CANCELADO", "DEVOLVIDO"]

# Texto do evento gravado a cada transição (aparece no painel)
DESCRICAO = {
    "RESERVADO": "porta {porta} reservada",
    "DEPOSITANDO": "porta {porta} destravada para depósito",
    "PRONTO": "depositado na porta {porta}, pronto para retirada",
    "RETIRANDO": "código aceito, porta {porta} destravada",
    "RETIRADO": "cliente abriu a porta {porta} e retirou",
    "EXPIRADO": "prazo de retirada vencido (porta {porta})",
    "RECOLHENDO": "porta {porta} destravada para recolha",
    "DEVOLVIDO": "recolhido da porta {porta} pelo lojista",
    "NA_FILA": "entrou na fila de portas",
    "CANCELADO": "pedido cancelado, estorno simulado",
}


class TransicaoInvalida(Exception):
    pass


def transicionar(status_atual: str, evento: str) -> str:
    """Devolve o novo status, ou levanta TransicaoInvalida."""
    try:
        return TRANSICOES[(status_atual, evento)]
    except KeyError:
        raise TransicaoInvalida(f"'{evento}' não é permitido com o pedido em {status_atual}") from None


def aplicar(pedido: dict, evento: str, **campos) -> dict:
    """Aplica o evento ao pedido no banco e devolve o pedido atualizado.

    Levanta TransicaoInvalida se o evento não vale no status atual OU se
    outra requisição mudou o pedido antes.
    """
    from backend import db  # import aqui para transicionar() continuar sem banco

    novo = transicionar(pedido["status"], evento)
    atualizado = db.atualizar_pedido_se(
        pedido["_id"], pedido["status"], {"status": novo, "desde": db.agora(), **campos}
    )
    if atualizado is None:
        raise TransicaoInvalida(f"o pedido {pedido['_id']} mudou de status antes de '{evento}'")
    porta = atualizado.get("porta_id") or pedido.get("porta_id")
    detalhe = DESCRICAO.get(novo, novo).format(porta=porta)
    db.registrar_evento(f"PEDIDO_{novo}", detalhe, porta_id=porta, pedido_id=pedido["_id"])
    return atualizado
