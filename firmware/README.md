# Firmware

Dois Arduino Uno. O **A** fica na frente do armário (teclado e LCD) e é o único
que fala com o PC. O **B** cuida das duas portas (servos e chaves fim de curso).

```
            USB, 115200                     I2C (A4, A5, GND)
  PC  <====================>  Arduino A  <====================>  Arduino B
backend    docs/contratos.md   teclado 4x3                       2 servos SG90
                               LCD 16x2                          2 chaves KW11-3Z-5
                               buzzer (opcional)
```

| Pasta | Vai no |
|---|---|
| `arduino_a_frente/` | Arduino A (ligado no PC do backend) |
| `arduino_b_travas/` | Arduino B |
| `simulacao/` | os dois sketches rodando no PC contra o backend, sem hardware |

O protocolo com o PC é o de `docs/contratos.md` (seção 3).

**A chave de cada porta só dá um clique quando a porta fecha.** O firmware não
vê a porta abrir: destravou e depois veio o clique = a porta abriu e fechou. O
A avisa o PC com `DOOR n CLOSED`; não existe `DOOR n OPEN`.

## Ligações

### Arduino A

| Pino | Liga em |
|---|---|
| D12, D11 | LCD RS, LCD E |
| D10, D2, A0, A1 | LCD D4, D5, D6, D7 |
| D9, D8, D7, D6 | teclado, linhas 1 a 4 |
| D5, D4, D3 | teclado, colunas 1 a 3 |
| A4 (SDA) | A4 do B |
| A5 (SCL) | A5 do B |
| GND | GND do B |
| A2 | buzzer + (opcional; o outro terminal no GND) |
| A3 | livre |

O resto do LCD (VSS, VDD, contraste, RW no GND, luz de fundo) fica como já
está montado. O LED da placa (D13) pisca junto com os sinais sonoros.

### Arduino B

| Pino | Liga em |
|---|---|
| D9 | servo da porta 1, fio laranja (sinal) |
| D10 | servo da porta 2, fio laranja (sinal) |
| D2 | chave da porta 1, terminal **NO** |
| D3 | chave da porta 2, terminal **NO** |
| A4 (SDA), A5 (SCL) | A4 e A5 do A |
| GND | GND do A, terminal **C** das duas chaves, fio marrom dos servos |
| 5V | fio vermelho dos servos (veja alimentação) |

O LED da placa (D13) fica aceso enquanto alguma trava está destravada.

### Chave fim de curso KW11-3Z-5

Ela tem três terminais marcados no corpo: **C** (comum), **NO** (normalmente
aberto) e **NC** (normalmente fechado). Ligue **C no GND** e **NO no pino**. O
NC fica sem ligar. Monte a chave de forma que a porta, ao fechar, aperte a
alavanca (o "clique"). O B conta cada aperto como um clique; tanto faz se a
chave fica apertada com a porta fechada ou só é tocada na passagem.

Se a marcação não estiver legível, use o multímetro em continuidade: com a
alavanca solta, C e NC conduzem; apertada, C e NO conduzem.

O pino usa o pull-up interno: chave apertada lê LOW. Fio solto ou chave
quebrada nunca dá clique: a operação não conclui, o B tranca em 30 s e o painel
mostra o alerta "confira se a porta ficou aberta".

### Alimentação dos servos

Cada SG90 puxa picos de algumas centenas de mA ao se mexer. Para testar com o B
na USB costuma dar certo, mas se o B reiniciar quando um servo mexe, a fonte
está fraca. Na montagem final, ligue os fios vermelhos numa fonte de 5 V (de
pelo menos 2 A) e o negativo dessa fonte no GND do B. O B continua na USB. Um
capacitor de 470 µF entre o 5 V e o GND dos servos ajuda.

Se o B reiniciar mesmo assim, o firmware se recupera sozinho: tranca tudo, e o
A avisa o backend (que desfaz a operação em andamento).

### Por que I2C e não SoftwareSerial

Os sketches de teste ligavam o A ao B por SoftwareSerial (A3 no D10). Funciona
num sentido só, mas agora o B também precisa contar ao A quando uma porta
fecha. A SoftwareSerial desliga as interrupções enquanto manda ou recebe
cada byte (cerca de 1 ms a 9600). Nesse tempo o A perde o que chega do PC a
115200, porque o hardware só guarda 2 bytes. No I2C quem cuida da comunicação
é o hardware, as duas direções funcionam e A4/A5 estavam livres nas duas
placas. Com fios curtos (até uns 30 cm) os pull-ups internos bastam; mais
longo que isso, coloque resistores de 4,7 kΩ de A4 e de A5 para o 5V.

