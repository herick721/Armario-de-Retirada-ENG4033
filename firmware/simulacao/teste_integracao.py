"""Teste de ponta a ponta sem hardware (Linux/WSL).

backend de verdade (com mongomock) <-> pseudo-terminal <-> firmware A <-> I2C <-> firmware B

Rode da raiz do repositório, depois de compilar a simulação (veja README.md):
    python firmware/simulacao/teste_integracao.py
"""
import os, re, subprocess, sys, threading, time
from pathlib import Path

PASTA = Path(__file__).resolve().parent
RAIZ = PASTA.parents[1]

sim = subprocess.Popen([str(PASTA / "sim")], stdin=subprocess.PIPE,
                       stdout=subprocess.PIPE, text=True, bufsize=1)
pty = sim.stdout.readline().split()[1]
os.environ.update(SERIAL_PORT=pty, PAINEL_SENHA="senha-teste", SECRET_KEY="x" * 32)
sys.path.insert(0, str(RAIZ))

import mongomock
from fastapi.testclient import TestClient
from backend import config, db
from backend.api import criar_app

LOG = []  # (tempo, linha)
def ler():
    for l in sim.stdout:
        LOG.append((time.time(), l.rstrip("\n")))
        print(f"  {time.strftime('%H:%M:%S')} {l.rstrip()}", flush=True)
threading.Thread(target=ler, daemon=True).start()

def cmd(c):
    sim.stdin.write(c + "\n"); sim.stdin.flush()

def esperar(padrao, timeout=5.0, desde=None):
    desde = desde or 0
    fim = time.time() + timeout
    while time.time() < fim:
        for t, l in list(LOG):
            if t >= desde and re.search(padrao, l):
                return l
        time.sleep(0.02)
    raise AssertionError(f"não apareceu: {padrao!r}")

def nao_aparece(padrao, segundos, desde):
    time.sleep(segundos)
    achou = [l for t, l in LOG if t >= desde and re.search(padrao, l)]
    assert not achou, f"apareceu {achou}"

def etapa(nome):
    print(f"\n=== {nome}", flush=True)
    return time.time()

# Ao sair, o backend fecha a serial com a thread de leitura ainda lendo: ignora esse erro.
terminou = False
_hook = threading.excepthook
threading.excepthook = lambda a: None if terminou else _hook(a)

AUTH = (config.PAINEL_USUARIO, "senha-teste")
banco = mongomock.MongoClient(tz_aware=True).db
app = criar_app(fake=False, database=banco, iniciar_serial=True)

def status(pid): return banco.pedidos.find_one({"_id": pid})["status"]
def esperar_status(pid, st, timeout=5):
    fim = time.time() + timeout
    while time.time() < fim:
        if status(pid) == st: return
        time.sleep(0.05)
    raise AssertionError(f"pedido {pid} está {status(pid)}, esperava {st}")
def eventos(): return [e["tipo"] for e in banco.eventos.find().sort("quando", 1)]

