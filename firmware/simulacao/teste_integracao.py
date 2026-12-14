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
MESTRE = "246810"
os.environ.update(SERIAL_PORT=pty, PAINEL_SENHA="senha-teste", SECRET_KEY="x" * 32, CODIGO_MESTRE=MESTRE)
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

def clicar(porta, depois_de=0.0):
    """Abre e fecha a porta: só o FECHA (aperta a chave) é o clique."""
    time.sleep(depois_de)
    cmd(f"PORTA {porta} ABRE"); time.sleep(0.15); cmd(f"PORTA {porta} FECHA")

TRANCADA, DESTRAVADA = 90, 0  # ANGULO_TRANCADA/ANGULO_DESTRAVADA do sketch B

with TestClient(app) as c:
    ponte = app.state.ponte
    t = etapa("1. backend abre a serial: A liga, HELLO, LCD de repouso, PONG (sem DOOR: não há estado de porta)")
    esperar(r"\[A->PC\] HELLO 2", 6)
    esperar(r"\[LCD\] Digite o codigo\s*\|e aperte #")
    fim = time.time() + 6
    while not ponte.disponivel() and time.time() < fim: time.sleep(0.1)
    assert ponte.disponivel(), "sem PONG"
    assert "ARDUINO_LIGOU" in eventos()
    assert not [l for _, l in LOG if "DOOR" in l]
    print("  ok: Arduino disponível (PONG chegando)")

    cliente = TestClient(app)
    r = cliente.post("/api/contas", json={"nome": "Ana", "email": "ana@ex.com", "senha": "senha-forte-1"}); assert r.status_code == 201
    p1 = cliente.post("/api/pedidos", json={"produto_id": "caneca"}).json()
    codigo1 = p1["codigo"]; pid1 = p1["id"]
    assert p1["porta_id"] == 1 and p1["status"] == "RESERVADO"

    t = etapa("2. depósito na porta 1: UNLOCK, servo destrava, abrir não manda nada, clique de fechar tranca e vira PRONTO")
    r = c.post(f"/api/pedidos/{pid1}/depositar", auth=AUTH); assert r.status_code == 200, r.text
    esperar(rf"\[SERVO 1\] {DESTRAVADA}", 2, t)
    esperar(r"\[LCD\] Porta 1 aberta\s*\|Deposite e feche", 2, t)
    time.sleep(1.1)
    cmd("PORTA 1 ABRE"); nao_aparece(r"DOOR", 0.5, t)
    assert status(pid1) == "DEPOSITANDO"
    t2 = time.time(); cmd("PORTA 1 FECHA")
    esperar(r"\[A->PC\] DOOR 1 CLOSED", 2, t2)
    esperar(rf"\[SERVO 1\] {TRANCADA}", 1, t2)
    esperar_status(pid1, "PRONTO")
    atraso = [tt for tt, ll in LOG if tt >= t2 and "DOOR 1 CLOSED" in ll][0] - t2
    print(f"  ok: PRONTO; DOOR CLOSED {atraso:.2f}s depois do clique")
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

    t = etapa("4. retirada com o código certo: UNLOCK 1, RETIRANDO até o clique de fechar, RETIRADO, tranca")
    cmd("TECLAS " + codigo1 + "#")
    esperar(r"\[A->PC\] CODE \d{6}", 2, t)
    esperar(rf"\[SERVO 1\] {DESTRAVADA}", 3, t)
    esperar(r"\[LCD\] Porta 1 aberta\s*\|Retire e feche", 3, t)
    esperar(r"\[SOM\] 2000", 2, t)
    esperar_status(pid1, "RETIRANDO")
    t2 = time.time(); clicar(1, depois_de=1.1)
    esperar(r"\[A->PC\] DOOR 1 CLOSED", 2, t2)
    esperar_status(pid1, "RETIRADO")
    esperar(rf"\[SERVO 1\] {TRANCADA}", 1, t2)
    esperar(r"\[LCD\] Digite o codigo", 3, t2)
    print("  ok: RETIRADO")

    t = etapa("5. porta destravada sem clique de fechar: B tranca sozinho em 30 s, backend volta para RESERVADO com alerta")
    p2 = cliente.post("/api/pedidos", json={"produto_id": "caneca"}).json(); pid2 = p2["id"]
    porta2 = p2["porta_id"]
    t = time.time()
    assert c.post(f"/api/pedidos/{pid2}/depositar", auth=AUTH).status_code == 200
    esperar(rf"\[SERVO {porta2}\] {DESTRAVADA}", 2, t)
    esperar(rf"\[SERVO {porta2}\] {TRANCADA}", 32, t)
    dt = [tt for tt, ll in LOG if tt >= t and f"[SERVO {porta2}] {TRANCADA}" in ll][0] - t
    print(f"  servo trancou {dt:.1f}s depois do UNLOCK")
    assert 29.5 < dt < 31, dt
    esperar_status(pid2, "RESERVADO", 6)
    assert "ALERTA_DEPOSITO_SEM_FECHAR" in eventos()
    print("  ok: RESERVADO de novo, painel pede para conferir a porta")

    t = etapa("6. clique com a porta trancada (esbarrão): o B ignora, nada chega ao PC")
    clicar(porta2)
    nao_aparece(rf"DOOR|\[SERVO {porta2}\]", 1.0, t)
    assert status(pid2) == "RESERVADO"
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
    esperar(rf"\[SERVO {porta2}\] {DESTRAVADA}", 2, t)
    esperar_status(pid2, "DEPOSITANDO")
    t = time.time(); cmd("B REINICIA")
    esperar(rf"\[SERVO {porta2}\] {TRANCADA}", 2, t)
    esperar(r"\[A->PC\] HELLO 2", 3, t)
    esperar_status(pid2, "RESERVADO", 2)
    print("  ok")

    t = etapa("9. PC para de mandar PING (6 s): trava fecha, 'Sistema offline'; volta com HELLO")
    assert c.post(f"/api/pedidos/{pid2}/depositar", auth=AUTH).status_code == 200
    esperar(rf"\[SERVO {porta2}\] {DESTRAVADA}", 2, t)
    t = time.time(); cmd("PC MUDO 9000")
    esperar(r"\[LCD\] Sistema offline", 8, t)
    esperar(rf"\[SERVO {porta2}\] {TRANCADA}", 1, t)
    dt = [tt for tt, ll in LOG if tt >= t and "Sistema offline" in ll][0] - t
    print(f"  offline depois de {dt:.1f}s sem PING")
    esperar(r"\[A->PC\] HELLO 2", 6, t + 8)
    esperar(r"\[LCD\] Digite o codigo", 3, t + 8)
    esperar_status(pid2, "RESERVADO", 2)
    print("  ok")

    t = etapa("10. clique no primeiro 1 s depois de destravar (servo tremendo) não conta; o de depois conta")
    assert c.post(f"/api/pedidos/{pid2}/depositar", auth=AUTH).status_code == 200
    esperar(rf"\[SERVO {porta2}\] {DESTRAVADA}", 2, t)
    clicar(porta2)
    nao_aparece(rf"DOOR {porta2} CLOSED|\[SERVO {porta2}\] {TRANCADA}", 0.8, t)
    assert status(pid2) == "DEPOSITANDO"
    t = time.time(); clicar(porta2, depois_de=0.3)
    esperar(rf"\[A->PC\] DOOR {porta2} CLOSED", 2, t)
    esperar(rf"\[SERVO {porta2}\] {TRANCADA}", 1, t)
    esperar_status(pid2, "PRONTO")
    print("  ok: o clique cedo foi ignorado; o seguinte fechou e virou PRONTO")

    t = etapa("11. código mestre no teclado: abre as duas portas; digitado de novo, tranca as duas (LOCK)")
    cmd("TECLAS " + MESTRE + "#")
    esperar(r"\[SERVO 1\] %d" % DESTRAVADA, 3, t)
    esperar(r"\[SERVO 2\] %d" % DESTRAVADA, 3, t)
    esperar(r"\[LCD\] Codigo mestre\s*\|Portas abertas", 3, t)
    assert status(pid2) == "PRONTO"  # o pedido da porta 2 não muda, só vira alerta
    assert "ALERTA_ABERTURA_EMERGENCIA" in eventos()
    t = time.time(); cmd("TECLAS " + MESTRE + "#")
    esperar(r"\[SERVO 1\] %d" % TRANCADA, 3, t)
    esperar(r"\[SERVO 2\] %d" % TRANCADA, 3, t)
    esperar(r"\[LCD\] Codigo mestre\s*\|Portas trancadas", 3, t)
    nao_aparece(r"DOOR", 0.3, t)  # trancar por comando não é clique
    print("  ok")

    t = etapa("12. emergência pelo painel: abre e tranca uma porta, depois todas")
    r = c.post("/api/emergencia/abrir", json={"porta": 1}, auth=AUTH); assert r.json() == {"abertas": [1]}, r.text
    esperar(r"\[SERVO 1\] %d" % DESTRAVADA, 2, t)
    esperar(r"\[LCD\] Loja abriu\s*\|porta 1", 2, t)
    t = time.time(); r = c.post("/api/emergencia/trancar", json={"porta": 1}, auth=AUTH); assert r.status_code == 200
    esperar(r"\[SERVO 1\] %d" % TRANCADA, 2, t)
    t = time.time(); c.post("/api/emergencia/abrir", json={}, auth=AUTH)
    esperar(r"\[SERVO 2\] %d" % DESTRAVADA, 2, t)
    clicar(2, depois_de=1.1)  # alguém fecha a porta 2: tranca sozinha
    esperar(r"\[SERVO 2\] %d" % TRANCADA, 2, t + 1)
    t = time.time(); c.post("/api/emergencia/trancar", json={}, auth=AUTH)
    esperar(r"\[SERVO 1\] %d" % TRANCADA, 2, t)
    esperar(r"\[LCD\] Loja trancou\s*\|todas as portas", 2, t)
    print("  ok")

    t = etapa("13. 3 erros: LCD conta os segundos do bloqueio; o código mestre ainda abre e libera o teclado")
    for _ in range(3):
        t2 = time.time(); cmd("TECLAS 000000#"); esperar(r"\[SOM\] 400", 3, t2); time.sleep(0.3)
    esperar(r"\[LCD\] Bloqueado\s*\|Aguarde 60s", 3, t)
    esperar(r"\[LCD\] Bloqueado\s*\|Aguarde 59s", 2.5, t)
    esperar(r"\[LCD\] Bloqueado\s*\|Aguarde 58s", 2.5, t)
    t = time.time(); cmd("TECLAS " + MESTRE + "#")
    esperar(r"\[SERVO 1\] %d" % DESTRAVADA, 3, t)
    assert c.get("/api/painel", auth=AUTH).json()["teclado_bloqueado_por"] == 0
    t = time.time(); cmd("TECLAS " + MESTRE + "#")
    esperar(r"\[SERVO 1\] %d" % TRANCADA, 3, t)
    esperar(r"\[LCD\] Digite o codigo", 8, t)
    print("  ok")

    invalidas = [e["detalhe"] for e in banco.eventos.find({"tipo": {"$in": ["MENSAGEM_INVALIDA", "ERRO_INTERNO"]}})]
    assert not invalidas, invalidas
    print("\nTUDO OK. Nenhuma MENSAGEM_INVALIDA/ERRO_INTERNO no backend.")
    terminou = True
sim.kill()