## Gravar

1. Arduino IDE: em **Gerenciar bibliotecas**, instale **Keypad** (Mark Stanley,
   Alexander Brevig). Servo, LiquidCrystal e Wire já vêm com a IDE.
2. Abra `arduino_b_travas/arduino_b_travas.ino`, placa **Arduino Uno**, porta
   do B, **Carregar**.
3. Abra `arduino_a_frente/arduino_a_frente.ino`, porta do A, **Carregar**.
4. Feche o Serial Monitor do A (o backend precisa da porta) e suba o backend
   apontando para a porta do A:

   ```powershell
   $env:SERIAL_PORT = "COM5"     # PowerShell, a porta do A (cmd: set SERIAL_PORT=COM5; Linux: export SERIAL_PORT=/dev/ttyACM0)
   python -m backend.main
   ```

   No PowerShell, `set` não cria variável de ambiente: use `$env:`.

Se o B também estiver na USB do mesmo PC, ele aparece como outra porta: o
`SERIAL_PORT` é sempre a do A.

## Testar por partes

**B sozinho.** Serial Monitor a 9600. Aparece `B pronto` e o estado das
portas. Digite `U1` e Enter: o servo 1 destrava. Espere 1 s, abra e feche a
porta (ou aperte a chave): `fechou`, `trancada`. Sem clique, ele tranca sozinho
em 30 s (`nao fechou em 30 s`). `S` mostra o estado e `L` tranca tudo.

**A com o B, sem backend.** Serial Monitor a 115200, com final de linha
**Nova linha**. Ao abrir o monitor o A reinicia e manda `HELLO 2`. Teste:

| Digite | Resultado |
|---|---|
| `PING` | responde `PONG` (só se o B estiver respondendo) |
| `UNLOCK 1` | porta 1 destrava; abra e feche: aparece `DOOR 1 CLOSED` e ela tranca |
| `LOCK 1` / `LOCK` | tranca a porta 1 / todas na hora (emergência), sem `DOOR` |
| `LCD Oi\|Teste` | LCD mostra "Oi" e "Teste" |
| `BEEP ALARM` | buzzer e LED 13 por 6 s |
| 6 dígitos + `#` no teclado | aparece `CODE 123456` |

Depois do primeiro `PING`, se não vier outro em 6 s o A tranca tudo e mostra
"Sistema offline". É o comportamento certo (o backend manda a cada 2 s); para
testar à mão, mande `PING` de novo.

**Tudo junto.** Backend de verdade, roteiro do `backend/README.md`, só que
abrindo e fechando as portas de verdade em vez do **Fechar** da bancada do
painel.

## Como funciona

**B, as travas.** Cada porta tem três estados: trancada, destravada esperando
o clique de fechar, ou "fechou" (o clique chegou e ela tranca depois de
`TEMPO_CONFIRMA_FECHADA`, hoje zero). O B decide sozinho quando trancar, então
uma porta nunca fica destravada se o A, o fio ou o PC falharem:

- clique com a porta destravada: tranca na hora e liga o bit "fechou" que o A
  repassa como `DOOR n CLOSED`;
- destravou e não veio clique em **30 s**: tranca (contrato com o backend). O
  B não sabe se a porta abriu, então os 30 s são para abrir, mexer e fechar.
  Se a porta ainda estiver aberta, a trava fecha assim mesmo;
- clique no primeiro 1 s depois de destravar não conta: é o servo tremendo a
  porta, não ela fechando;
- clique com a porta trancada é esbarrão ou tremida: ignorado. Por isso não há
  alarme de violação (o sensor não vê a porta abrir).

**A, a frente.** Repassa o teclado para o PC (`CODE`), o clique de fechar
(`DOOR n CLOSED`) e os comandos do PC para o B. Regras de segurança:

- só responde `PONG` se o B estiver respondendo; sem o B, o painel mostra o
  armário fora do ar e recusa depósito em vez de destravar uma porta que não
  existe;
