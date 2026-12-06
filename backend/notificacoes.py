"""Avisos para o cliente (porta reservada, pronto para retirada, prazo vencido...).

Toda notificação fica gravada no banco (a loja mostra em "Avisos") e:
  - NOTIFICACAO_MODO=log  (padrão): só imprime no terminal. Serve para a demo.
  - NOTIFICACAO_MODO=smtp: também manda e-mail pelas variáveis SMTP_*.
    O envio roda numa thread separada para não travar o armário esperando
    o servidor de e-mail.

O código de retirada NUNCA vai na mensagem: o e-mail pode ser lido por
quem tiver acesso à caixa ou ficar em log. O cliente vê o código na loja,
logado, e pode gerar um novo quando quiser.
"""
import smtplib
import ssl
import threading
from email.message import EmailMessage

from backend import config, db

MODELOS = {
    "reservado": (
        "Sua porta foi reservada",
        "Olá, {nome}! A porta {porta} do {local} foi reservada para o seu pedido ({produto}). "
        "Avisamos de novo quando ele estiver lá dentro.",
    ),
    "pronto": (
        "Seu pedido está pronto para retirada",
        "Olá, {nome}! Seu pedido ({produto}) está na porta {porta} do {local}. "
        "Retire até {prazo}. Para abrir, entre em {url}/loja, veja seu código e digite no teclado do armário.",
    ),
    "expirado": (
        "O prazo de retirada acabou",
        "Olá, {nome}. O prazo para retirar seu pedido ({produto}) acabou e o código não vale mais. "
        "A loja vai recolher o pedido e entrar em contato.",
    ),
    "cancelado": (
        "Pedido cancelado",
        "Olá, {nome}. Seu pedido ({produto}) foi cancelado e o pagamento foi estornado (simulado).",
    ),
}


def avisar(pedido: dict, tipo: str) -> None:
    assunto, modelo = MODELOS[tipo]
    prazo = pedido.get("expira_em")
    texto = modelo.format(
        nome=pedido.get("cliente_nome", ""),
        produto=pedido["produto"],
        porta=pedido.get("porta_id"),
        local=config.LOCAL_ARMARIO,
        prazo=prazo.astimezone().strftime("%d/%m às %H:%M") if prazo else "",
        url=config.URL_PUBLICA,
    )
    para = pedido["cliente_email"]
    db.registrar_notificacao(para, assunto, texto, pedido_id=pedido["_id"])
    db.registrar_evento("CLIENTE_AVISADO", f"cliente avisado: {assunto}", porta_id=pedido.get("porta_id"), pedido_id=pedido["_id"])
    if config.NOTIFICACAO_MODO == "smtp" and config.SMTP_HOST:
        threading.Thread(target=_enviar_email, args=(para, assunto, texto), daemon=True).start()
    else:
        print(f"[aviso para {para}] {assunto}: {texto}", flush=True)


def _enviar_email(para: str, assunto: str, texto: str) -> None:
    mensagem = EmailMessage()
    mensagem["From"] = config.SMTP_REMETENTE
    mensagem["To"] = para
    mensagem["Subject"] = assunto
    mensagem.set_content(texto)
    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORTA, timeout=10) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if config.SMTP_USUARIO:
                smtp.login(config.SMTP_USUARIO, config.SMTP_SENHA)
            smtp.send_message(mensagem)
    except (OSError, smtplib.SMTPException) as erro:
        db.registrar_evento("ALERTA_EMAIL_FALHOU", f"{type(erro).__name__}: {erro}"[:100])
