#pragma once
#include "Arduino.h"
struct LiquidCrystal {
  char tela[2][17]; int lin = 0, col = 0;
  LiquidCrystal(int, int, int, int, int, int) { clear(); }
  void begin(int, int) {}
  void clear() { for (int l = 0; l < 2; l++) { memset(tela[l], ' ', 16); tela[l][16] = 0; } lin = col = 0; }
  void setCursor(int c, int l) { col = c; lin = l; }
  size_t print(char ch) { if (col < 16) tela[lin][col++] = ch; return 1; }
  size_t print(const char *s) { size_t n = 0; while (*s) n += print(*s++); return n; }
};
