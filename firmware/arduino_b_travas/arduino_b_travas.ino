/*
  ARDUINO B - Travas das portas (2 servos SG90 + 2 chaves fim de curso KW11-3Z-5)

  E o "escravo" I2C (endereco 8) do Arduino A. Quem fala com o PC e o A; o B so
  cuida das portas. Ele mesmo decide quando trancar, para uma porta nunca ficar
  destravada se o A, o cabo ou o PC falharem.

  A chave e de click: ela so da um click quando a porta fecha. O B nao ve a
  porta abrir; destravou e depois clicou = a porta abriu e fechou.

  Regras de cada porta:
    - o A manda destravar e a porta nao fecha (click) em 30 s -> tranca de novo
      (sem saber se a porta abriu: os 30 s sao para abrir, mexer e fechar);
    - click com a porta destravada -> tranca na hora e avisa o A ("fechou");
    - click no primeiro 1 s depois de destravar e o servo tremendo a porta,
      nao ela fechando: ignora;
    - click com a porta trancada e esbarrao ou tremida: ignora.

  Ligacoes (detalhes e desenho em firmware/README.md):
    Servo porta 1: sinal D9         Servo porta 2: sinal D10
    Chave porta 1: D2               Chave porta 2: D3
      (em cada chave: terminal C no GND, terminal NO no pino, NC sem ligar)
    I2C com o A: A4 com A4, A5 com A5, GND com GND
    Ligue o B com as portas fechadas: ele sempre liga trancado.

  Teste sem o A: Serial Monitor a 9600. Digite U1 ou U2 (destrava), L (tranca
  tudo) ou S (mostra o estado) e Enter.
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

const unsigned long TEMPO_PARA_FECHAR      = 30000;  // contrato: tranca se nao fechar em 30 s
const unsigned long TEMPO_MIN_ABERTA       = 1000;   // click antes disso e o servo tremendo a porta
const unsigned long TEMPO_CONFIRMA_CLICK   = 2;      // chave apertada por 2 ms = um click
const unsigned long INTERVALO_MIN_CLICK    = 300;    // clicks mais proximos que isso sao repique
const unsigned long TEMPO_CONFIRMA_FECHADA = 0;      // tranca na hora do click de fechar

// ---------- protocolo I2C (igual no sketch do A) ----------
// O A manda 2 bytes: comando e argumento.
const byte CMD_DESTRAVAR = 'U';  // argumento: numero da porta (1 ou 2)
const byte CMD_TRANCAR   = 'L';  // argumento: numero da porta, ou 0 para trancar tudo
const byte CMD_CIENTE    = 'R';  // o A ja viu que o B reiniciou
// O A pede 2 bytes: o estado e o estado invertido (para conferir).
//   bit 0 e 1: porta 1 e 2 fechou (click) depois da ultima destrava
//   bit 2 e 3: trava 1 e 2 destravada
//   bit 7: o B acabou de ligar (fica ligado ate o A mandar CMD_CIENTE)
const byte BIT_REINICIOU = 7;

// ---------- estado de cada porta ----------
enum Trava {
  TRANCADA,          // servo na posicao trancada
  ESPERANDO_FECHAR,  // destravada, esperando o click de fechar (no maximo 30 s)
  FECHOU             // o click chegou: tranca depois de TEMPO_CONFIRMA_FECHADA
};

struct Porta {
  Servo servo;
  Trava trava;
  bool fechou;               // clicou depois da ultima destrava (o A le e avisa o PC)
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

bool chaveApertada(byte i) {
  // INPUT_PULLUP: chave apertada liga o pino ao GND = LOW.
  return digitalRead(PINO_CHAVE[i]) == LOW;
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
  p.trava = ESPERANDO_FECHAR;
  p.fechou = false;
  p.destravouEm = millis();
  p.servo.write(ANGULO_DESTRAVADA[i]);
  Serial.print("Porta ");
  Serial.print(i + 1);
  Serial.println(": destravada");
}

void trancarTudo() {
  for (byte i = 0; i < NUM_PORTAS; i++) {
    if (portas[i].trava != TRANCADA) trancar(i);
  }
}

void atualizarPorta(byte i) {
  Porta &p = portas[i];
  unsigned long agora = millis();

  bool apertada = chaveApertada(i);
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
    // So conta destravada e depois do primeiro 1 s (antes e o servo tremendo a porta).
    if (p.trava == ESPERANDO_FECHAR && agora - p.destravouEm >= TEMPO_MIN_ABERTA) {
      Serial.print("Porta ");
      Serial.print(i + 1);
      Serial.println(": fechou");
      p.fechou = true;
      p.trava = FECHOU;
      p.fechouEm = agora;
    }
  }

  if (p.trava == FECHOU && agora - p.fechouEm >= TEMPO_CONFIRMA_FECHADA) {
    trancar(i);
  }

  if (p.trava == ESPERANDO_FECHAR && agora - p.destravouEm >= TEMPO_PARA_FECHAR) {
    Serial.print("Porta ");
    Serial.print(i + 1);
    Serial.println(": nao fechou em 30 s");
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
  } else if (cmd == CMD_TRANCAR && arg >= 1 && arg <= NUM_PORTAS) {
    if (portas[arg - 1].trava != TRANCADA) trancar(arg - 1);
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
    if (portas[i].fechou) estado |= 1 << i;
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
  const char *nomes[] = {"trancada", "destravada (esperando fechar)", "fechou (trancando)"};
  for (byte i = 0; i < NUM_PORTAS; i++) {
    Serial.print("Porta ");
    Serial.print(i + 1);
    Serial.print(": ");
    Serial.print(nomes[portas[i].trava]);
    Serial.println(chaveApertada(i) ? ", chave apertada" : ", chave solta");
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
    p.fechou = false;
    p.leituraAnterior = chaveApertada(i);
    p.contou = true;                     // chave ja apertada ao ligar nao conta como click
    p.mudouEm = millis();
    p.ultimoClick = 0;
    p.fechouEm = 0;
    p.destravouEm = 0;
    p.trava = TRANCADA;                  // liga sempre trancado
  }

  // I2C antes dos servos: o A ja enxerga o B enquanto os servos se posicionam.
  montarResposta();
  Wire.begin(ENDERECO_I2C);
  Wire.onReceive(aoReceber);
  Wire.onRequest(aoPedir);

  for (byte i = 0; i < NUM_PORTAS; i++) {
    // write antes do attach: o servo ja comeca na posicao certa, sem passar
    // pelos 90 graus padrao
    portas[i].servo.write(ANGULO_TRANCADA[i]);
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
