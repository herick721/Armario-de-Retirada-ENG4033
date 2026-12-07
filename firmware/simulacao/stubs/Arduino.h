#pragma once
// Stub minimo da API do Arduino para rodar os sketches no PC (simulacao).
#include <cstdint>
#include <cstring>
#include <cstdlib>
#include <cstdio>
#include <string>
#include <deque>
#include <vector>
#include <map>
typedef uint8_t byte;
typedef bool boolean;
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define A0 14
#define A1 15
#define A2 16
#define A3 17
#define A4 18
#define A5 19
#define LED_BUILTIN 13
#define NO_KEY '\0'
unsigned long sim_millis();
void sim_delay(unsigned long ms);
inline void noInterrupts() {}
inline void interrupts() {}

struct SerialSim {
  std::deque<char> rx;
  std::string tx;
  void begin(long) {}
  int available() { return (int)rx.size(); }
  int read() { if (rx.empty()) return -1; char c = rx.front(); rx.pop_front(); return (unsigned char)c; }
  size_t print(const char *s) { tx += s; return strlen(s); }
  size_t print(char c) { tx += c; return 1; }
  size_t print(int v) { tx += std::to_string(v); return 1; }
  size_t print(unsigned v) { tx += std::to_string(v); return 1; }
  size_t print(long v) { tx += std::to_string(v); return 1; }
  size_t print(unsigned long v) { tx += std::to_string(v); return 1; }
  template <class T> size_t println(T v) { size_t n = print(v); tx += "\r\n"; return n + 2; }
  size_t println() { tx += "\r\n"; return 2; }
};

struct TwoWire;
extern std::map<int, TwoWire *> registro_i2c;
struct TwoWire {
  int endereco = -1;
  void (*aoReceber)(int) = nullptr;
  void (*aoPedir)() = nullptr;
  std::deque<uint8_t> rxbuf;
  std::vector<uint8_t> txbuf;
  int txEndereco = -1;
  bool desligado = false;  // simula o B fora do ar / fio solto
  void begin() {}
  void begin(int a) { endereco = a; registro_i2c[a] = this; }
  void setWireTimeout(unsigned long, bool) {}
  void onReceive(void (*f)(int)) { aoReceber = f; }
  void onRequest(void (*f)()) { aoPedir = f; }
  void beginTransmission(uint8_t a) { txEndereco = a; txbuf.clear(); }
  size_t write(uint8_t b) { txbuf.push_back(b); return 1; }
  size_t write(const uint8_t *d, size_t n) { for (size_t i = 0; i < n; i++) txbuf.push_back(d[i]); return n; }
  TwoWire *escravo(int a) { auto it = registro_i2c.find(a); if (it == registro_i2c.end() || it->second->desligado) return nullptr; return it->second; }
  uint8_t endTransmission() {
    TwoWire *e = escravo(txEndereco);
    if (!e) return 2;
    e->rxbuf.assign(txbuf.begin(), txbuf.end());
    if (e->aoReceber) e->aoReceber((int)txbuf.size());
    return 0;
  }
  uint8_t requestFrom(uint8_t a, uint8_t n) {
    rxbuf.clear();
    TwoWire *e = escravo(a);
    if (!e) return 0;
    e->txbuf.clear();
    if (e->aoPedir) e->aoPedir();
    for (size_t i = 0; i < e->txbuf.size() && i < n; i++) rxbuf.push_back(e->txbuf[i]);
    return (uint8_t)rxbuf.size();
  }
  int available() { return (int)rxbuf.size(); }
  int read() { if (rxbuf.empty()) return -1; int b = rxbuf.front(); rxbuf.pop_front(); return b; }
};

struct Placa {
  int nivel[20];   // o que o "mundo" poe no pino (-1 = solto)
  int modo[20];
  int saida[20];
  unsigned tom = 0;
  SerialSim serial;
  TwoWire wire;
  Placa() { for (int i = 0; i < 20; i++) { nivel[i] = -1; modo[i] = INPUT; saida[i] = 0; } }
  int ler(int p) { if (nivel[p] >= 0) return nivel[p]; return modo[p] == INPUT_PULLUP ? HIGH : LOW; }
};
