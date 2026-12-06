"""Catálogo da loja. O backend é a fonte da verdade do nome e do preço:
o pedido guarda o preço daqui, não o que o navegador mandou.

Os ids são os mesmos de data-produto nos cards de interface/loja.html.
"""

PRODUTOS = {
    "caneca": {"nome": "Caneca Stitch", "preco": 39.90},
    "caderno": {"nome": "Caderno salsicha - mini", "preco": 44.90},
    "garrafa": {"nome": "Garrafa térmica colorida", "preco": 89.90},
}


def listar() -> list[dict]:
    return [{"id": pid, **dados} for pid, dados in PRODUTOS.items()]


def buscar(produto_id: str) -> dict | None:
    dados = PRODUTOS.get(produto_id)
    return {"id": produto_id, **dados} if dados else None
