import pytest

from backend import estados
from backend.estados import TransicaoInvalida, transicionar


def test_caminho_feliz():
    assert transicionar("NA_FILA", "reservar") == "RESERVADO"
    assert transicionar("RESERVADO", "iniciar_deposito") == "DEPOSITANDO"
    assert transicionar("DEPOSITANDO", "depositar") == "PRONTO"
    assert transicionar("PRONTO", "iniciar_retirada") == "RETIRANDO"
    assert transicionar("RETIRANDO", "porta_abriu") == "RETIRADO"


def test_porta_que_nao_abre_volta_ao_status_anterior():
    assert transicionar("DEPOSITANDO", "deposito_falhou") == "RESERVADO"
    assert transicionar("RETIRANDO", "retirada_falhou") == "PRONTO"
    assert transicionar("RECOLHENDO", "recolha_falhou") == "EXPIRADO"


def test_expira_e_recolhe():
    assert transicionar("PRONTO", "expirar") == "EXPIRADO"
    assert transicionar("EXPIRADO", "iniciar_recolha") == "RECOLHENDO"
    assert transicionar("RECOLHENDO", "recolher") == "DEVOLVIDO"


@pytest.mark.parametrize("status,evento", [
    ("RETIRADO", "iniciar_retirada"),   # não retira duas vezes
    ("RESERVADO", "iniciar_retirada"),  # não retira sem depósito
    ("EXPIRADO", "iniciar_retirada"),   # não retira vencido
    ("PRONTO", "iniciar_deposito"),     # não deposita duas vezes
    ("NA_FILA", "iniciar_deposito"),    # não deposita sem porta
    ("PRONTO", "cancelar"),             # produto já está no armário
])
def test_transicoes_proibidas(status, evento):
    with pytest.raises(TransicaoInvalida):
        transicionar(status, evento)


def test_todo_status_tem_descricao_para_o_painel():
    destinos = set(estados.TRANSICOES.values())
    assert destinos <= set(estados.DESCRICAO)
