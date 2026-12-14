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
passa por 13 cenários, mostrando cada linha trocada, o LCD e os servos:

1. o backend abre a serial: `HELLO 2`, LCD de repouso, `PONG`;
2. depósito: `UNLOCK`, servo destrava, abrir não manda nada, o clique de
   fechar manda `DOOR 1 CLOSED`, o servo tranca e o pedido vira `PRONTO`;
3. teclado: `*` apaga, `#` com menos de 6 dígitos avisa, código errado;
4. retirada com o código certo: `RETIRANDO` até o clique de fechar, aí `RETIRADO`;
5. porta destravada sem clique: o B tranca sozinho em 30 s, o pedido volta e o
   painel recebe o alerta para conferir a porta;
6. clique com a porta trancada (esbarrão): o B ignora, nada chega ao PC;
7. B fora do ar: LCD de erro, sem `PONG`, o painel recusa depósito (503);
8. B reinicia no meio de um depósito: o backend desfaz na hora;
9. PC sem `PING` por 6 s: trava fecha, "Sistema offline", volta com `HELLO`;
10. clique no primeiro 1 s depois de destravar (servo tremendo) não conta;
11. código mestre no teclado abre as duas portas; de novo, `LOCK` tranca as duas;
12. emergência pelo painel: abre e tranca uma porta, depois todas;
13. 3 erros: o LCD conta os segundos do bloqueio e o código mestre ainda abre.

Arquivos:

| Arquivo | Faz |
|---|---|
| `stubs/` | imitação mínima das bibliotecas do Arduino (pinos, Serial, Wire, Servo, LCD, Keypad) |
| `sim.cpp` | junta os dois sketches num programa e lê comandos como `PORTA 1 ABRE` (solta a chave), `PORTA 1 FECHA` (aperta: o clique) e `TECLAS 123456#` |
| `teste_integracao.py` | sobe o backend, roda os cenários e confere tudo |

A simulação não pega problema elétrico (fio, fonte, ruído, ângulo do servo):
isso só a bancada mostra.
