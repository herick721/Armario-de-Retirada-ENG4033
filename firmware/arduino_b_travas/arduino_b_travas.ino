/*
  ARDUINO B - Travas das portas (2 servos SG90 + 2 chaves fim de curso KW11-3Z-5)

  E o "escravo" I2C (endereco 8) do Arduino A. Quem fala com o PC e o A; o B so
  cuida das portas. Ele mesmo decide quando trancar, para uma porta nunca ficar
  destravada se o A, o cabo ou o PC falharem.

  Regras de cada porta:
    - o A manda destravar e a porta nao abre em 15 s -> tranca de novo;
    - a porta abriu e fechou -> tranca na hora do click de fechar;
    - a trava so fecha com a porta fechada (o servo nao empurra a lingueta
      contra o batente);
    - porta que abre sem ter sido destravada continua "trancada": o A avisa o
      PC, que dispara o alarme.

  Ligacoes (detalhes e desenho em firmware/README.md):
    Servo porta 1: sinal D9         Servo porta 2: sinal D10
    Chave porta 1: D2               Chave porta 2: D3
      (em cada chave: terminal C no GND, terminal NO no pino, NC sem ligar)
      A chave e de click: cada passagem da porta inverte aberta/fechada.
      Ligue o B sempre com as portas fechadas.
    I2C com o A: A4 com A4, A5 com A5, GND com GND

  Teste sem o A: Serial Monitor a 9600. Digite U1 ou U2 (destrava), L (tranca
  o que nao abriu) ou S (mostra o estado) e Enter.
*/

#include <Servo.h>
#include <Wire.h>

const byte NUM_PORTAS = 2;
const byte ENDERECO_I2C = 8;

const byte PINO_SERVO[NUM_PORTAS] = {9, 10};
const byte PINO_CHAVE[NUM_PORTAS] = {2, 3};

// Angulos do servo: ajuste na montagem (cada porta pode ter o seu).
const byte ANGULO_TRANCADA[NUM_PORTAS]   = {90, 90};
const byte ANGULO_DESTRAVADA[NUM_PORTAS] = {0, 0};

const unsigned long TEMPO_PARA_ABRIR       = 15000;  // contrato: tranca se nao abrir em 15 s
const unsigned long TEMPO_CONFIRMA_CLICK   = 2;      // chave apertada por 2 ms = um click
const unsigned long INTERVALO_MIN_CLICK    = 300;    // clicks mais proximos que isso sao repique
const unsigned long TEMPO_CONFIRMA_FECHADA = 0;      // tranca na hora do click de fechar

// ---------- protocolo I2C (igual no sketch do A) ----------
// O A manda 2 bytes: comando e argumento.
const byte CMD_DESTRAVAR = 'U';  // argumento: numero da porta (1 ou 2)
const byte CMD_TRANCAR   = 'L';  // tranca as portas destravadas que ainda nao abriram
const byte CMD_CIENTE    = 'R';  // o A ja viu que o B reiniciou
// O A pede 2 bytes: o estado e o estado invertido (para conferir).
//   bit 0 e 1: porta 1 e 2 aberta
//   bit 2 e 3: trava 1 e 2 destravada
//   bit 7: o B acabou de ligar (fica ligado ate o A mandar CMD_CIENTE)
const byte BIT_REINICIOU = 7;

// ---------- estado de cada porta ----------
enum Trava {
  TRANCADA,          // servo na posicao trancada
  ESPERANDO_ABRIR,   // destravada, esperando a porta abrir (no maximo 15 s)
  ABERTA_DESTRAVADA  // porta aberta com a trava recolhida: tranca quando fechar
};

struct Porta {
  Servo servo;
  Trava trava;
  bool aberta;               // estado confirmado da chave
  bool leituraAnterior;      // ultima leitura crua (para o debounce)
  unsigned long mudouEm;     // quando a leitura crua mudou
  unsigned long destravouEm;
  unsigned long fechouEm;    // quando o click de fechar chegou
  unsigned long ultimoClick;
  bool contou;               // este aperto ja virou click
};

Porta portas[NUM_PORTAS];
bool acabouDeLigar = true;

