# Contratos do projeto

Fonte única dos três contratos: protocolo serial (Arduino ↔ PC), API (interface ↔
backend) e máquina de estados do pedido. A documentação interativa da API sai
sozinha do FastAPI em `http://localhost:8000/docs`.

## 1. Fluxo

1. **Compra.** O cliente entra na conta e compra. Se houver porta livre, o
   pedido já sai `RESERVADO` com a porta e o código. Se não houver, fica
   `NA_FILA` e o cliente vê a posição. Quando uma porta libera, a fila anda
   sozinha (o mais antigo primeiro) e o cliente recebe um aviso.
2. **Depósito.** O lojista vai até o armário e clica em **Depositar** no
   painel. A porta reservada destrava (`DEPOSITANDO`). Quando ela fecha (clique
   da chave), o pedido vira `PRONTO`, o prazo de retirada começa e o cliente é
   avisado. Se a porta não fechar em 30 s, o firmware tranca, o pedido volta a
   `RESERVADO` com um alerta no painel e é só clicar de novo.
3. **Retirada.** O cliente digita o código. Código certo: `RETIRANDO` +
   `UNLOCK`. O pedido só vira `RETIRADO` quando a porta **fecha depois de
   destravada**. Se ela não fechar em 30 s, o firmware tranca, o pedido volta a
   `PRONTO`, **o mesmo código continua valendo** e o painel mostra um alerta
   para o lojista conferir a porta.

   **O sensor só vê a porta fechar.** A chave fim de curso dá um clique quando a
   porta fecha e o firmware só conta esse clique com a porta destravada. Clique
   depois do `UNLOCK` = a porta abriu e fechou = a operação aconteceu. Ninguém
   vê a porta abrir: não existe "porta aberta", alarme de violação nem alerta de
   porta aberta demais. Sem clique em 30 s não dá para saber se a porta nem
   abriu ou se ficou aberta, por isso vira alerta.
4. **Código.** O banco guarda só o HMAC. O cliente vê o código na loja e pode
   gerar um novo quando quiser: o novo substitui o anterior na hora.
5. **Expiração.** Se o prazo passar, o pedido vira `EXPIRADO`, o cliente é
   avisado e o painel mostra um alerta. O lojista recolhe (`RECOLHENDO` →
   `DEVOLVIDO`) e a porta volta para a fila.
6. **Atraso do lojista.** Reserva sem depósito depois de `PRAZO_DEPOSITO_MIN`
   vira alerta no painel. O lojista pode cancelar (estorno simulado), o que
   libera a porta.

## 2. Máquina de estados (`backend/estados.py`)

| De | Evento | Para |
|---|---|---|
| NA_FILA | reservar | RESERVADO |
| RESERVADO | iniciar_deposito | DEPOSITANDO |
| DEPOSITANDO | depositar (`DOOR n CLOSED`) | PRONTO |
| DEPOSITANDO | deposito_falhou (sem clique em 30 s, ou `HELLO`) | RESERVADO |
| PRONTO | iniciar_retirada (código certo) | RETIRANDO |
| RETIRANDO | retirar (`DOOR n CLOSED`) | RETIRADO |
| RETIRANDO | retirada_falhou (sem clique em 30 s, ou `HELLO`) | PRONTO |
| PRONTO | expirar | EXPIRADO |
| EXPIRADO | iniciar_recolha | RECOLHENDO |
| RECOLHENDO | recolher (`DOOR n CLOSED`) | DEVOLVIDO |
| RECOLHENDO | recolha_falhou (sem clique em 30 s, ou `HELLO`) | EXPIRADO |
| NA_FILA, RESERVADO | cancelar | CANCELADO |

- **Ocupação da porta:** uma porta está ocupada quando um pedido em
  `RESERVADO`, `DEPOSITANDO`, `PRONTO`, `RETIRANDO`, `EXPIRADO` ou `RECOLHENDO`
  aponta para ela (`pedidos.porta_id`). As portas são `1..NUM_PORTAS`; não há
  coleção `portas` (o sensor não tem estado para guardar).
