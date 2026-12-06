"""Acesso ao MongoDB. É o ÚNICO arquivo que conversa com o banco.

Coleções:
  - pedidos:  _id, cliente_email, cliente_nome, produto_id, produto, preco, status,
              desde, codigo_hmac, porta_id, prazo_deposito, expira_em, porta_abriu, ...
  - portas:   _id, aberta, aberta_desde, alertou_aberta, manual_ate
              (só o que vem do sensor; quem ocupa a porta é o pedido que aponta para ela)
  - clientes: _id (e-mail), nome, senha_hash, criado_em
  - sessoes:  _id (sha256 do token), email, expira_em
  - notificacoes: quando, para, assunto, texto, pedido_id
  - eventos:  quando, tipo, nivel, porta_id, pedido_id, detalhe
  - teclado:  um único documento com o contador de erros e o bloqueio
"""
from datetime import datetime, timedelta, timezone

from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument

from backend import config, estados

_db = None
_desvio = timedelta(0)  # só os testes e a demo mexem: "adianta o relógio"


def conectar(database=None):
    """Abre a conexão. Os testes passam um banco falso (mongomock)."""
    global _db
    if database is None:
        # tz_aware: devolve as datas com fuso (UTC), igual a como foram gravadas
        cliente = MongoClient(config.MONGO_URL, serverSelectionTimeoutMS=3000, tz_aware=True)
        cliente.admin.command("ping")  # falha logo se o MongoDB não estiver rodando
        database = cliente[config.MONGO_DB]
    _db = database
    _db.pedidos.create_index("codigo_hmac")  # a retirada busca pedido pelo HMAC
    _db.pedidos.create_index([("status", ASCENDING), ("criado_em", ASCENDING)])
    for porta_id in range(1, config.NUM_PORTAS + 1):
        # upsert: cria a porta só se ainda não existir
        _db.portas.update_one(
            {"_id": porta_id},
            {"$setOnInsert": {"aberta": False, "aberta_desde": None, "alertou_aberta": False, "manual_ate": None}},
            upsert=True,
        )


def apagar_tudo():
    """Só para o botão 'Reiniciar demonstração' (modo demo)."""
    for nome in ["pedidos", "portas", "eventos", "teclado", "notificacoes"]:
        _db[nome].delete_many({})
    conectar(_db)


# ---------- relógio único ----------

def agora():
    return datetime.now(timezone.utc) + _desvio


def avancar_relogio(segundos: float) -> None:
    global _desvio
    _desvio += timedelta(seconds=segundos)


def zerar_relogio() -> None:
    global _desvio
    _desvio = timedelta(0)


# ---------- pedidos ----------

def inserir_pedido(pedido: dict) -> None:
    _db.pedidos.insert_one(pedido)


def buscar_pedido(pedido_id: str) -> dict | None:
    return _db.pedidos.find_one({"_id": pedido_id})


def listar_pedidos(filtro: dict | None = None, limite: int = 0) -> list[dict]:
    return list(_db.pedidos.find(filtro or {}).sort([("criado_em", DESCENDING), ("_id", DESCENDING)]).limit(limite))


def pedidos_do_cliente(email: str) -> list[dict]:
    return listar_pedidos({"cliente_email": email})


def atualizar_pedido_se(pedido_id: str, status_esperado: str, campos: dict) -> dict | None:
    """Muda o pedido SÓ se ele ainda estiver em status_esperado (operação atômica)."""
    return _db.pedidos.find_one_and_update(
        {"_id": pedido_id, "status": status_esperado},
        {"$set": campos},
        return_document=ReturnDocument.AFTER,
    )


def buscar_pedidos_por_hmac(codigo_hmac: str) -> list[dict]:
    return list(_db.pedidos.find({"codigo_hmac": codigo_hmac}))


def existe_codigo_ativo(codigo_hmac: str) -> bool:
    """Ativo = pedido que ainda pode vir a ser retirado com esse código."""
    return _db.pedidos.find_one(
        {"codigo_hmac": codigo_hmac, "status": {"$in": estados.PODE_GERAR_CODIGO + ["RETIRANDO"]}}
    ) is not None


def fila() -> list[dict]:
    """Pedidos esperando porta, do mais antigo para o mais novo."""
    return list(_db.pedidos.find({"status": "NA_FILA"}).sort([("criado_em", ASCENDING), ("_id", ASCENDING)]))


def posicao_na_fila(pedido: dict) -> int | None:
    if pedido["status"] != "NA_FILA":
        return None
    for posicao, p in enumerate(fila(), start=1):
        if p["_id"] == pedido["_id"]:
            return posicao
    return None


