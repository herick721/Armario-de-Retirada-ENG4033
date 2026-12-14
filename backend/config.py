"""Configurações e regras de negócio, num lugar só.

Nada de senha ou chave escrita no código: quem roda o servidor define isso
no terminal (veja backend/README.md). Os valores padrão servem só para
desenvolvimento. Os prazos também vêm do ambiente para dar para encurtar
tudo na demonstração (ex.: PRAZO_RETIRADA_MIN=2).
"""
import hashlib
import hmac
import os
import sys


def _int(nome, padrao):
    return int(os.getenv(nome, padrao))


MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "armario")

# Chave do HMAC dos códigos. Se vazar, os códigos guardados no banco ficam
# vulneráveis; por isso ela nunca vai para o GitHub. Trocar a chave invalida
# todos os códigos ativos (o cliente só precisa gerar um código novo).
SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY:
    SECRET_KEY = "chave-de-desenvolvimento-NAO-use-em-producao"
    print("AVISO: SECRET_KEY não definida, usando chave de desenvolvimento.", file=sys.stderr)

# Login do painel (HTTP Basic)
PAINEL_USUARIO = os.getenv("PAINEL_USUARIO", "lojista")
PAINEL_SENHA = os.getenv("PAINEL_SENHA", "trocar-esta-senha")
if PAINEL_SENHA == "trocar-esta-senha":
    print("AVISO: PAINEL_SENHA é a padrão. Defina outra antes de abrir o servidor na rede.", file=sys.stderr)

# Porta serial do Arduino (Linux: /dev/ttyACM0, Windows: COM3)
SERIAL_PORT = os.getenv("SERIAL_PORT", "/dev/ttyACM0")
SERIAL_BAUD = 115200

# ---------- armário ----------
NUM_PORTAS = _int("NUM_PORTAS", 2)
PORTAS = range(1, NUM_PORTAS + 1)
LOCAL_ARMARIO = os.getenv("LOCAL_ARMARIO", "armário da loja")

# ---------- prazos (minutos) ----------
PRAZO_RETIRADA_MIN = _int("PRAZO_RETIRADA_MIN", 48 * 60)  # cliente retirar depois do depósito
PRAZO_DEPOSITO_MIN = _int("PRAZO_DEPOSITO_MIN", 4 * 60)   # lojista depositar depois da reserva (vira alerta)

# ---------- tempos curtos (segundos) ----------
# A chave da porta só dá um clique quando ela fecha: depois do UNLOCK a pessoa
# tem TRAVA_FIRMWARE segundos para abrir, mexer e fechar.
TRAVA_FIRMWARE = 30         # o firmware tranca sozinho se a porta não fechar nesse tempo
TEMPO_PARA_FECHAR = 33      # o backend espera um pouco mais, para não desfazer um DOOR CLOSED atrasado
TEMPO_MENSAGEM_LCD = 5      # mensagem temporária (código inválido etc.) antes de voltar ao repouso
TEMPO_SEM_PONG = 6          # sem PONG por mais que isso = Arduino fora do ar

# ---------- teclado ----------
ERROS_PARA_BLOQUEAR = 3
BLOQUEIO_INICIAL = 60       # segundos; dobra a cada novo bloqueio
BLOQUEIO_MAXIMO = 15 * 60
ZERAR_ERROS_APOS = 15 * 60  # sem errar por 15 min, o contador de erros zera
ZERAR_BLOQUEIOS_APOS = 30 * 60
TENTATIVAS_NO_BLOQUEIO = 3  # códigos que o teclado bloqueado ainda confere (só o mestre vale)

# ---------- código mestre ----------
# 6 dígitos do lojista para emergência: digitado no teclado, abre todas as
# portas (ou tranca todas, se alguma estiver destravada) e libera o teclado
# bloqueado. Vem do ambiente (CODIGO_MESTRE=246810) e o backend só guarda o
# HMAC, como os códigos dos clientes. Sem a variável, não existe código mestre.
_mestre = os.getenv("CODIGO_MESTRE", "")
if _mestre and not (len(_mestre) == 6 and _mestre.isdigit()):
    print("AVISO: CODIGO_MESTRE precisa ter 6 dígitos; código mestre desligado.", file=sys.stderr)
    _mestre = ""
CODIGO_MESTRE_HMAC = (hmac.new(SECRET_KEY.encode(), _mestre.encode(), hashlib.sha256).hexdigest()
                      if _mestre else None)
del _mestre

# ---------- contas de cliente ----------
DURACAO_SESSAO_DIAS = 7
COOKIE_SEGURO = os.getenv("COOKIE_SEGURO", "0") == "1"  # 1 quando o site estiver em HTTPS

# ---------- notificações ----------
# "log": grava no banco e imprime no terminal (padrão, serve para a demo)
# "smtp": manda e-mail de verdade com as variáveis SMTP_* abaixo
NOTIFICACAO_MODO = os.getenv("NOTIFICACAO_MODO", "log")
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORTA = _int("SMTP_PORTA", 587)
SMTP_USUARIO = os.getenv("SMTP_USUARIO", "")
SMTP_SENHA = os.getenv("SMTP_SENHA", "")
SMTP_REMETENTE = os.getenv("SMTP_REMETENTE", SMTP_USUARIO)
URL_PUBLICA = os.getenv("URL_PUBLICA", "http://localhost:8000")