- **Nada importante fica em memória.** Os estados `-ANDO` têm o campo `desde`
  no banco. Se o servidor reiniciar no meio de uma operação, a tarefa de
  prazos desfaz sozinha. Se o Arduino reiniciar (`HELLO`), as operações em
  andamento são desfeitas na hora.

## 3. Protocolo serial

115200 baud, ASCII, uma mensagem por linha terminada em `\n`.

| Direção | Mensagem | Significado |
|---|---|---|
| Arduino → PC | `HELLO 2` | ligou, com 2 portas (trancou tudo) |
| Arduino → PC | `CODE 482913` | código digitado + `#` |
| Arduino → PC | `DOOR 1 CLOSED` | clique de fechar da porta 1 depois de um `UNLOCK` (ela abriu e fechou) |
| Arduino → PC | `PONG` | resposta ao `PING` |
| PC → Arduino | `UNLOCK 1` | destrava; o firmware tranca no clique de fechar, ou em 30 s se não houver clique |
| PC → Arduino | `LOCK 1` / `LOCK` | emergência: tranca a porta 1 / todas na hora (não gera `DOOR`) |
| PC → Arduino | `LCD linha1\|linha2` | até 16 caracteres por linha, sem acento |
| PC → Arduino | `BEEP OK` / `BEEP ERR` / `BEEP ALARM` | sinal sonoro |
| PC → Arduino | `PING` | a cada 2 s; sem `PING` por 6 s o firmware tranca tudo |

O que o firmware garante (`firmware/README.md`):

- `DOOR n CLOSED` sai no clique de fechar, e a trava fecha na mesma hora. Só
  conta com a porta destravada e depois do primeiro 1 s (antes disso é o servo
  tremendo a porta). Clique com a porta trancada é ignorado (esbarrão). Não
  existe `DOOR n OPEN`;
- trava automática de **30 s** depois do `UNLOCK` se não houver clique (é o
  tempo para abrir, mexer e fechar). O backend espera 33 s
  (`TEMPO_PARA_FECHAR`) antes de desfazer, para não brigar com um
  `DOOR CLOSED` atrasado;
- responde `PONG` a cada `PING`, **só enquanto o Arduino das travas responde**.
  Sem `PONG` por 6 s, o backend considera o Arduino fora do ar e recusa
  depósito/recolha com erro 503;
- o `HELLO` também é mandado de novo quando o firmware trancou tudo sem
  reiniciar: o `PING` voltou depois de 6 s, ou o Arduino das travas reiniciou
  ou voltou a responder. Como a porta pode ter ficado aberta, a operação
  desfeita vira alerta;
- `BEEP ALARM` continua no protocolo (rota de teste), mas o backend não usa:
  sem ver a porta abrir não há alarme de violação;
- não há LED por porta nem comando de LED.

Os textos do LCD ficam em `backend/mensagens.py` (um teste confere os 16
caracteres). Mensagens temporárias (código inválido etc.) voltam ao repouso
sozinhas depois de 5 s. Com o teclado bloqueado o PC manda `LCD
Bloqueado|Aguarde 59s` a cada segundo (contagem regressiva) até acabar.

## 4. API

Datas em ISO 8601 (UTC). Erros: `{"detail": "texto"}` com 400 (dados
inválidos), 401 (sem login ou senha errada), 404, 409 (status não permite),
429 (muitas tentativas de login) ou 503 (Arduino fora do ar).

### Loja (cliente, sessão em cookie HttpOnly)

| Método e rota | Corpo | Resposta |
|---|---|---|
| `POST /api/contas` | `{nome, email, senha}` (senha ≥ 8) | `{nome, email}` + cookie |
| `POST /api/login` | `{email, senha}` | `{nome, email}` + cookie |
| `POST /api/logout` | | `{ok}` |
| `GET /api/eu` | | `{nome, email}` ou 401 |
| `GET /api/produtos` | | `[{id, nome, preco}]` |
| `POST /api/pedidos` | `{produto_id}` | pedido + `codigo` (texto só se já reservou porta; senão `null`) |
| `GET /api/meus-pedidos` | | `[pedido]` |
| `GET /api/pedidos/{id}` | | pedido (só do próprio cliente) |
| `POST /api/pedidos/{id}/codigo` | | `{codigo}`: novo, o anterior para de valer |
| `GET /api/avisos` | | `[{quando, assunto, texto}]` |