- sem `PING` por 6 s, manda o B trancar tudo e mostra "Sistema offline";
- depois de ficar sem PC ou sem B, ou se o B reiniciar, manda `HELLO 2` de
  novo. Para o backend isso significa "tranquei tudo": ele desfaz a operação em
  andamento (com alerta, porque a porta pode ter ficado aberta) e manda o LCD
  de repouso;
- nunca escreve na USB nada fora do protocolo.

**Teclado.** Dígitos montam o código (6), `*` apaga o último, `#` envia. O
código digitado só aparece como `*` no LCD e é apagado da memória depois de
enviado. Sem tecla por 20 s, o que foi digitado some.

**LCD.** Os textos vêm do backend (`backend/mensagens.py`). O A só escreve
sozinho o que o backend não tem como mandar:

| Quando | Linha 1 / linha 2 |
|---|---|
| ligou, PC ainda não respondeu | `Iniciando...` / `Aguardando PC` |
| digitando | `Codigo: ***___` / `*=apaga #=envia` |
| `#` com menos de 6 dígitos | `O codigo tem` / `6 digitos` |
| esperando o PC responder | `Verificando...` |
| PC não respondeu em 3 s | `Sem resposta` / `Tente de novo` |
| sem PING por 6 s | `Sistema offline` / `Aguarde...` |
| B não responde | `Erro nas travas` / `Chame a loja` |

### Protocolo I2C entre A e B

O B é o endereço 8. O A consulta o B a cada 50 ms.

| Direção | Bytes | Significado |
|---|---|---|
| A → B | `'U'`, n | destrava a porta n |
| A → B | `'L'`, 0 | tranca tudo que está destravado |
| A → B | `'L'`, n | tranca só a porta n (`LOCK n` do PC) |
| A → B | `'R'`, 0 | o A já viu que o B reiniciou |
| B → A | estado, estado invertido | bit 0 e 1: porta 1 e 2 fechou (clique) depois da última destrava; bit 2 e 3: trava 1 e 2 destravada; bit 7: o B reiniciou |

O bit "fechou" liga no clique e só desliga no próximo `'U'` daquela porta. O A
manda `DOOR n CLOSED` quando vê o bit ligar.

O segundo byte é o primeiro invertido, para o A descartar leitura com ruído. Dez
consultas seguidas sem resposta (0,5 s) contam como B fora do ar.

## Ajustes

| O quê | Onde |
|---|---|
| ângulo trancada/destravada de cada servo | `ANGULO_TRANCADA` e `ANGULO_DESTRAVADA` no B |
| pinos dos servos e chaves | `PINO_SERVO` e `PINO_CHAVE` no B |
| tempo para trancar depois do clique | `TEMPO_CONFIRMA_FECHADA` no B (0) |
| clique que conta / repique | `TEMPO_CONFIRMA_CLICK` (2 ms) e `INTERVALO_MIN_CLICK` (300 ms) no B |
| clique ignorado logo depois de destravar | `TEMPO_MIN_ABERTA` no B (1 s) |
| tons do buzzer | `SOM_OK`, `SOM_ERRO`, `SOM_ALARME` no A |

Os 30 s para trancar (`TEMPO_PARA_FECHAR` no B) e os 6 s sem PING fazem parte
do contrato com o backend: mudou aqui, mude `TRAVA_FIRMWARE` e
`TEMPO_PARA_FECHAR` em `backend/config.py` também.

## Problemas comuns

| Sintoma | Causa provável |
|---|---|
| LCD "Erro nas travas" | o A não acha o B: confira A4 com A4, A5 com A5, GND e se o B está ligado |
| painel diz que o Arduino está fora do ar | `SERIAL_PORT` errada, Serial Monitor do A aberto, ou o B fora do ar |
| abre e fecha a porta e o pedido não conclui (alerta "confira se a porta ficou aberta") | a chave não clica: confira a montagem da alavanca e o fio do NO; ou fechou no primeiro 1 s, ou depois dos 30 s |
| o B reinicia quando o servo mexe | fonte dos servos fraca (veja alimentação) |
| servo gira para o lado errado | troque os ângulos em `ANGULO_TRANCADA`/`ANGULO_DESTRAVADA` |
| erro ao compilar `setWireTimeout` | atualize "Arduino AVR Boards" no Gerenciador de placas (1.8.3 ou mais nova) |
