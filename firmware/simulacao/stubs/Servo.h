#pragma once
#include "Arduino.h"
struct Servo {
  int pino = -1; int angulo = -1; int antesDoAttach = -1;
  void attach(int p) { pino = p; if (antesDoAttach >= 0) angulo = antesDoAttach; else angulo = 90; }
  void write(int a) { if (pino < 0) antesDoAttach = a; else angulo = a; }
  int read() { return angulo; }
};
