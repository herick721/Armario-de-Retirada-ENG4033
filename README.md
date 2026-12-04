# Armário de Retirada — ENG4033

> README provisório, que será completado ao longo do semestre.

Projeto Integrado de Microcontroladores 2026.2, Tema D, em parceria com a Stone.

## A ideia

Um armário com portas travadas onde o cliente retira um pedido que pagou online,
sem precisar de atendente. Na compra, a loja reserva uma porta (ou coloca o
cliente numa fila, se todas estiverem ocupadas) e avisa quando o pedido estiver
lá dentro. O cliente vê na conta dele um código de 6 dígitos que não pode ser
adivinhado e pode ser trocado a qualquer hora. É só digitar o código no
teclado do armário que a porta certa abre.

O Arduino controla o hardware (travas, sensores, teclado, LCD) e o PC decide
tudo: valida os códigos, guarda os pedidos e mostra o painel do lojista.

## Stack

- **Firmware:** Arduino Uno (C++)
- **Backend:** Python 3 + FastAPI + MongoDB + pyserial
- **Interface:** HTML + CSS + JavaScript (fetch) servido pelo próprio backend

## Estrutura

```
Armario-de-Retirada-ENG4033/
├── README.md
├── docs/         <- contratos (docs/contratos.md) e site de teste (docs/deploy.md)
├── firmware/     <- código do Arduino e esquemático
├── backend/      <- API em Python, banco, ponte serial e segurança
├── interface/    <- loja web, painel do lojista e mensagens do LCD
└── montagem/     <- medidas, arquivos de corte e peças 3D
```

## Equipe

| Parte | Responsável |
|---|---|
| Firmware | Samuel Tourinho |
| Backend e segurança | Herick Pinheiro |
| Interface e montagem | Helena Gerk |
