"""Contas de cliente: criar conta, login e sessão.

Senha:
  - guardada com scrypt (hashlib, já vem no Python), com sal aleatório de
    16 bytes por usuário. scrypt é lento e gasta memória de propósito, então
    testar senhas em massa num banco vazado fica caro;
  - comparada com compare_digest (tempo constante);
  - quando o e-mail não existe, calcula um scrypt "de mentira" mesmo assim,
    para a resposta demorar o mesmo e não revelar quem tem conta.

Sessão:
  - token aleatório de 32 bytes num cookie HttpOnly (o JavaScript da página
    não lê, então um XSS não rouba a sessão) e SameSite=Lax (outro site não
    consegue fazer POST com o cookie do cliente);
  - no banco fica só o sha256 do token, igual à ideia do HMAC dos códigos.

Força bruta no login: 5 senhas erradas para o mesmo e-mail em 15 min
bloqueiam novas tentativas desse e-mail até a janela passar.
"""
import hashlib
import hmac
import re
import secrets
import threading
from datetime import timedelta

from backend import config, db

N, R, P = 2**14, 8, 1  # custo do scrypt (~16 MB de memória por cálculo)
TENTATIVAS_LOGIN = 5
JANELA_LOGIN = timedelta(minutes=15)
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class ContaInvalida(Exception):
    """Dados de cadastro ou login recusados (vira 400/401/409 na API)."""


class MuitasTentativas(Exception):
    pass


def hash_senha(senha: str, sal: bytes | None = None) -> str:
    sal = sal or secrets.token_bytes(16)
    chave = hashlib.scrypt(senha.encode(), salt=sal, n=N, r=R, p=P, dklen=32)
    return f"scrypt${N}${R}${P}${sal.hex()}${chave.hex()}"


def conferir_senha(senha: str, guardado: str) -> bool:
    _, n, r, p, sal, chave = guardado.split("$")
    calculado = hashlib.scrypt(senha.encode(), salt=bytes.fromhex(sal), n=int(n), r=int(r), p=int(p), dklen=32)
    return hmac.compare_digest(calculado.hex(), chave)


_HASH_FALSO = hash_senha("senha-que-ninguem-usa")


def normalizar_email(email: str) -> str:
    return email.strip().lower()


def criar_conta(nome: str, email: str, senha: str) -> dict:
    nome, email = nome.strip(), normalizar_email(email)
    if not nome:
        raise ContaInvalida("informe seu nome")
    if not _EMAIL.fullmatch(email):
        raise ContaInvalida("e-mail inválido")
    if len(senha) < 8:
        raise ContaInvalida("a senha precisa ter pelo menos 8 caracteres")
    cliente = {"_id": email, "nome": nome, "senha_hash": hash_senha(senha), "criado_em": db.agora()}
    if not db.inserir_cliente(cliente):
        raise ContaInvalida("já existe uma conta com esse e-mail")
    db.registrar_evento("CONTA_CRIADA", f"nova conta de cliente: {nome}")
    return cliente


# e-mail -> lista de horários de senha errada (memória basta: é proteção, não dado)
_erros_login: dict[str, list] = {}
_lock_login = threading.Lock()


def _tentativas_recentes(email: str) -> list:
    limite = db.agora() - JANELA_LOGIN
    with _lock_login:
        recentes = [t for t in _erros_login.get(email, []) if t > limite]
        _erros_login[email] = recentes
        return recentes


def autenticar(email: str, senha: str) -> dict:
    email = normalizar_email(email)
    if len(_tentativas_recentes(email)) >= TENTATIVAS_LOGIN:
        raise MuitasTentativas("muitas tentativas, espere alguns minutos")
    cliente = db.buscar_cliente(email)
    ok = conferir_senha(senha, cliente["senha_hash"] if cliente else _HASH_FALSO)
    if not (cliente and ok):
        with _lock_login:
            _erros_login.setdefault(email, []).append(db.agora())
        raise ContaInvalida("e-mail ou senha incorretos")
    with _lock_login:
        _erros_login.pop(email, None)
    return cliente


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def abrir_sessao(email: str) -> str:
    token = secrets.token_urlsafe(32)
    db.inserir_sessao(_hash_token(token), email, db.agora() + timedelta(days=config.DURACAO_SESSAO_DIAS))
    return token


def cliente_da_sessao(token: str | None) -> dict | None:
    if not token:
        return None
    sessao = db.buscar_sessao(_hash_token(token))
    return db.buscar_cliente(sessao["email"]) if sessao else None


def fechar_sessao(token: str | None) -> None:
    if token:
        db.apagar_sessao(_hash_token(token))
