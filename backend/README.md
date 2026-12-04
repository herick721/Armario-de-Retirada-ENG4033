# Backend e segurança

API em Python (FastAPI) + MongoDB + ponte serial com o Arduino. É o único que
mexe no banco e muda o status de um pedido. Contratos (fluxo, estados,
protocolo serial e rotas) em [`docs/contratos.md`](../docs/contratos.md);
site de teste e e-mail em [`docs/deploy.md`](../docs/deploy.md).

## Rodar

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt

# MongoDB precisa estar rodando (padrão: mongodb://localhost:27017)
export SECRET_KEY="uma-frase-longa-e-aleatoria"      # Windows: set SECRET_KEY=...
export PAINEL_SENHA="outra-senha"

python -m backend.main --fake                 # sem Arduino: bancada do painel e terminal fazem o hardware
python -m backend.main                        # com o Arduino em SERIAL_PORT (padrão /dev/ttyACM0)
python -m backend.main --fake --host 0.0.0.0  # abre na rede local (celular na mesma Wi-Fi)
```

| Endereço | O quê |
|---|---|
| http://localhost:8000/loja | loja do cliente: criar conta, comprar, meus pedidos, código |
| http://localhost:8000/painel | painel do lojista (usuário `lojista`, senha `PAINEL_SENHA`) |
| http://localhost:8000/docs | documentação da API |

Variáveis de ambiente (todas em `config.py`): `SECRET_KEY`, `PAINEL_USUARIO`,
`PAINEL_SENHA`, `MONGO_URL`, `MONGO_DB`, `SERIAL_PORT`, `NUM_PORTAS`,
`LOCAL_ARMARIO`, `PRAZO_RETIRADA_MIN` (padrão 48 h), `PRAZO_DEPOSITO_MIN`
(padrão 4 h), `COOKIE_SEGURO`, `URL_PUBLICA`, `NOTIFICACAO_MODO` e `SMTP_*`.
Na demo, `PRAZO_RETIRADA_MIN=2` mostra a expiração sem esperar.

## Testes

```bash
pytest backend -v
```

Rodam sem MongoDB (mongomock) e sem Arduino, com relógio controlável
(`db.avancar_relogio`). Cobrem contas e sessão, compra com reserva ou fila,
fila andando, depósito, retirada que só conta quando a porta abre, porta que
não abre (código continua valendo), código novo invalidando o antigo,
bloqueio do teclado, expiração e recolha, violação e reinício do servidor e do
Arduino no meio de uma operação.

## Testar o fluxo inteiro no modo `--fake`

1. Na loja, crie uma conta e compre. Com porta livre aparece a porta e o
   código em **Meus pedidos**. Compre com mais duas contas: a terceira entra na fila.
2. No painel, clique **Depositar** no primeiro pedido. Na bancada, **Abrir 1**
   e **Fechar 1**. A loja muda para "Pronto na porta 1" e chega um aviso.
3. No terminal do servidor, digite `CODE <código>` (ou use **Código válido 1**
   na bancada) e depois **Abrir 1** / **Fechar 1**. O pedido vira "Retirado" e
   a porta 1 vai para o primeiro da fila, que recebe o aviso.

## Arquivos

| Arquivo | Faz |
|---|---|
| `api.py` | rotas da API e as páginas da pasta `interface/` |
| `armario.py` | regras: compra, fila, depósito, retirada, recolha, prazos, violação |
| `estados.py` | máquina de estados do pedido; `aplicar()` grava de forma atômica |
| `codigos.py` | gera e identifica códigos (só HMAC no banco); bloqueio do teclado |
| `contas.py` | contas de cliente (scrypt), login e sessão |
| `notificacoes.py` | avisos ao cliente (log ou e-mail por SMTP) |
| `catalogo.py` | produtos e preços (o preço do pedido vem daqui) |
| `mensagens.py` | textos do LCD |
| `serial_bridge.py` | protocolo serial, PING/PONG, reconexão, modo fake |
| `tarefas.py` | thread que chama `verificar_prazos()` a cada segundo |
| `db.py` | único arquivo que fala com o MongoDB; relógio único |
| `config.py` | variáveis de ambiente e regras de negócio (prazos, limites) |

## Eventos (para o painel)

Todo evento tem `nivel` (`info` ou `alerta`) e um `detalhe` legível. Os
alertas: `ALERTA_VIOLACAO` (porta abriu sem UNLOCK, manda `BEEP ALARM`),
`ALERTA_CODIGO_REUSADO`, `ALERTA_TECLADO_BLOQUEADO`, `ALERTA_PORTA_ABERTA_DEMAIS`
(mais de 60 s), `ALERTA_PRAZO_VENCIDO` (recolher), `ALERTA_DEPOSITO_ATRASADO` e
`ALERTA_EMAIL_FALHOU`.

O código digitado nunca vai para o log, para o painel nem para os avisos.
