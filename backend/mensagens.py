"""Textos do LCD (16 colunas x 2 linhas, sem acento).

Quem define os textos é a Interface; este arquivo existe para dar para mudar
a mensagem sem mexer na lógica. O teste test_mensagens_cabem_no_lcd confere
o limite de 16 caracteres de cada linha.
"""

REPOUSO = ("Digite o codigo", "e aperte #")
DEPOSITO = ("Porta {porta} aberta", "Deposite e feche")
RETIRADA = ("Porta {porta} aberta", "Retire e feche")
RECOLHA = ("Recolha porta {porta}", "Retire e feche")
INVALIDO = ("Codigo invalido", "Restam {restantes} tent.")
BLOQUEADO = ("Bloqueado", "Aguarde {segundos}s")
VENCIDO = ("Prazo vencido", "Fale com a loja")
NAO_PRONTO = ("Pedido ainda nao", "foi depositado")
JA_DESTRAVADA = ("Porta {porta} ja", "esta destravada")
FALHA = ("Falha ao abrir", "Tente de novo")
MESTRE_ABRIU = ("Codigo mestre", "Portas abertas")
MESTRE_TRANCOU = ("Codigo mestre", "Portas trancadas")
LOJA_ABRIU = ("Loja abriu", "{quais}")       # quais: "porta 1" ou "todas as portas"
LOJA_TRANCOU = ("Loja trancou", "{quais}")


def lcd(mensagem: tuple[str, str], **valores) -> str:
    """Monta o comando do protocolo: LCD linha1|linha2."""
    linha1, linha2 = (parte.format(**valores) for parte in mensagem)
    return f"LCD {linha1}|{linha2}"
