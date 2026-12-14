/*
  ARDUINO A - Frente do armario (teclado 4x3 + LCD 16x2) e ponte com o PC

  Fala com o backend pela USB e com o Arduino B (travas e sensores) por I2C.
  O PC decide tudo (codigo certo, qual porta abre, o texto do LCD); o A so
  repassa. Protocolo com o PC em docs/contratos.md:

    A -> PC: HELLO 2 | CODE 482913 | DOOR 1 CLOSED | PONG
    PC -> A: UNLOCK 1 | LOCK [1] | LCD linha1|linha2 | BEEP OK/ERR/ALARM | PING

  A chave de cada porta so da um click quando a porta fecha. O B conta o click
  so com a porta destravada; o A repassa como DOOR n CLOSED ("destravou, abriu
  e fechou"). Ninguem ve a porta abrir, entao nao existe DOOR n OPEN.

  Regras deste lado:
    - So responde PONG se o B estiver respondendo: sem o B nao ha portas, e o
      painel mostra o armario fora do ar.
    - Sem PING por 6 s: manda o B trancar tudo e mostra "Sistema offline".
      Quando o PING volta, manda HELLO de novo para o backend desfazer o que
      estava em andamento.
    - Se o B reiniciar ou sumir e voltar, tambem manda HELLO (o B trancou tudo).
    - O A nunca escreve nada na USB fora do protocolo (o backend trataria
      como mensagem invalida).

  Teclado: digitos montam o codigo (6), * apaga o ultimo, # envia.

  Ligacoes (detalhes em firmware/README.md):
    LCD: RS 12, E 11, D4 10, D5 2, D6 A0, D7 A1
    Teclado: linhas 9 8 7 6, colunas 5 4 3
    I2C com o B: A4 com A4, A5 com A5, GND com GND
    Buzzer (opcional): A2
*/

#include <LiquidCrystal.h>
#include <Keypad.h>
#include <Wire.h>

const byte NUM_PORTAS = 2;
const byte PINO_BUZZER = A2;  // opcional: sem buzzer, o BEEP so pisca o LED 13

// ---------- tempos ----------
const unsigned long SEM_PING_MAX         = 6000;   // contrato: sem PING por 6 s tranca tudo
const unsigned long INTERVALO_CONSULTA_B = 50;
const byte FALHAS_PARA_B_FORA            = 10;     // 10 consultas seguidas sem resposta = 0,5 s
const unsigned long TEMPO_DIGITANDO      = 20000;  // sem tecla por 20 s apaga o que foi digitado
const unsigned long TEMPO_RESPOSTA       = 3000;   // espera o PC responder um CODE

// ---------- protocolo I2C (igual no sketch do B) ----------
const byte ENDERECO_B    = 8;
const byte CMD_DESTRAVAR = 'U';  // + numero da porta
const byte CMD_TRANCAR   = 'L';  // + numero da porta, ou 0 para trancar tudo
const byte CMD_CIENTE    = 'R';  // vi que o B reiniciou
const byte BIT_REINICIOU = 7;    // no estado: bit 0..1 porta fechou depois de destravar, bit 7 B reiniciou

// ---------- LCD e teclado ----------
LiquidCrystal lcd(12, 11, 10, 2, A0, A1);

char teclas[4][3] = {
  {'1', '2', '3'},
  {'4', '5', '6'},
  {'7', '8', '9'},
  {'*', '0', '#'}
};
byte pinosLinhas[4]  = {9, 8, 7, 6};
byte pinosColunas[3] = {5, 4, 3};
Keypad teclado = Keypad(makeKeymap(teclas), pinosLinhas, pinosColunas, 4, 3);

// ---------- estado ----------
enum EstadoB { B_DESCONHECIDO, B_OK, B_FORA };
EstadoB estadoB = B_DESCONHECIDO;
byte falhasB = 0;
bool fechou[NUM_PORTAS];         // ultimo bit "fechou" lido do B (DOOR CLOSED sai quando ele liga)
bool precisaSincronizar = true;  // mandar HELLO assim que der

