# Simulação do firmware (sem hardware)

Roda os **dois sketches de verdade** no PC, ligados entre si por um I2C em
memória, e o A ligado ao backend de verdade por um pseudo-terminal (faz o papel
da USB). Serve para conferir o firmware contra o backend antes de ir para a
bancada. Precisa de Linux ou WSL (o pseudo-terminal é coisa de Linux) e do
ambiente do backend instalado (`backend/requirements.txt`).

```bash
# da raiz do repositório
g++ -std=c++17 -I firmware/simulacao/stubs -o firmware/simulacao/sim firmware/simulacao/sim.cpp
python firmware/simulacao/teste_integracao.py
```

O teste sobe o backend com mongomock, conecta na "porta serial" da simulação e
passa por 10 cenários, mostrando cada linha trocada, o LCD e os servos:

1. o backend abre a serial: `HELLO 2`, estado das portas, LCD de repouso, `PONG`;
2. depósito: `UNLOCK`, servo destrava, porta abre e fecha, servo tranca, `PRONTO`;
3. teclado: `*` apaga, `#` com menos de 6 dígitos avisa, código errado;
4. retirada com o código certo: `RETIRADO` quando a porta abre;
5. porta destravada que não abre: o B tranca sozinho em 15 s e o pedido volta;
6. porta aberta sem `UNLOCK`: alarme, a trava continua fechada;
7. B fora do ar: LCD de erro, sem `PONG`, o painel recusa depósito (503);
8. B reinicia no meio de um depósito: o backend desfaz na hora;
9. PC sem `PING` por 6 s: trava fecha, "Sistema offline", volta com `HELLO`;
10. porta que bate e volta só conta como fechada depois de 1 s parada.

Arquivos:

| Arquivo | Faz |
|---|---|
| `stubs/` | imitação mínima das bibliotecas do Arduino (pinos, Serial, Wire, Servo, LCD, Keypad) |
| `sim.cpp` | junta os dois sketches num programa e lê comandos como `PORTA 1 ABRE` e `TECLAS 123456#` |
| `teste_integracao.py` | sobe o backend, roda os cenários e confere tudo |

A simulação não pega problema elétrico (fio, fonte, ruído, ângulo do servo):
isso só a bancada mostra.
