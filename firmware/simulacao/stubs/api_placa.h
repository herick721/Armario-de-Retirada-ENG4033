// Incluido DENTRO do namespace de cada placa, depois de declarar `Placa &placa`.
inline unsigned long millis() { return sim_millis(); }
inline void delay(unsigned long ms) { sim_delay(ms); }
inline void pinMode(uint8_t p, uint8_t m) { placa.modo[p] = m; }
inline int digitalRead(uint8_t p) { return placa.ler(p); }
inline void digitalWrite(uint8_t p, uint8_t v) { placa.saida[p] = v; }
inline void tone(uint8_t, unsigned f) { placa.tom = f; }
inline void noTone(uint8_t) { placa.tom = 0; }
inline SerialSim &Serial = placa.serial;
inline TwoWire &Wire = placa.wire;
