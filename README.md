# Armário de Retirada — ENG4033

Projeto Integrado de Microcontroladores 2026.2, Tema D, em parceria com a Stone.

Um armário com portas trancadas onde o cliente retira sozinho um pedido que
comprou pela internet. Não precisa de atendente: o cliente digita um código
de 6 dígitos no teclado do armário e só a porta do pedido dele abre.

## Sumário

- [A ideia em uma frase por parte](#a-ideia-em-uma-frase-por-parte)
- [Como funciona, do começo ao fim](#como-funciona-do-começo-ao-fim)
- [Quando algo dá errado](#quando-algo-dá-errado)
- [Segurança](#segurança)
- [Hardware e ligações](#hardware-e-ligações)
- [Como rodar (Windows / PowerShell)](#como-rodar-windows--powershell)
- [Estrutura de pastas](#estrutura-de-pastas)
- [Onde ler mais](#onde-ler-mais)
- [Equipe](#equipe)

## A ideia em uma frase por parte

O projeto tem três peças que conversam entre si:

```
   navegador                    PC                       Arduino A                 Arduino B
 (loja e painel)  <--HTTP-->  backend  <--USB serial-->  teclado + LCD  <--I2C-->  2 travas (servo)
                              Python                     (a "frente")              2 chaves de porta
                              MongoDB
```

- **Backend (PC):** é o cérebro. Guarda contas e pedidos no MongoDB, decide
  qual porta cada pedido usa, confere os códigos e manda o Arduino abrir.
- **Arduino A (frente do armário):** lê o teclado, mostra mensagens no LCD e
  é o único que fala com o PC. Ele não decide nada: repassa o código digitado
  e obedece aos comandos.
- **Arduino B (travas):** move os servos que trancam as portas e lê as chaves
  fim de curso que avisam quando uma porta fecha. Ele tranca sozinho se algo
  falhar, para nenhuma porta ficar aberta à toa.
- **Interface (navegador):** a **loja**, onde o cliente cria conta, compra e
  vê o código, e o **painel do lojista**, onde ele deposita, recolhe e
  acompanha tudo o que acontece no armário.

## Como funciona, do começo ao fim

Um exemplo com a Ana, que comprou uma caneca.

1. **Compra.** A Ana cria uma conta na loja e compra a caneca. Se há uma porta
   livre, o sistema já **reserva** essa porta para o pedido dela. Se todas
   estão ocupadas, ela entra numa **fila** e vê a posição. Quando uma porta
   libera, a fila anda sozinha (quem comprou antes vem primeiro) e ela recebe
   um aviso.
2. **Código.** Logo depois da compra, em **Meus pedidos**, a Ana vê a porta
   e o código de retirada (6 dígitos sorteados ao acaso). O banco não guarda
   o código em si, só uma "impressão digital" dele (HMAC), então não tem como
   mostrar o mesmo código de novo depois. Se ela recarregar a página ou
   esquecer, clica em **Ver código de retirada** (ou **Gerar outro código**):
   sai um código novo e o anterior para de valer na hora.
3. **Depósito.** O lojista leva a caneca até o armário e clica em
   **Depositar** no painel. A porta reservada destrava, ele coloca a caneca e
   fecha a porta. O clique da chave ao fechar confirma o depósito: o pedido
   fica **pronto**, começa o prazo de retirada (48 h) e a Ana recebe o aviso
   "pronto para retirada" na loja (e por e-mail, se estiver ligado).
4. **Retirada.** A Ana vai ao armário, digita o código no teclado e aperta
   `#`. O backend confere: código certo, a porta dela destrava e o LCD mostra
   "Porta 1 aberta / Retire e feche". Ela pega a caneca e fecha a porta. Só
   nesse clique de fechar o pedido vira **retirado**, e a porta fica livre
   para o próximo da fila.
5. **Prazo vencido.** Se a Ana não aparece em 48 h, o pedido vence, ela é
   avisada e o painel mostra um alerta. O lojista clica em **Recolher**, a
   porta destrava, ele tira a caneca, fecha, e a porta volta para a fila.

A situação de cada pedido segue sempre o mesmo caminho:

```
compra --> NA_FILA --> RESERVADO --> DEPOSITANDO --> PRONTO --> RETIRANDO --> RETIRADO
                           |                            |
                           |                            +--> EXPIRADO --> RECOLHENDO --> DEVOLVIDO
                           +--> CANCELADO (o lojista pode cancelar antes de depositar)
```

As situações terminadas em **-ANDO** querem dizer "porta destravada,
esperando o clique de fechar".

**Um detalhe importante sobre o sensor:** a chave de cada porta só dá um
clique quando a porta **fecha**. Ninguém vê a porta abrir. Então a regra é:
destravou e depois veio o clique = a porta abriu e fechou = a operação
aconteceu. Por isso o depósito e a retirada só contam quando a porta fecha.

## Quando algo dá errado

| O que acontece | O que o sistema faz |
|---|---|
| A porta destravou e ninguém fechou em 30 s | O Arduino B tranca sozinho. O pedido volta para a situação anterior (por exemplo, `PRONTO`), **o mesmo código continua valendo** e o painel mostra um alerta para o lojista conferir a porta. |
| O PC parou de responder | Sem `PING` por 6 s, o Arduino tranca tudo e o LCD mostra "Sistema offline". Quando o PC volta, ele avisa (`HELLO 2`) e o backend desfaz o que estava pela metade. |
| O Arduino B desligou ou reiniciou | O A percebe, o LCD mostra "Erro nas travas" e o backend para de aceitar depósito em vez de mandar abrir uma porta que não responde. |
| O servidor reiniciou no meio de uma operação | Nada importante fica só na memória: a situação do pedido está no banco, e a tarefa de prazos desfaz sozinha a operação que ficou pela metade. |
| Alguém errou o código 3 vezes | O teclado bloqueia por 60 s (dobra a cada novo bloqueio, até 15 min) e o LCD conta os segundos. O lojista pode liberar pelo painel. |
| O lojista não depositou a tempo | Depois de 4 h com a porta reservada, o painel mostra um alerta. Ele pode depositar ou cancelar o pedido. |

## Segurança

Em linguagem simples, o que protege o armário:

- **Código imprevisível:** 6 dígitos sorteados com o módulo `secrets` do
  Python, não dá para adivinhar a partir de outro código.
- **O banco não guarda o código:** guarda só o HMAC dele, feito com a
  `SECRET_KEY`. Quem copiar o banco não consegue abrir nenhuma porta.
- **O aviso nunca leva o código:** o e-mail só diz "seu pedido está pronto,
  entre na loja". Um e-mail vazado não abre porta.
- **Teclado com bloqueio:** errar 3 vezes bloqueia, e o tempo vai dobrando.
  Chutar 6 dígitos fica inviável.
- **Senha do cliente com scrypt:** a senha é guardada só como hash lento
  (`hashlib.scrypt`). 5 senhas erradas para o mesmo e-mail em 15 min
  bloqueiam o login dele.
- **Painel com senha:** só o lojista entra (usuário e senha definidos no
  ambiente, nunca escritos no código).
- **Código mestre (opcional):** 6 dígitos do lojista, definidos em
  `CODIGO_MESTRE`. No teclado, ele abre todas as portas, ou tranca todas se
  alguma estiver aberta, e libera o teclado bloqueado. Com o teclado
  bloqueado, só os 3 próximos códigos ainda são conferidos, então não dá para
  chutar o código mestre durante o bloqueio.
- **Emergência pelo painel:** a área **Usar em emergência** abre ou tranca
  uma porta (ou todas) pelo site. Toda abertura de emergência fica registrada
  como alerta nos eventos.
- **Porta nunca fica destravada à toa:** o Arduino B tranca sozinho em 30 s
  sem clique de fechar, e o A manda trancar tudo se perder o contato com o PC.

Os detalhes (tempos, números, rotas) estão em
[`docs/contratos.md`](docs/contratos.md), seção 5.

## Hardware e ligações

**Peças:** 2 Arduino Uno, 2 servos SG90 (um por porta, fazem a trava),
2 chaves fim de curso KW11-3Z-5 (uma por porta), teclado matricial 4x3,
LCD 16x2 e, opcional, um buzzer. Um PC com o backend fica ligado no
Arduino A pela USB.

Resumo das ligações:

- **Arduino A:** LCD e teclado (pinos D2 a D12, A0 e A1), buzzer opcional no
  A2, USB no PC.
- **Arduino B:** servos nos pinos D9 (porta 1) e D10 (porta 2); chaves nos
  pinos D2 (porta 1) e D3 (porta 2), com o terminal **C** da chave no GND e o
  **NO** no pino.
- **Entre os dois:** A4 com A4, A5 com A5 e GND com GND (é o I2C, o B é o
  endereço 8).
- **Servos:** na montagem final, alimentados por uma fonte de 5 V separada
  (com o negativo no GND do B), porque podem fazer o Arduino reiniciar.

A tabela pino a pino, como montar a chave, como gravar os dois Arduinos,
como testar cada placa sozinha e os problemas comuns estão em
[`firmware/README.md`](firmware/README.md).

## Como rodar (Windows / PowerShell)

### 1. O que precisa ter instalado

- **Python 3.10 ou mais novo** ([python.org](https://www.python.org/downloads/)).
- **MongoDB Community Server** rodando no PC (o instalador já deixa ele
  rodando como serviço, no endereço padrão `mongodb://localhost:27017`).
  Também serve um banco gratuito no MongoDB Atlas, veja
  [`docs/deploy.md`](docs/deploy.md).
- **Arduino IDE**, só se for gravar os Arduinos.

### 2. Instalar as dependências (uma vez só)

Abra o PowerShell na pasta do repositório:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
```

Se o PowerShell recusar o `Activate.ps1` por causa de "execução de scripts",
rode uma vez `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` e tente de
novo. Nas próximas vezes, basta o `.venv\Scripts\Activate.ps1`.

### 3. Definir as senhas

No PowerShell, variável de ambiente se cria com `$env:` (o `set` do cmd não
funciona aqui). Elas valem só para aquela janela do PowerShell: abriu outra,
defina de novo.

```powershell
$env:SECRET_KEY    = "uma-frase-longa-e-aleatoria"   # chave do HMAC dos códigos
$env:PAINEL_SENHA  = "outra-senha"                   # senha do painel (usuário: lojista)
$env:CODIGO_MESTRE = "246810"                        # opcional: código mestre de 6 dígitos
```

Sem essas variáveis o servidor também sobe, com valores de teste, e avisa no
terminal. Para a apresentação, dá para encurtar os prazos e ver a expiração
acontecer sem esperar 48 h:

```powershell
$env:PRAZO_RETIRADA_MIN = "2"    # retirada vence em 2 min (padrão 48 h)
$env:PRAZO_DEPOSITO_MIN = "2"    # alerta de depósito atrasado em 2 min (padrão 4 h)
```

A lista completa de variáveis está em [`backend/README.md`](backend/README.md).

### 4a. Sem o armário: modo `--fake`

```powershell
python -m backend.main --fake
```

Não precisa de Arduino. O painel ganha uma **Bancada de simulação** que faz o
papel do hardware (botões como **Fechar 1**, que é o clique da porta 1
fechando, e **Código válido 1**). Dá também para digitar no terminal do
servidor as mensagens que o Arduino mandaria, como `CODE 123456` ou
`DOOR 1 CLOSED`.

### 4b. Com o armário de verdade

Grave os dois Arduinos (passo a passo em
[`firmware/README.md`](firmware/README.md#gravar)), ligue o **Arduino A** na
USB, **feche o Serial Monitor** da IDE (ele prende a porta) e veja em qual
porta COM o A está (aparece na Arduino IDE em **Ferramentas > Porta**):

```powershell
$env:SERIAL_PORT = "COM5"        # a porta do Arduino A
python -m backend.main
```

O LCD sai de "Aguardando PC" para "Digite o codigo / e aperte #" quando o
backend conecta.

### 5. Abrir no navegador

| Endereço | O quê |
|---|---|
| http://localhost:8000/loja | loja do cliente: criar conta, comprar, **Meus pedidos**, **Avisos** |
| http://localhost:8000/painel | painel do lojista (usuário `lojista`, senha `PAINEL_SENHA`) |
| http://localhost:8000/docs | documentação automática da API |

Para abrir a loja no celular, na mesma Wi-Fi, suba com
`python -m backend.main --fake --host 0.0.0.0` (ou sem o `--fake`, com o
armário) e acesse `http://<IP do PC>:8000/loja`. O IP aparece no comando
`ipconfig` ("Endereço IPv4"). Se o Windows perguntar sobre o firewall,
permita o acesso em rede privada. Para abrir pela internet (túnel HTTPS ou
site de teste na nuvem), veja [`docs/deploy.md`](docs/deploy.md).

### Teste rápido no modo `--fake`

1. Na loja, crie uma conta e compre um produto. Em **Meus pedidos** aparecem
   a porta reservada e o código. Anote o código.
2. No painel, clique em **Depositar** no pedido e, na bancada, em
   **Fechar 1**. Na loja, o pedido vira "pronto" e chega um aviso.
3. Digite no terminal do servidor `CODE <código>`
   (ou use **Código válido 1** na bancada). Depois, **Fechar 1**: o pedido
   vira "retirado".

Um roteiro mais completo, com a fila, está em
[`backend/README.md`](backend/README.md#testar-o-fluxo-inteiro-no-modo---fake).

### Testes automáticos

```powershell
python -m pytest backend -v
```

Rodam sem MongoDB e sem Arduino (usam um banco falso, o mongomock) e cobrem o
fluxo inteiro: contas, fila, depósito, retirada, porta que não fecha,
bloqueio do teclado, código mestre, expiração e reinício no meio de uma
operação.

Existe também uma simulação que roda os **dois sketches de verdade** no PC,
conversando com o backend de verdade, para testar o firmware sem placa.
Ela precisa de Linux ou WSL: veja
[`firmware/simulacao/README.md`](firmware/simulacao/README.md).

## Estrutura de pastas

```
Armario-de-Retirada-ENG4033/
├── README.md               <- este arquivo
├── docs/
│   ├── contratos.md        <- fluxo, situações do pedido, protocolo serial, rotas da API e segurança
│   └── deploy.md           <- abrir pela internet (túnel ou nuvem) e avisos por e-mail
├── backend/                <- servidor em Python (FastAPI + MongoDB + pyserial)
│   ├── README.md           <- variáveis de ambiente, eventos e o que faz cada arquivo
│   ├── main.py             <- ponto de entrada (python -m backend.main)
│   ├── api.py              <- rotas da API e páginas da interface
│   ├── armario.py          <- regras: compra, fila, depósito, retirada, recolha, prazos
│   ├── estados.py          <- máquina de estados do pedido
│   ├── codigos.py          <- geração e conferência dos códigos, bloqueio do teclado
│   ├── serial_bridge.py    <- conversa com o Arduino A (e o modo --fake)
│   ├── ...                 <- contas, avisos, catálogo, textos do LCD, banco, configurações
│   └── tests/              <- testes automáticos (pytest)
├── firmware/
│   ├── README.md           <- ligações, gravação, testes por placa e problemas comuns
│   ├── arduino_a_frente/   <- sketch do Arduino A (teclado, LCD, USB com o PC)
│   ├── arduino_b_travas/   <- sketch do Arduino B (servos e chaves das portas)
│   └── simulacao/          <- os dois sketches rodando no PC, sem hardware
├── interface/
│   ├── loja.html, loja.js  <- loja do cliente
│   ├── painel.*            <- painel do lojista
│   ├── painel-emergencia.js <- área "Usar em emergência" do painel
│   └── imagens/            <- fotos dos produtos
└── montagem/               <- arquivos da montagem física do armário
```

## Onde ler mais

Este README dá a visão geral. Os detalhes de cada parte ficam num lugar só,
para não ficarem desatualizados em dois:

| Quero saber... | Leia |
|---|---|
| as regras exatas do fluxo, o protocolo serial e as rotas da API | [`docs/contratos.md`](docs/contratos.md) |
| todas as variáveis, os eventos do painel e o que faz cada arquivo do backend | [`backend/README.md`](backend/README.md) |
| a fiação pino a pino, como gravar e como testar os Arduinos | [`firmware/README.md`](firmware/README.md) |
| como simular o firmware sem placa | [`firmware/simulacao/README.md`](firmware/simulacao/README.md) |
| como abrir pela internet e mandar avisos por e-mail | [`docs/deploy.md`](docs/deploy.md) |

## Equipe

| Parte | Responsável |
|---|---|
| Firmware e montagem | Samuel Tourinho |
| Backend e segurança | Herick Pinheiro |
| Interface | Helena Gerk |