// Comandos que chegam pelo I2C. A interrupcao so guarda; o loop executa.
const byte TAM_FILA = 4;
volatile byte filaCmd[TAM_FILA];
volatile byte filaArg[TAM_FILA];
volatile byte filaInicio = 0;
volatile byte filaFim = 0;

// Resposta pronta para quando o A pedir (montada no loop).
volatile byte resposta[2] = {0, 0xFF};

// ================= portas =================

bool chaveSolta(byte i) {
  // INPUT_PULLUP: chave apertada (porta fechada) liga o pino ao GND = LOW.
  // Fio solto ou chave quebrada tambem le HIGH = "aberta", o que gera alerta.
  return digitalRead(PINO_CHAVE[i]) == HIGH;
}

void trancar(byte i) {
  portas[i].trava = TRANCADA;
  portas[i].servo.write(ANGULO_TRANCADA[i]);
  Serial.print("Porta ");
  Serial.print(i + 1);
  Serial.println(": trancada");
}

void destravar(byte i) {
  Porta &p = portas[i];
  p.trava = p.aberta ? ABERTA_DESTRAVADA : ESPERANDO_ABRIR;
  p.destravouEm = millis();
  p.servo.write(ANGULO_DESTRAVADA[i]);
  Serial.print("Porta ");
  Serial.print(i + 1);
  Serial.println(": destravada");
}

// Tranca o que esta esperando abrir. Porta aberta tranca sozinha quando fechar.
void trancarTudo() {
  for (byte i = 0; i < NUM_PORTAS; i++) {
    if (portas[i].trava == ESPERANDO_ABRIR) trancar(i);
  }
}

// Chave de click: so da click quando a porta fecha. Com a porta destravada,
// um click = porta fechou = tranca. Trancada, o click e ignorado.
void atualizarPorta(byte i) {
  Porta &p = portas[i];
  unsigned long agora = millis();

  bool apertada = !chaveSolta(i);
  if (apertada != p.leituraAnterior) {
    p.leituraAnterior = apertada;
    p.mudouEm = agora;
    if (apertada) p.contou = false;
  }

  // click valido: apertada por 2 ms e 300 ms depois do ultimo (filtra repique)
  if (apertada && !p.contou && agora - p.mudouEm >= TEMPO_CONFIRMA_CLICK &&
      agora - p.ultimoClick >= INTERVALO_MIN_CLICK) {
    p.contou = true;
    p.ultimoClick = agora;
    // Trancada a porta nao abre: click aqui e esbarrao ou tremida, ignora.
    if (p.trava == TRANCADA) {
      p.aberta = false;
      return;
    }
    // Destravada: o click e a porta fechando. Tranca (logo abaixo).
    Serial.print("Porta ");
    Serial.print(i + 1);
    Serial.println(": fechou");
    p.aberta = false;
    p.trava = ABERTA_DESTRAVADA;
    p.fechouEm = agora;
  }

  // fechou: tranca (espera TEMPO_CONFIRMA_FECHADA, hoje zero)
  if (!p.aberta && p.trava == ABERTA_DESTRAVADA && agora - p.fechouEm >= TEMPO_CONFIRMA_FECHADA) {
    trancar(i);
  }

  if (p.trava == ESPERANDO_ABRIR && agora - p.destravouEm >= TEMPO_PARA_ABRIR) {
    Serial.print("Porta ");
    Serial.print(i + 1);
    Serial.println(": nao abriu em 15 s");
    trancar(i);
  }
}

// ================= I2C =================

void aoReceber(int) {  // o parametro (quantos bytes) nao e usado: le o que tiver
  while (Wire.available() >= 2) {
    byte cmd = Wire.read();
    byte arg = Wire.read();
    byte proximo = (filaFim + 1) % TAM_FILA;
    if (proximo != filaInicio) {  // fila cheia: descarta (o A repete se precisar)
      filaCmd[filaFim] = cmd;
      filaArg[filaFim] = arg;
      filaFim = proximo;
    }
  }
  while (Wire.available()) Wire.read();  // sobra de mensagem quebrada
}

void aoPedir() {
  byte copia[2] = {resposta[0], resposta[1]};
  Wire.write(copia, 2);
}