bool pingRecebido = false;  // ja chegou algum PING desde que ligou
bool pcSumiu = false;       // chegou PING antes, mas faz mais de 6 s que nao chega
unsigned long ultimoPing = 0;

char mensagemPC[2][17] = {"Iniciando...", "Aguardando PC"};  // ultimo LCD do PC
char aviso[2][17];          // mensagem local temporaria
unsigned long avisoAte = 0;
bool comAviso = false;

char codigo[7];             // o que esta sendo digitado
byte digitos = 0;
unsigned long ultimaTecla = 0;
bool esperandoResposta = false;
unsigned long enviouCodigoEm = 0;

char linha[48];             // linha chegando do PC
byte tamLinha = 0;
bool linhaLonga = false;

// ================= auxiliares =================

void copiarLinhaLCD(char *destino, const char *origem, byte tamanho) {
  byte n = 0;
  while (n < tamanho && n < 16) {
    destino[n] = origem[n];
    n++;
  }
  destino[n] = '\0';
}

// Ficou sem PC ou sem B: a ultima mensagem do PC (ex.: "Porta 1 aberta") nao
// vale mais. Ate o PC mandar outra depois do HELLO, o LCD mostra isto.
void esquecerMensagemPC() {
  strcpy(mensagemPC[0], "Aguarde...");
  mensagemPC[1][0] = '\0';
}

void apagarCodigo() {
  memset(codigo, 0, sizeof(codigo));
  digitos = 0;
}

void mostrarAviso(const char *linha1, const char *linha2, unsigned long ms) {
  copiarLinhaLCD(aviso[0], linha1, strlen(linha1));
  copiarLinhaLCD(aviso[1], linha2, strlen(linha2));
  avisoAte = millis() + ms;
  comAviso = true;
}

// ================= som =================
// Cada som: pares {frequencia, duracao em ms}; frequencia 0 = silencio; termina em {0, 0}.

const unsigned int SOM_OK[]     = {2000, 120, 0, 0};
const unsigned int SOM_ERRO[]   = {400, 150, 0, 80, 400, 150, 0, 0};
const unsigned int SOM_ALARME[] = {2500, 250, 1500, 250, 2500, 250, 1500, 250, 2500, 250, 1500, 250,
                                   2500, 250, 1500, 250, 2500, 250, 1500, 250, 2500, 250, 1500, 250,
                                   0, 0};

const unsigned int *somAtual = NULL;
byte passoSom = 0;
unsigned long proximoPassoSom = 0;

void tocarPasso() {
  unsigned int freq = somAtual[passoSom * 2];
  unsigned int duracao = somAtual[passoSom * 2 + 1];
  if (duracao == 0) {  // acabou
    noTone(PINO_BUZZER);
    digitalWrite(LED_BUILTIN, LOW);
    somAtual = NULL;
    return;
  }
  if (freq) {
    tone(PINO_BUZZER, freq);
    digitalWrite(LED_BUILTIN, HIGH);
  } else {
    noTone(PINO_BUZZER);
    digitalWrite(LED_BUILTIN, LOW);
  }
  proximoPassoSom = millis() + duracao;
}

void tocar(const unsigned int *som) {
  somAtual = som;
  passoSom = 0;
  tocarPasso();
}

void atualizarSom() {
  if (somAtual && (long)(millis() - proximoPassoSom) >= 0) {
    passoSom++;
    tocarPasso();
  }
}

// ================= I2C com o B =================

bool enviarAoB(byte cmd, byte arg) {
  for (byte tentativa = 0; tentativa < 2; tentativa++) {
    Wire.beginTransmission(ENDERECO_B);
    Wire.write(cmd);
    Wire.write(arg);
    if (Wire.endTransmission() == 0) return true;
  }
  return false;
}

void avisarFechou(byte i) {
  Serial.print("DOOR ");
  Serial.print(i + 1);
  Serial.print(" CLOSED\n");
}

