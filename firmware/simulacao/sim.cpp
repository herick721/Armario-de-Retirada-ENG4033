// Simulacao no PC (Linux/WSL): os dois sketches de verdade rodando juntos, o
// A e o B ligados por um I2C em memoria e o A ligado ao backend por um
// pseudo-terminal (faz o papel da USB). Veja README.md desta pasta.
//
// Comandos pelo stdin (um por linha):
//   TECLAS 123456#     aperta teclas no teclado do A
//   PORTA n ABRE|FECHA solta/aperta a chave da porta n (no B); FECHA depois
//                      de ABRE e o click de fechar
//   B DESLIGA|LIGA     corta/religa o I2C do B
//   B REINICIA         reinicia o B
//   PC MUDO n          o A deixa de receber o que o PC manda por n ms
// Saida (stdout): PTY <caminho>, [LCD] ..., [SERVO n] ang, [A->PC] ..., [PC->A] ...,
//                 [SOM] freq, [B] texto do Serial Monitor do B
#include "stubs/Arduino.h"
#include "stubs/Wire.h"
#include "stubs/Servo.h"
#include "stubs/LiquidCrystal.h"
#include "stubs/Keypad.h"
#include <chrono>
#include <thread>
#include <fcntl.h>
#include <unistd.h>
#include <termios.h>
#include <poll.h>
#include <iostream>

std::map<int, TwoWire *> registro_i2c;
static auto inicio = std::chrono::steady_clock::now();
unsigned long sim_millis() {
  return (unsigned long)std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - inicio).count();
}
void sim_delay(unsigned long ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }

Placa placaA_obj, placaB_obj;

namespace placaA {
Placa &placa = placaA_obj;
#include "stubs/api_placa.h"
#include "../arduino_a_frente/arduino_a_frente.ino"
}
namespace placaB {
Placa &placa = placaB_obj;
#include "stubs/api_placa.h"
#include "../arduino_b_travas/arduino_b_travas.ino"
}

static void saida(const std::string &s) { std::cout << s << std::endl; }

int main() {
  int mestre = posix_openpt(O_RDWR | O_NOCTTY);
  grantpt(mestre); unlockpt(mestre);
  struct termios t; tcgetattr(mestre, &t); cfmakeraw(&t); tcsetattr(mestre, TCSANOW, &t);
  fcntl(mestre, F_SETFL, O_NONBLOCK);
  saida(std::string("PTY ") + ptsname(mestre));

  for (int i = 0; i < 2; i++) placaB_obj.nivel[placaB::PINO_CHAVE[i]] = LOW;  // portas comecam fechadas
  placaB::setup();
  bool aLigado = false;
  std::string ultimaTela, linhaPC, linhaB, entrada;
  int servo[2] = {-2, -2};
  unsigned somAnterior = 0;
  unsigned long mudoAte = 0;
  fcntl(0, F_SETFL, O_NONBLOCK);

  while (true) {
    // PC -> A
    char buf[256];
    ssize_t n = read(mestre, buf, sizeof buf);
    for (ssize_t i = 0; i < n; i++) {
      if (!aLigado) { aLigado = true; placaA::setup(); saida("[A] ligou (PC abriu a porta serial)"); }
      if (sim_millis() < mudoAte) continue;
      placaA_obj.serial.rx.push_back(buf[i]);
      if (buf[i] == '\n') { if (linhaPC != "PING") saida("[PC->A] " + linhaPC); linhaPC.clear(); }
      else linhaPC += buf[i];
    }
    // comandos do teste
    n = read(0, buf, sizeof buf);
    for (ssize_t i = 0; i < n; i++) {
      if (buf[i] != '\n') { entrada += buf[i]; continue; }
      char a[32] = "", b[32] = ""; int num = 0;
      if (sscanf(entrada.c_str(), "TECLAS %31s", a) == 1) for (char *c = a; *c; c++) placaA::teclado.fila.push_back(*c);
      else if (sscanf(entrada.c_str(), "PORTA %d %31s", &num, b) == 2) placaB_obj.nivel[placaB::PINO_CHAVE[num - 1]] = strcmp(b, "ABRE") == 0 ? HIGH : LOW;
      else if (entrada == "B DESLIGA") placaB_obj.wire.desligado = true;
      else if (entrada == "B LIGA") placaB_obj.wire.desligado = false;
      else if (entrada == "B REINICIA") { placaB::acabouDeLigar = true; placaB::filaInicio = placaB::filaFim = 0;
        for (auto &p : placaB::portas) { p.servo = Servo(); }
        placaB::setup(); }
      else if (sscanf(entrada.c_str(), "PC MUDO %d", &num) == 1) mudoAte = sim_millis() + num;
      saida("[ok] " + entrada);
      entrada.clear();
    }

    if (aLigado) placaA::loop();
    placaB::loop();

    // A -> PC
    std::string &tx = placaA_obj.serial.tx;
    if (!tx.empty()) {
      if (write(mestre, tx.data(), tx.size()) < 0) {}
      size_t p;
      static std::string pend;
      pend += tx; tx.clear();
      while ((p = pend.find('\n')) != std::string::npos) {
        std::string l = pend.substr(0, p);
        if (l != "PONG") saida("[A->PC] " + l);
        pend.erase(0, p + 1);
      }
    }
    // Serial Monitor do B
    for (char c : placaB_obj.serial.tx) {
      if (c == '\n') { saida("[B] " + linhaB); linhaB.clear(); } else if (c != '\r') linhaB += c;
    }
    placaB_obj.serial.tx.clear();

    if (aLigado) {
      std::string tela = std::string(placaA::lcd.tela[0]) + "|" + placaA::lcd.tela[1];
      if (tela != ultimaTela) { ultimaTela = tela; saida("[LCD] " + tela); }
      if (placaA_obj.tom != somAnterior) { somAnterior = placaA_obj.tom; if (somAnterior) saida("[SOM] " + std::to_string(somAnterior)); }
    }
    for (int i = 0; i < 2; i++) {
      int ang = placaB::portas[i].servo.angulo;
      if (ang != servo[i]) { servo[i] = ang; saida("[SERVO " + std::to_string(i + 1) + "] " + std::to_string(ang)); }
    }
    std::this_thread::sleep_for(std::chrono::microseconds(300));
  }
}