void executar(byte cmd, byte arg) {
  if (cmd == CMD_DESTRAVAR && arg >= 1 && arg <= NUM_PORTAS) {
    destravar(arg - 1);
  } else if (cmd == CMD_TRANCAR) {
    trancarTudo();
  } else if (cmd == CMD_CIENTE) {
    acabouDeLigar = false;
  }
}

void executarFila() {
  while (filaInicio != filaFim) {
    noInterrupts();
    byte cmd = filaCmd[filaInicio];
    byte arg = filaArg[filaInicio];
    filaInicio = (filaInicio + 1) % TAM_FILA;
    interrupts();
    executar(cmd, arg);
  }
}

void montarResposta() {
  byte estado = 0;
  for (byte i = 0; i < NUM_PORTAS; i++) {
    if (portas[i].aberta) estado |= 1 << i;
    if (portas[i].trava != TRANCADA) estado |= 1 << (i + 2);
  }
  if (acabouDeLigar) estado |= 1 << BIT_REINICIOU;
  noInterrupts();  // o A nao pode ler metade nova e metade velha
  resposta[0] = estado;
  resposta[1] = estado ^ 0xFF;
  interrupts();
}

// ================= teste pelo Serial Monitor =================

void mostrarEstado() {
  const char *nomes[] = {"trancada", "destravada (esperando abrir)", "aberta e destravada"};
  for (byte i = 0; i < NUM_PORTAS; i++) {
    Serial.print("Porta ");
    Serial.print(i + 1);
    Serial.print(portas[i].aberta ? ": aberta, " : ": fechada, ");
    Serial.println(nomes[portas[i].trava]);
  }
}

void lerSerialMonitor() {
  static char anterior = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c >= 'a' && c <= 'z') c -= 'a' - 'A';
    if (anterior == 'U' && c >= '1' && c < '1' + NUM_PORTAS) destravar(c - '1');
    else if (c == 'L') trancarTudo();
    else if (c == 'S') mostrarEstado();
    anterior = c;
  }
}

// ================= setup e loop =================

void setup() {
  Serial.begin(9600);
  pinMode(LED_BUILTIN, OUTPUT);

  for (byte i = 0; i < NUM_PORTAS; i++) {
    pinMode(PINO_CHAVE[i], INPUT_PULLUP);
  }
  delay(20);  // pull-up estabilizar

  for (byte i = 0; i < NUM_PORTAS; i++) {
    Porta &p = portas[i];
    p.aberta = false;                    // liga achando que a porta esta fechada
    p.leituraAnterior = !chaveSolta(i);  // guarda se a chave esta apertada
    p.contou = true;                     // chave ja apertada ao ligar nao conta como click
    p.mudouEm = millis();
    p.ultimoClick = 0;
    p.fechouEm = 0;
    p.destravouEm = 0;
    p.trava = TRANCADA;
  }

  // I2C antes dos servos: o A ja enxerga o B enquanto os servos se posicionam.
  montarResposta();
  Wire.begin(ENDERECO_I2C);
  Wire.onReceive(aoReceber);
  Wire.onRequest(aoPedir);

  for (byte i = 0; i < NUM_PORTAS; i++) {
    // write antes do attach: o servo ja comeca na posicao certa, sem passar
    // pelos 90 graus padrao (que destravariam a porta por um instante)
    bool recolhida = portas[i].trava != TRANCADA;
    portas[i].servo.write(recolhida ? ANGULO_DESTRAVADA[i] : ANGULO_TRANCADA[i]);
    portas[i].servo.attach(PINO_SERVO[i]);
    delay(300);  // um servo de cada vez: dois arrancando juntos podem derrubar a fonte
  }

  Serial.println("B pronto");
  mostrarEstado();
}

void loop() {
  executarFila();
  lerSerialMonitor();

  bool algumaDestravada = false;
  for (byte i = 0; i < NUM_PORTAS; i++) {
    atualizarPorta(i);
    if (portas[i].trava != TRANCADA) algumaDestravada = true;
  }
  digitalWrite(LED_BUILTIN, algumaDestravada ? HIGH : LOW);

  montarResposta();
}