void consultarB() {
  static unsigned long ultima = 0;
  if (millis() - ultima < INTERVALO_CONSULTA_B) return;
  ultima = millis();

  bool ok = false;
  byte estado = 0;
  if (Wire.requestFrom(ENDERECO_B, (byte)2) == 2) {
    estado = Wire.read();
    ok = (estado ^ Wire.read()) == 0xFF;  // o segundo byte e o primeiro invertido
  }
  while (Wire.available()) Wire.read();

  if (!ok) {
    if (falhasB < 255) falhasB++;
    if (falhasB >= FALHAS_PARA_B_FORA && estadoB != B_FORA) {
      estadoB = B_FORA;
      precisaSincronizar = true;  // quando voltar, as portas podem ter mudado
      apagarCodigo();
      esquecerMensagemPC();
    }
    return;
  }

  falhasB = 0;
  if (estadoB != B_OK) {
    estadoB = B_OK;
    precisaSincronizar = true;
  }
  if (estado & (1 << BIT_REINICIOU)) {
    enviarAoB(CMD_CIENTE, 0);
    precisaSincronizar = true;  // o B reiniciou: trancou tudo
  }
  // O B liga o bit no click de fechar e so desliga no proximo destravar.
  for (byte i = 0; i < NUM_PORTAS; i++) {
    bool clicou = estado & (1 << i);
    // na sincronizacao nao avisa: o HELLO ja desfaz o que estava em andamento
    if (clicou && !fechou[i] && !precisaSincronizar) avisarFechou(i);
    fechou[i] = clicou;
  }
}

// HELLO: "liguei e tranquei tudo". O backend desfaz as operacoes em andamento
// e manda o LCD de repouso.
void sincronizar() {
  if (!precisaSincronizar || estadoB != B_OK || pcSumiu) return;
  enviarAoB(CMD_TRANCAR, 0);
  Serial.print("HELLO ");
  Serial.print(NUM_PORTAS);
  Serial.print('\n');
  precisaSincronizar = false;
}

// ================= PC =================

void tratarComando(char *cmd) {
  if (strcmp(cmd, "PING") == 0) {
    ultimoPing = millis();
    pingRecebido = true;
    pcSumiu = false;
    if (estadoB == B_OK) Serial.print("PONG\n");
    return;
  }

  if (strncmp(cmd, "UNLOCK ", 7) == 0) {
    char n = cmd[7];
    if (cmd[8] == '\0' && n >= '1' && n < '1' + NUM_PORTAS && estadoB == B_OK && !pcSumiu) {
      enviarAoB(CMD_DESTRAVAR, n - '0');
    }
    return;
  }

  // Emergencia (codigo mestre ou painel): LOCK tranca todas, LOCK n so a porta n
  if (strcmp(cmd, "LOCK") == 0) {
    if (estadoB == B_OK) enviarAoB(CMD_TRANCAR, 0);
    return;
  }
  if (strncmp(cmd, "LOCK ", 5) == 0) {
    char n = cmd[5];
    if (cmd[6] == '\0' && n >= '1' && n < '1' + NUM_PORTAS && estadoB == B_OK) {
      enviarAoB(CMD_TRANCAR, n - '0');
    }
    return;
  }

  if (strncmp(cmd, "LCD ", 4) == 0) {
    char *texto = cmd + 4;
    char *barra = strchr(texto, '|');
    if (barra) {
      copiarLinhaLCD(mensagemPC[0], texto, barra - texto);
      copiarLinhaLCD(mensagemPC[1], barra + 1, strlen(barra + 1));
    } else {
      copiarLinhaLCD(mensagemPC[0], texto, strlen(texto));
      mensagemPC[1][0] = '\0';
    }
    esperandoResposta = false;  // o PC sempre responde um CODE com um LCD
    return;
  }

  if (strcmp(cmd, "BEEP OK") == 0) tocar(SOM_OK);
  else if (strcmp(cmd, "BEEP ERR") == 0) tocar(SOM_ERRO);
  else if (strcmp(cmd, "BEEP ALARM") == 0) tocar(SOM_ALARME);
  // qualquer outra coisa e ignorada
}

void lerPC() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      linha[tamLinha] = '\0';
      if (!linhaLonga) tratarComando(linha);
      tamLinha = 0;
      linhaLonga = false;
    } else if (tamLinha < sizeof(linha) - 1) {
      linha[tamLinha++] = c;
    } else {
      linhaLonga = true;  // linha grande demais: descarta inteira
    }
  }
}

