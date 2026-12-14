"""Geração e proteção dos códigos de retirada.

Regras (seção Segurança do documento do projeto):
  - gerar com `secrets` (aleatório criptográfico), NUNCA com `random`;
  - guardar no banco só o HMAC(SECRET_KEY, código), nunca o código;
  - gerar de novo se colidir com um código ativo;
  - o cliente pode pedir um código novo quando quiser: o HMAC novo substitui
    o antigo, então o código anterior para de funcionar na hora;
  - só abre a porta de pedido PRONTO e dentro do prazo;
  - uso único: o pedido vira RETIRADO quando a porta abre de verdade;
  - 3 erros seguidos bloqueiam o teclado por 60 s; cada novo bloqueio dobra
    o tempo, até 15 min. Os erros zeram após 15 min sem errar e os bloqueios
    após 30 min, então quem errou e foi embora não prejudica o próximo.
  - código mestre (config.CODIGO_MESTRE_HMAC): também só o HMAC. Durante o
    bloqueio o teclado ainda confere TENTATIVAS_NO_BLOQUEIO códigos, para o
    lojista conseguir usar o mestre; o resto é ignorado até o bloqueio
    acabar, então ninguém fica chutando o mestre com o teclado bloqueado.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

from backend import config, db


def calcular_hmac(codigo: str) -> str:
    """Impressão digital do código, que só quem tem a SECRET_KEY consegue calcular.

    Um hash simples (sha256 do código) não serve: só existem 1 milhão de
    códigos de 6 dígitos, então daria para testar todos em segundos.
    Com HMAC, sem a chave o banco vazado não revela nada.
    """
    return hmac.new(config.SECRET_KEY.encode(), codigo.encode(), hashlib.sha256).hexdigest()


def gerar_codigo() -> tuple[str, str]:
    """Devolve (codigo, codigo_hmac). O código em texto só existe nesta resposta."""
    while True:
        codigo = f"{secrets.randbelow(10**6):06d}"  # 000000 a 999999
        codigo_hmac = calcular_hmac(codigo)
        if codigo_hmac != config.CODIGO_MESTRE_HMAC and not db.existe_codigo_ativo(codigo_hmac):
            return codigo, codigo_hmac


# ---------- validação ----------

def eh_codigo_mestre(codigo: str) -> bool:
    mestre = config.CODIGO_MESTRE_HMAC
    return mestre is not None and hmac.compare_digest(calcular_hmac(codigo), mestre)


def identificar(codigo: str) -> tuple[dict | None, str]:
    """Descobre a que pedido o código pertence. NÃO muda nada no banco.

    Devolve (pedido, motivo). motivo:
      ok            pedido PRONTO e no prazo: pode destravar
      em_andamento  a porta desse pedido já está destravada (digitou de novo)
      nao_pronto    pedido existe mas o lojista ainda não depositou
      vencido       prazo de retirada acabou
      ja_usado      pedido já retirado (suspeito: código velho digitado de novo)
      inexistente   nenhum pedido com esse código
    O serial_bridge já garante 6 dígitos, então não confere formato aqui.
    """
    agora = db.agora()
    candidatos = db.buscar_pedidos_por_hmac(calcular_hmac(codigo))
    por_status = {}
    for pedido in candidatos:
        por_status.setdefault(pedido["status"], pedido)

    pronto = por_status.get("PRONTO")
    if pronto and pronto["expira_em"] > agora:
        return pronto, "ok"
    if "RETIRANDO" in por_status:
        return por_status["RETIRANDO"], "em_andamento"
    for status in ("RESERVADO", "DEPOSITANDO"):
        if status in por_status:
            return por_status[status], "nao_pronto"
    for status in ("PRONTO", "EXPIRADO", "RECOLHENDO", "DEVOLVIDO"):
        if status in por_status:
            return por_status[status], "vencido"
    if "RETIRADO" in por_status:
        return por_status["RETIRADO"], "ja_usado"
    return None, "inexistente"


# Motivos que contam como erro para o bloqueio. "vencido" e "em_andamento"
# vêm de quem tem um código de verdade, então não punem o teclado.
CONTA_COMO_ERRO = {"inexistente", "ja_usado", "nao_pronto"}


# ---------- bloqueio por tentativas ----------

def segundos_de_bloqueio() -> int:
    """Quanto falta para o teclado destravar (0 = liberado)."""
    ate = db.ler_teclado().get("bloqueado_ate")
    if ate is None:
        return 0
    falta = (ate - db.agora()).total_seconds()
    return max(0, int(falta + 0.999))  # arredonda para cima


def registrar_erro() -> tuple[int, int]:
    """Conta um erro. Devolve (tentativas_restantes, segundos_de_bloqueio)."""
    agora = db.agora()
    teclado = db.ler_teclado()
    erros, bloqueios = teclado["erros"], teclado["bloqueios"]
    ultimo = teclado["ultimo_erro"]
    if ultimo is None or (agora - ultimo).total_seconds() > config.ZERAR_ERROS_APOS:
        erros = 0
    if ultimo is None or (agora - ultimo).total_seconds() > config.ZERAR_BLOQUEIOS_APOS:
        bloqueios = 0

    erros += 1
    if erros < config.ERROS_PARA_BLOQUEAR:
        db.salvar_teclado(erros=erros, bloqueios=bloqueios, ultimo_erro=agora)
        return config.ERROS_PARA_BLOQUEAR - erros, 0
    bloqueios += 1
    duracao = min(config.BLOQUEIO_INICIAL * 2 ** (bloqueios - 1), config.BLOQUEIO_MAXIMO)
    db.salvar_teclado(erros=0, bloqueios=bloqueios, ultimo_erro=agora, tentativas_no_bloqueio=0,
                      bloqueado_ate=agora + timedelta(seconds=duracao))
    return 0, duracao


def gastar_tentativa_no_bloqueio() -> bool:
    """Teclado bloqueado e chegou um código. False = acabaram as tentativas: ignora."""
    usadas = db.ler_teclado()["tentativas_no_bloqueio"]
    if usadas >= config.TENTATIVAS_NO_BLOQUEIO:
        return False
    db.salvar_teclado(tentativas_no_bloqueio=usadas + 1)
    return True


def registrar_acerto() -> None:
    db.salvar_teclado(erros=0, bloqueios=0, bloqueado_ate=None, ultimo_erro=None, tentativas_no_bloqueio=0)


def destravar_teclado() -> None:
    """Botão do painel: o lojista libera o teclado na hora."""
    registrar_acerto()
