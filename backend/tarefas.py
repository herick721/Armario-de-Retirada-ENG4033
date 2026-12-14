"""Tarefas que rodam sozinhas, numa thread separada do servidor web.

A cada 0,25 s chama Armario.verificar_prazos(), que cuida de tudo que depende
do relógio: porta destravada que não fechou a tempo, prazo de retirada
vencido, lojista atrasado para depositar, LCD voltando ao repouso, contagem
do bloqueio no LCD e a fila andando. A consulta é barata, então não precisa de
intervalos diferentes para cada coisa. Com 0,25 s a contagem do bloqueio
nunca pula um segundo (com 1 s, um atraso pequeno da thread pulava).
"""
import threading
import time

INTERVALO = 0.25  # segundo


class Tarefas:
    def __init__(self, armario):
        self.armario = armario
        self._rodando = False

    def iniciar(self):
        self._rodando = True
        threading.Thread(target=self._loop, daemon=True, name="tarefas").start()

    def parar(self):
        self._rodando = False

    def _loop(self):
        while self._rodando:
            try:
                self.armario.verificar_prazos()
            except Exception as erro:  # uma falha não pode matar a thread
                print(f"[tarefas] erro: {erro!r}", flush=True)
            time.sleep(INTERVALO)
