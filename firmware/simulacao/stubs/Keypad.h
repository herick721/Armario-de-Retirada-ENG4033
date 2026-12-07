#pragma once
#include "Arduino.h"
#define makeKeymap(x) ((char *)x)
struct Keypad {
  std::deque<char> fila;  // teclas "apertadas" pela simulacao
  Keypad(char *, byte *, byte *, byte, byte) {}
  char getKey() { if (fila.empty()) return NO_KEY; char c = fila.front(); fila.pop_front(); return c; }
};