Pedido do cliente: `id, produto, preco, status, porta_id, posicao_fila, local,
criado_em, expira_em, retirado_em, pode_gerar_codigo`.

### Painel (HTTP Basic: `PAINEL_USUARIO` / `PAINEL_SENHA`)

| Método e rota | O que faz |
|---|---|
| `GET /painel` | página (o navegador pede a senha aqui e reenvia nas chamadas) |
| `GET /api/painel` | `{portas, pedidos, eventos, arduino, teclado_bloqueado_por, portas_em_emergencia, demo}` |
| `POST /api/pedidos/{id}/depositar` | `RESERVADO` → `DEPOSITANDO` + `UNLOCK` |
| `POST /api/pedidos/{id}/recolher` | `EXPIRADO` → `RECOLHENDO` + `UNLOCK` |
| `POST /api/pedidos/{id}/cancelar` | `NA_FILA`/`RESERVADO` → `CANCELADO`, a fila anda |
| `POST /api/teclado/destravar` | zera o bloqueio do teclado |
| `POST /api/emergencia/abrir` | `{porta: n}` ou `{}` (todas): `UNLOCK` sem pedido → `{abertas: [..]}` |
| `POST /api/emergencia/trancar` | `{porta: n}` ou `{}` (todas): `LOCK`; desfaz operação em andamento → `{trancadas: [..]}` |
| `POST /api/arduino/comando` | `{comando}` do protocolo (teste) |

Porta no painel: `{id, estado: LIVRE|RESERVADA|OCUPADA, pedido_id,
operacao: null | {tipo: "DEPÓSITO"|"RETIRADA"|"RECOLHA", pedido_id, alerta}}`.
Com `operacao` a trava está destravada, esperando o clique de fechar.
Evento: `{quando, tipo, nivel: "info"|"alerta", detalhe, porta_id, pedido_id}`.

### Demo (só com `--fake`, também com a senha do painel)

| Rota | O que faz |
|---|---|
| `POST /api/demo/linha` | `{linha}` entra como se viesse do Arduino (`DOOR 1 CLOSED`, `CODE 123456`) |
| `POST /api/demo/portas/{n}/retirar` | finge que o cliente digitou o código certo da porta |
| `POST /api/demo/portas/{n}/expirar` | vence o prazo do pedido da porta agora |
| `POST /api/demo/reiniciar` | apaga pedidos, eventos e avisos (mantém as contas) |

## 5. Segurança

- Código: 6 dígitos com `secrets`, banco guarda só `HMAC(SECRET_KEY, código)`.
  Trocar a `SECRET_KEY` invalida os códigos ativos (o cliente gera outro).
- Teclado: 3 erros bloqueiam por 60 s, dobrando até 15 min. Os erros zeram
  depois de 15 min sem errar e os bloqueios depois de 30 min. Código vencido ou
  digitado de novo durante a retirada não conta como erro. O lojista pode
  destravar pelo painel. O LCD mostra os segundos do bloqueio passando.
- Código mestre (`CODIGO_MESTRE`, 6 dígitos, opcional): no teclado abre todas
  as portas, ou tranca todas se alguma estiver destravada, e libera o teclado.
  Só o HMAC fica em memória e nenhum código de cliente sai igual a ele. Com o
  teclado bloqueado só 3 códigos ainda são conferidos (e só o mestre vale);
  depois nem o mestre, então não dá para chutá-lo durante o bloqueio. Cada
  abertura vira `ALERTA_ABERTURA_EMERGENCIA` no painel.
- Senha do cliente: `hashlib.scrypt` (n=2¹⁴, r=8, p=1) com sal de 16 bytes.
  5 senhas erradas para o mesmo e-mail em 15 min bloqueiam o login desse e-mail.
- Sessão: token aleatório em cookie `HttpOnly` + `SameSite=Lax`
  (`Secure` com `COOKIE_SEGURO=1`); no banco só o sha256 do token.
- Os avisos ao cliente nunca levam o código.