void vigiarPing() {
  if (pingRecebido && !pcSumiu && millis() - ultimoPing > SEM_PING_MAX) {
    pcSumiu = true;
    precisaSincronizar = true;
    enviarAoB(CMD_TRANCAR, 0);
    apagarCodigo();
    esquecerMensagemPC();
    esperandoResposta = false;
  }
}

// ================= teclado =================

bool tecladoLiberado() {
  return estadoB == B_OK && !pcSumiu && !esperandoResposta;
}

void lerTeclado() {
  char tecla = teclado.getKey();
  if (!tecla || !tecladoLiberado()) return;
  ultimaTecla = millis();

  if (tecla >= '0' && tecla <= '9') {
    if (digitos < 6) codigo[digitos++] = tecla;
  } else if (tecla == '*') {
    if (digitos > 0) codigo[--digitos] = '\0';
  } else if (tecla == '#') {
    if (digitos == 6) {
      Serial.print("CODE ");
      Serial.print(codigo);
      Serial.print('\n');
      apagarCodigo();
      esperandoResposta = true;
      enviouCodigoEm = millis();
    } else if (digitos > 0) {
      mostrarAviso("O codigo tem", "6 digitos", 2000);
    }
  }
}

void vigiarTeclado() {
  if (digitos > 0 && millis() - ultimaTecla > TEMPO_DIGITANDO) apagarCodigo();
  if (esperandoResposta && millis() - enviouCodigoEm > TEMPO_RESPOSTA) {
    esperandoResposta = false;
    mostrarAviso("Sem resposta", "Tente de novo", 3000);
  }
  if (comAviso && (long)(millis() - avisoAte) >= 0) comAviso = false;
}

// ================= LCD =================

char naTela[2][17];  // o que esta no LCD agora (so reescreve a linha que mudou)

// Escrever uma linha no LCD leva uns 4 ms. Para nao deixar a serial do PC
// encher nesse tempo, escreve no maximo uma linha por volta do loop.
void mostrar(const char *linha1, const char *linha2) {
  const char *texto[2] = {linha1, linha2};
  for (byte n = 0; n < 2; n++) {
    char cheia[17];
    byte i = 0;
    for (; i < 16 && texto[n][i]; i++) cheia[i] = texto[n][i];
    for (; i < 16; i++) cheia[i] = ' ';
    cheia[16] = '\0';
    if (strcmp(cheia, naTela[n]) != 0) {
      strcpy(naTela[n], cheia);
      lcd.setCursor(0, n);
      lcd.print(cheia);
      return;  // a outra linha fica para a proxima volta
    }
  }
}

void atualizarLCD() {
  if (estadoB == B_FORA) {
    mostrar("Erro nas travas", "Chame a loja");
  } else if (pcSumiu) {
    mostrar("Sistema offline", "Aguarde...");
  } else if (comAviso) {
    mostrar(aviso[0], aviso[1]);
  } else if (esperandoResposta) {
    mostrar("Verificando...", "");
  } else if (digitos > 0) {
    char texto[17] = "Codigo: ";
    for (byte i = 0; i < 6; i++) texto[8 + i] = i < digitos ? '*' : '_';
    texto[14] = '\0';
    mostrar(texto, "*=apaga #=envia");
  } else {
    mostrar(mensagemPC[0], mensagemPC[1]);
  }
}

// ================= setup e loop =================

void setup() {
  Serial.begin(115200);  // contrato: 115200 baud
  pinMode(LED_BUILTIN, OUTPUT);
  pinMode(PINO_BUZZER, OUTPUT);

  lcd.begin(16, 2);
  lcd.clear();
  naTela[0][0] = naTela[1][0] = '\0';

  Wire.begin();
  Wire.setWireTimeout(25000, true);  // fio solto no I2C nao trava o A

  for (byte i = 0; i < NUM_PORTAS; i++) fechou[i] = false;
  atualizarLCD();
}

void loop() {
  lerPC();
  vigiarPing();
  consultarB();
  sincronizar();
  lerTeclado();
  vigiarTeclado();
  atualizarSom();
  atualizarLCD();
}