with TestClient(app) as c:
    ponte = app.state.ponte
    t = etapa("1. backend abre a serial: A liga, HELLO, estado das portas, LCD de repouso, PONG")
    esperar(r"\[A->PC\] HELLO 2", 6)
    esperar(r"\[A->PC\] DOOR 1 CLOSED"); esperar(r"\[A->PC\] DOOR 2 CLOSED")
    esperar(r"\[LCD\] Digite o codigo\s*\|e aperte #")
    fim = time.time() + 6
    while not ponte.disponivel() and time.time() < fim: time.sleep(0.1)
    assert ponte.disponivel(), "sem PONG"
    assert "ARDUINO_LIGOU" in eventos()
    print("  ok: Arduino disponível (PONG chegando)")

    cliente = TestClient(app)
    r = cliente.post("/api/contas", json={"nome": "Ana", "email": "ana@ex.com", "senha": "senha-forte-1"}); assert r.status_code == 201
    p1 = cliente.post("/api/pedidos", json={"produto_id": "caneca"}).json()
    codigo1 = p1["codigo"]; pid1 = p1["id"]
    assert p1["porta_id"] == 1 and p1["status"] == "RESERVADO"

    t = etapa("2. depósito na porta 1: UNLOCK, servo abre, porta abre e fecha, servo tranca, PRONTO")
    r = c.post(f"/api/pedidos/{pid1}/depositar", auth=AUTH); assert r.status_code == 200, r.text
    esperar(r"\[SERVO 1\] 90", 2, t)
    esperar(r"\[LCD\] Porta 1 aberta\s*\|Deposite e feche", 2, t)
    cmd("PORTA 1 ABRE"); esperar(r"\[A->PC\] DOOR 1 OPEN", 2, t)
    esperar_status(pid1, "DEPOSITANDO")
    t2 = time.time(); cmd("PORTA 1 FECHA")
    l = esperar(r"\[A->PC\] DOOR 1 CLOSED", 3, t2)
    esperar(r"\[SERVO 1\] 0", 2, t2)
    esperar_status(pid1, "PRONTO")
    atraso = [tt for tt, ll in LOG if tt >= t2 and "DOOR 1 CLOSED" in ll][0] - t2
    print(f"  ok: PRONTO; DOOR CLOSED {atraso:.2f}s depois de fechar (debounce de 1 s)")
    esperar(r"\[LCD\] Digite o codigo", 2, t2)

    t = etapa("3. teclado: * apaga, # com menos de 6 avisa, código errado")
    cmd("TECLAS 12"); esperar(r"\[LCD\] Codigo: \*\*____", 2, t)
    cmd("TECLAS *"); esperar(r"\[LCD\] Codigo: \*_____", 2, t)
    cmd("TECLAS #"); esperar(r"\[LCD\] O codigo tem\s*\|6 digitos", 2, t)
    esperar(r"\[LCD\] Codigo: \*_____", 4, t + 0.1)
    errado = "000000" if codigo1 != "000000" else "111111"
    t = time.time(); cmd("TECLAS *" + errado + "#")
    esperar(r"\[LCD\] Codigo invalido\s*\|Restam 2 tent", 3, t)
    esperar(r"\[SOM\] 400", 2, t)
    assert status(pid1) == "PRONTO"
    print("  ok")

    t = etapa("4. retirada com o código certo: UNLOCK 1, abre, RETIRADO, fecha, tranca")
    cmd("TECLAS " + codigo1 + "#")
    esperar(r"\[A->PC\] CODE \d{6}", 2, t)
    esperar(r"\[SERVO 1\] 90", 3, t)
    esperar(r"\[LCD\] Porta 1 aberta\s*\|Retire e feche", 3, t)
    esperar(r"\[SOM\] 2000", 2, t)
    cmd("PORTA 1 ABRE"); esperar(r"DOOR 1 OPEN", 2, t)
    esperar_status(pid1, "RETIRADO")
    t2 = time.time(); cmd("PORTA 1 FECHA"); esperar(r"\[SERVO 1\] 0", 3, t2)
    esperar(r"\[LCD\] Digite o codigo", 3, t2)
    print("  ok: RETIRADO")

    t = etapa("5. porta destravada que não abre: B tranca sozinho em 15 s, backend volta para RESERVADO")
    p2 = cliente.post("/api/pedidos", json={"produto_id": "caneca"}).json(); pid2 = p2["id"]
    porta2 = p2["porta_id"]
    t = time.time()
    assert c.post(f"/api/pedidos/{pid2}/depositar", auth=AUTH).status_code == 200
    esperar(rf"\[SERVO {porta2}\] 90", 2, t)
    l = esperar(rf"\[SERVO {porta2}\] 0", 17, t)
    dt = [tt for tt, ll in LOG if tt >= t and f"[SERVO {porta2}] 0" in ll][0] - t
    print(f"  servo trancou {dt:.1f}s depois do UNLOCK")
    assert 14.5 < dt < 16, dt
    esperar_status(pid2, "RESERVADO", 6)
    print("  ok: RESERVADO de novo")

    t = etapa("6. porta aberta sem UNLOCK: violação, BEEP ALARM, servo continua trancado")
    cmd(f"PORTA {porta2} ABRE"); esperar(rf"DOOR {porta2} OPEN", 2, t)
    esperar(r"\[SOM\] 2500", 2, t)
    assert "ALERTA_VIOLACAO" in eventos()
    nao_aparece(rf"\[SERVO {porta2}\] 90", 0.5, t)
    cmd(f"PORTA {porta2} FECHA"); esperar(rf"DOOR {porta2} CLOSED", 3, t)
    print("  ok")

    t = etapa("7. B fora do ar: LCD de erro, sem PONG (painel recusa depósito), volta com HELLO")
    cmd("B DESLIGA")
    esperar(r"\[LCD\] Erro nas travas", 2, t)
    fim = time.time() + 10
    while ponte.disponivel() and time.time() < fim: time.sleep(0.2)
    assert not ponte.disponivel()
    r = c.post(f"/api/pedidos/{pid2}/depositar", auth=AUTH); assert r.status_code == 503, r.text
    cmd("TECLAS 123456#"); nao_aparece(r"CODE", 0.5, time.time())
    t = time.time(); cmd("B LIGA")
    esperar(r"\[A->PC\] HELLO 2", 2, t)
    esperar(r"\[LCD\] Digite o codigo", 3, t)
    fim = time.time() + 5
    while not ponte.disponivel() and time.time() < fim: time.sleep(0.1)
    assert ponte.disponivel()
    print("  ok")

    t = etapa("8. B reinicia no meio de um depósito: trava fecha, A manda HELLO, backend desfaz na hora")
    assert c.post(f"/api/pedidos/{pid2}/depositar", auth=AUTH).status_code == 200
    esperar(rf"\[SERVO {porta2}\] 90", 2, t)
    esperar_status(pid2, "DEPOSITANDO")
    t = time.time(); cmd("B REINICIA")
    esperar(rf"\[SERVO {porta2}\] 0", 2, t)
    esperar(r"\[A->PC\] HELLO 2", 3, t)
    esperar_status(pid2, "RESERVADO", 2)
    print("  ok")

    t = etapa("9. PC para de mandar PING (6 s): trava fecha, 'Sistema offline'; volta com HELLO")
    assert c.post(f"/api/pedidos/{pid2}/depositar", auth=AUTH).status_code == 200
    esperar(rf"\[SERVO {porta2}\] 90", 2, t)
    t = time.time(); cmd("PC MUDO 9000")
    esperar(r"\[LCD\] Sistema offline", 8, t)
    esperar(rf"\[SERVO {porta2}\] 0", 1, t)
    dt = [tt for tt, ll in LOG if tt >= t and "Sistema offline" in ll][0] - t
    print(f"  offline depois de {dt:.1f}s sem PING")
    esperar(r"\[A->PC\] HELLO 2", 6, t + 8)
    esperar(r"\[LCD\] Digite o codigo", 3, t + 8)
    esperar_status(pid2, "RESERVADO", 2)
    print("  ok")

    t = etapa("10. porta que bate e volta: só conta como fechada (e tranca) depois de 1 s parada")
    assert c.post(f"/api/pedidos/{pid2}/depositar", auth=AUTH).status_code == 200
    esperar(rf"\[SERVO {porta2}\] 90", 2, t)
    cmd(f"PORTA {porta2} ABRE"); esperar(rf"DOOR {porta2} OPEN", 2, t)
    t = time.time(); cmd(f"PORTA {porta2} FECHA"); cmd(f"PORTA {porta2} ABRE")  # bateu e voltou
    nao_aparece(rf"DOOR {porta2} CLOSED|\[SERVO {porta2}\] 0", 1.5, t)
    cmd(f"PORTA {porta2} FECHA"); esperar(rf"DOOR {porta2} CLOSED", 3, t)
    esperar(rf"\[SERVO {porta2}\] 0", 1, t)
    esperar_status(pid2, "PRONTO")
    print("  ok: porta que bate e volta não gera CLOSED nem tranca; depois PRONTO")

    invalidas = [e["detalhe"] for e in banco.eventos.find({"tipo": {"$in": ["MENSAGEM_INVALIDA", "ERRO_INTERNO"]}})]
    assert not invalidas, invalidas
    print("\nTUDO OK. Nenhuma MENSAGEM_INVALIDA/ERRO_INTERNO no backend.")
    terminou = True
sim.kill()