def pedido_na_porta(porta_id: int) -> dict | None:
    return _db.pedidos.find_one({"porta_id": porta_id, "status": {"$in": estados.OCUPAM_PORTA}})


def operacao_na_porta(porta_id: int) -> dict | None:
    return _db.pedidos.find_one({"porta_id": porta_id, "status": {"$in": estados.EM_OPERACAO}})


def operacoes_vencidas(limite: datetime) -> list[dict]:
    """Porta destravada antes de `limite` que nunca abriu."""
    return list(_db.pedidos.find({
        "status": {"$in": estados.EM_OPERACAO}, "porta_abriu": {"$ne": True}, "desde": {"$lte": limite},
    }))


def listar_vencidos(momento: datetime) -> list[dict]:
    """Pedidos PRONTOS cujo prazo de retirada já passou."""
    return list(_db.pedidos.find({"status": "PRONTO", "expira_em": {"$lte": momento}}))


def reservas_atrasadas(momento: datetime) -> list[dict]:
    """Reservas cujo prazo de depósito passou e ainda não geraram alerta."""
    return list(_db.pedidos.find({
        "status": "RESERVADO", "prazo_deposito": {"$lte": momento}, "alertou_atraso": {"$ne": True},
    }))


def marcar_pedido(pedido_id: str, **campos) -> None:
    """Muda campos que não são status (ex.: porta_abriu, codigo_hmac)."""
    _db.pedidos.update_one({"_id": pedido_id}, {"$set": campos})


def trocar_codigo(pedido_id: str, codigo_hmac: str) -> bool:
    r = _db.pedidos.update_one(
        {"_id": pedido_id, "status": {"$in": estados.PODE_GERAR_CODIGO}},
        {"$set": {"codigo_hmac": codigo_hmac}},
    )
    return r.modified_count == 1


# ---------- portas ----------

def listar_portas() -> list[dict]:
    return list(_db.portas.find().sort("_id"))


def buscar_porta(porta_id: int) -> dict | None:
    return _db.portas.find_one({"_id": porta_id})


def atualizar_porta(porta_id: int, **campos) -> None:
    _db.portas.update_one({"_id": porta_id}, {"$set": campos})


# ---------- clientes e sessões ----------

def inserir_cliente(cliente: dict) -> bool:
    if _db.clientes.find_one({"_id": cliente["_id"]}):
        return False
    _db.clientes.insert_one(cliente)
    return True


def buscar_cliente(email: str) -> dict | None:
    return _db.clientes.find_one({"_id": email})


def inserir_sessao(token_hash: str, email: str, expira_em: datetime) -> None:
    _db.sessoes.insert_one({"_id": token_hash, "email": email, "expira_em": expira_em})


def buscar_sessao(token_hash: str) -> dict | None:
    return _db.sessoes.find_one({"_id": token_hash, "expira_em": {"$gt": agora()}})


def apagar_sessao(token_hash: str) -> None:
    _db.sessoes.delete_one({"_id": token_hash})


# ---------- notificações ----------

def registrar_notificacao(para: str, assunto: str, texto: str, pedido_id=None) -> None:
    _db.notificacoes.insert_one({
        "quando": agora(), "para": para, "assunto": assunto, "texto": texto, "pedido_id": pedido_id,
    })


def notificacoes_de(email: str, limite: int = 10) -> list[dict]:
    return list(_db.notificacoes.find({"para": email}, {"_id": 0}).sort([("quando", DESCENDING)]).limit(limite))


# ---------- teclado (bloqueio por tentativas) ----------

def ler_teclado() -> dict:
    padrao = {"_id": 1, "erros": 0, "bloqueios": 0, "bloqueado_ate": None, "ultimo_erro": None}
    return {**padrao, **(_db.teclado.find_one({"_id": 1}) or {})}


def salvar_teclado(**campos) -> None:
    _db.teclado.update_one({"_id": 1}, {"$set": campos}, upsert=True)


# ---------- eventos ----------

def registrar_evento(tipo: str, detalhe: str = "", porta_id=None, pedido_id=None) -> None:
    _db.eventos.insert_one({
        "quando": agora(),
        "tipo": tipo,
        "nivel": "alerta" if tipo.startswith("ALERTA_") else "info",
        "porta_id": porta_id,
        "pedido_id": pedido_id,
        "detalhe": detalhe or tipo.replace("_", " ").lower(),
    })


def listar_eventos(limite: int = 50) -> list[dict]:
    # _id do Mongo cresce com a inserção: desempata eventos do mesmo milissegundo
    eventos = _db.eventos.find().sort([("quando", DESCENDING), ("_id", DESCENDING)]).limit(limite)
    return [{k: v for k, v in e.items() if k != "_id"} for e in eventos]
