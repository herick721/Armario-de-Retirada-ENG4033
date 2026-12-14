"""Rotas da API REST (contrato 2: Interface <-> Backend). Lista completa em docs/contratos.md.

Loja (cliente logado por cookie de sessão):
  POST /api/contas, /api/login, /api/logout · GET /api/eu
  GET  /api/produtos
  POST /api/pedidos                 compra: reserva porta (e devolve o código) ou entra na fila
  GET  /api/meus-pedidos            pedidos do cliente, com posição na fila
  GET  /api/pedidos/{id}            um pedido do cliente
  POST /api/pedidos/{id}/codigo     gera um código novo (o anterior para de valer)
  GET  /api/avisos                  notificações recebidas

Painel (HTTP Basic, usuário do lojista):
  GET  /api/painel                  portas + pedidos + eventos + Arduino numa resposta só
  POST /api/pedidos/{id}/depositar | recolher | cancelar
  POST /api/teclado/destravar
  POST /api/emergencia/abrir | trancar   {porta: n} ou {} para todas
  POST /api/arduino/comando         comando manual do protocolo (teste)

Demo (só com --fake): POST /api/demo/linha, /api/demo/portas/{n}/retirar,
  /api/demo/portas/{n}/expirar, /api/demo/reiniciar

Documentação interativa gerada sozinha pelo FastAPI: http://localhost:8000/docs
"""
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Cookie, Depends, FastAPI, HTTPException, Response, status
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import catalogo, codigos, config, contas, db, estados
from backend.armario import Armario, OperacaoRecusada, PedidoNaoEncontrado
from backend.serial_bridge import SerialBridge, comando_valido
from backend.tarefas import Tarefas

PASTA_INTERFACE = Path(__file__).resolve().parent.parent / "interface"
COOKIE = "sessao"
TIPO_OPERACAO = {"DEPOSITANDO": "DEPÓSITO", "RETIRANDO": "RETIRADA", "RECOLHENDO": "RECOLHA"}


# ---------- formatos de entrada ----------

class NovaConta(BaseModel):
    nome: str = Field(min_length=1, max_length=60)
    email: str = Field(min_length=3, max_length=120)
    senha: str = Field(min_length=1, max_length=200)


class Login(BaseModel):
    email: str = Field(max_length=120)
    senha: str = Field(max_length=200)


class NovoPedido(BaseModel):
    produto_id: str = Field(examples=["caneca"])


class Comando(BaseModel):
    comando: str = Field(examples=["UNLOCK 1", "BEEP OK", "LCD Ola|Mundo"])


class Emergencia(BaseModel):
    porta: int | None = Field(default=None, examples=[1], description="sem porta = todas")


class LinhaArduino(BaseModel):
    linha: str = Field(max_length=40, examples=["DOOR 1 CLOSED", "CODE 123456"])


# ---------- formatos de saída ----------

def para_cliente(doc: dict) -> dict:
    """O que o cliente vê do próprio pedido. Daqui nunca sai o codigo_hmac."""
    return {
        "id": doc["_id"],
        "produto": doc["produto"],
        "preco": doc.get("preco"),
        "status": doc["status"],
        "porta_id": doc.get("porta_id"),
        "posicao_fila": db.posicao_na_fila(doc),
        "local": config.LOCAL_ARMARIO,
        "criado_em": doc["criado_em"],
        "expira_em": doc.get("expira_em"),
        "retirado_em": doc.get("retirado_em"),
        "pode_gerar_codigo": doc["status"] in estados.PODE_GERAR_CODIGO,
    }


def para_painel(doc: dict) -> dict:
    return {
        "id": doc["_id"],
        "produto": doc["produto"],
        "preco": doc.get("preco"),
        "cliente": doc.get("cliente_nome"),
        "status": doc["status"],
        "porta_id": doc.get("porta_id"),
        "posicao_fila": db.posicao_na_fila(doc),
        "criado_em": doc["criado_em"],
        "prazo_deposito": doc.get("prazo_deposito"),
        "deposito_atrasado": bool(doc.get("alertou_atraso")) and doc["status"] == "RESERVADO",
        "expira_em": doc.get("expira_em"),
    }


def porta_para_painel(porta_id: int) -> dict:
    """Formato que o painel da Helena já esperava, com `operacao` dentro da porta."""
    ocupante = db.pedido_na_porta(porta_id)
    operacao = None
    estado = "LIVRE"
    if ocupante:
        estado = "RESERVADA" if ocupante["status"] == "RESERVADO" else "OCUPADA"
        if ocupante["status"] in estados.EM_OPERACAO:
            operacao = {"tipo": TIPO_OPERACAO[ocupante["status"]], "pedido_id": ocupante["_id"], "alerta": False}
    return {
        "id": porta_id,
        "estado": estado,
        "pedido_id": ocupante["_id"] if ocupante else None,
        "operacao": operacao,
    }


# ---------- senha do painel (HTTP Basic) ----------

_basic = HTTPBasic()


def exigir_lojista(cred: HTTPBasicCredentials = Depends(_basic)) -> None:
    # compare_digest leva o mesmo tempo acertando ou errando, então não dá
    # para descobrir a senha medindo o tempo de resposta.
    usuario_ok = secrets.compare_digest(cred.username.encode(), config.PAINEL_USUARIO.encode())
    senha_ok = secrets.compare_digest(cred.password.encode(), config.PAINEL_SENHA.encode())
    if not (usuario_ok and senha_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="usuário ou senha incorretos",
            headers={"WWW-Authenticate": "Basic"},
        )


# ---------- sessão do cliente (cookie) ----------

def cliente_logado(sessao: str | None = Cookie(default=None)) -> dict:
    cliente = contas.cliente_da_sessao(sessao)
    if cliente is None:
        raise HTTPException(status_code=401, detail="entre na sua conta")
    return cliente


def _abrir_sessao(resposta: Response, cliente: dict) -> dict:
    token = contas.abrir_sessao(cliente["_id"])
    resposta.set_cookie(
        COOKIE, token, max_age=config.DURACAO_SESSAO_DIAS * 86400,
        httponly=True, samesite="lax", secure=config.COOKIE_SEGURO,
    )
    return {"nome": cliente["nome"], "email": cliente["_id"]}


# ---------- aplicação ----------

def criar_app(fake: bool = False, database=None, iniciar_serial: bool = True) -> FastAPI:
    ponte = SerialBridge(fake=fake)
    armario = Armario(ponte)
    ponte.armario = armario
    tarefas = Tarefas(armario)

    @asynccontextmanager
    async def ciclo_de_vida(app: FastAPI):
        db.conectar(database)
        if iniciar_serial:  # os testes desligam as threads e chamam tudo na mão
            ponte.iniciar()
            tarefas.iniciar()
        yield
        tarefas.parar()
        ponte.parar()

    app = FastAPI(title="Armário de retirada", lifespan=ciclo_de_vida)
    app.state.ponte = ponte
    app.state.armario = armario

    def executar(funcao, *args):
        """Traduz as exceções do armário para HTTP."""
        try:
            return funcao(*args)
        except PedidoNaoEncontrado as erro:
            raise HTTPException(status_code=404, detail=str(erro))
        except OperacaoRecusada as erro:
            raise HTTPException(status_code=409, detail=str(erro))
        except ConnectionError as erro:
            raise HTTPException(status_code=503, detail=str(erro))

    # ----- contas -----

    @app.post("/api/contas", status_code=201)
    def criar_conta(entrada: NovaConta, resposta: Response):
        try:
            cliente = contas.criar_conta(entrada.nome, entrada.email, entrada.senha)
        except contas.ContaInvalida as erro:
            raise HTTPException(status_code=400, detail=str(erro))
        return _abrir_sessao(resposta, cliente)

    @app.post("/api/login")
    def login(entrada: Login, resposta: Response):
        try:
            cliente = contas.autenticar(entrada.email, entrada.senha)
        except contas.MuitasTentativas as erro:
            raise HTTPException(status_code=429, detail=str(erro))
        except contas.ContaInvalida as erro:
            raise HTTPException(status_code=401, detail=str(erro))
        return _abrir_sessao(resposta, cliente)

    @app.post("/api/logout")
    def logout(resposta: Response, sessao: str | None = Cookie(default=None)):
        contas.fechar_sessao(sessao)
        resposta.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/eu")
    def eu(cliente: dict = Depends(cliente_logado)):
        return {"nome": cliente["nome"], "email": cliente["_id"]}

    # ----- loja -----

    @app.get("/api/produtos")
    def produtos():
        return catalogo.listar()

    @app.post("/api/pedidos", status_code=201)
    def criar_pedido(entrada: NovoPedido, cliente: dict = Depends(cliente_logado)):
        """Compra (pagamento simulado). Com porta livre: RESERVADO + código. Sem: NA_FILA."""
        pedido, codigo = executar(armario.comprar, cliente, entrada.produto_id)
        return {**para_cliente(pedido), "codigo": codigo}

    @app.get("/api/meus-pedidos")
    def meus_pedidos(cliente: dict = Depends(cliente_logado)):
        return [para_cliente(p) for p in db.pedidos_do_cliente(cliente["_id"])]

    def pedido_do_cliente(pedido_id: str, cliente: dict) -> dict:
        pedido = db.buscar_pedido(pedido_id)
        if pedido is None or pedido["cliente_email"] != cliente["_id"]:
            raise HTTPException(status_code=404, detail="pedido não encontrado")
        return pedido

    @app.get("/api/pedidos/{pedido_id}")
    def ver_pedido(pedido_id: str, cliente: dict = Depends(cliente_logado)):
        return para_cliente(pedido_do_cliente(pedido_id, cliente))

    @app.post("/api/pedidos/{pedido_id}/codigo")
    def novo_codigo(pedido_id: str, cliente: dict = Depends(cliente_logado)):
        """Gera um código novo. Só esta resposta tem o código; o banco guarda o HMAC."""
        codigo = executar(armario.gerar_novo_codigo, pedido_id, cliente["_id"])
        return {"codigo": codigo}

    @app.get("/api/avisos")
    def avisos(cliente: dict = Depends(cliente_logado)):
        return db.notificacoes_de(cliente["_id"])

    # ----- painel (com senha) -----

    painel_auth = [Depends(exigir_lojista)]

    @app.get("/api/painel", dependencies=painel_auth)
    def painel_dados():
        """Tudo que o painel desenha, do mesmo instante, numa requisição só."""
        ativos = db.listar_pedidos({"status": {"$nin": estados.FINAIS}})
        finalizados = db.listar_pedidos({"status": {"$in": estados.FINAIS}}, limite=10)
        return {
            "portas": [porta_para_painel(p) for p in config.PORTAS],
            "pedidos": [para_painel(p) for p in ativos + finalizados],
            "eventos": db.listar_eventos(30),
            "arduino": ponte.status(),
            "teclado_bloqueado_por": codigos.segundos_de_bloqueio(),
            "portas_em_emergencia": armario.portas_em_emergencia(),
            "demo": fake,
        }

    @app.post("/api/pedidos/{pedido_id}/depositar", dependencies=painel_auth)
    def depositar(pedido_id: str):
        """Destrava a porta reservada. Vira PRONTO no clique de fechar da porta (DOOR n CLOSED)."""
        return para_painel(executar(armario.iniciar_deposito, pedido_id))

    @app.post("/api/pedidos/{pedido_id}/recolher", dependencies=painel_auth)
    def recolher(pedido_id: str):
        """Destrava a porta de um pedido EXPIRADO. Vira DEVOLVIDO no clique de fechar da porta."""
        return para_painel(executar(armario.iniciar_recolha, pedido_id))

    @app.post("/api/pedidos/{pedido_id}/cancelar", dependencies=painel_auth)
    def cancelar(pedido_id: str):
        return para_painel(executar(armario.cancelar, pedido_id))

    @app.post("/api/teclado/destravar", dependencies=painel_auth)
    def destravar_teclado():
        armario.destravar_teclado()
        return {"ok": True}

    @app.post("/api/emergencia/abrir", dependencies=painel_auth)
    def abrir_emergencia(entrada: Emergencia):
        """Destrava sem pedido (uma porta ou todas). Tranca no clique de fechar ou em 30 s."""
        return {"abertas": executar(armario.abrir_emergencia_painel, entrada.porta)}

    @app.post("/api/emergencia/trancar", dependencies=painel_auth)
    def trancar_emergencia(entrada: Emergencia):
        """Tranca na hora (uma porta ou todas). Operação em andamento é desfeita."""
        return {"trancadas": executar(armario.trancar_emergencia_painel, entrada.porta)}

    @app.post("/api/arduino/comando", dependencies=painel_auth)
    def enviar_comando(entrada: Comando):
        """Rota de teste: manda um comando do protocolo direto para o Arduino."""
        if not comando_valido(entrada.comando):
            raise HTTPException(status_code=400, detail="comando fora do protocolo")
        try:
            ponte.enviar(entrada.comando)
        except ConnectionError as erro:
            raise HTTPException(status_code=503, detail=str(erro))
        db.registrar_evento("COMANDO_MANUAL", entrada.comando)
        return {"enviado": entrada.comando}

    # ----- demo (só no modo --fake) -----

    def exigir_demo():
        if not fake:
            raise HTTPException(status_code=404, detail="só existe no modo --fake")

    demo_auth = [Depends(exigir_lojista), Depends(exigir_demo)]

    @app.post("/api/demo/linha", dependencies=demo_auth)
    def demo_linha(entrada: LinhaArduino):
        """Faz o papel do Arduino: a linha entra como se tivesse chegado pela serial."""
        ponte.tratar_linha(entrada.linha)
        return {"recebido": entrada.linha if not entrada.linha.upper().startswith("CODE") else "CODE ******"}

    @app.post("/api/demo/portas/{porta_id}/retirar", dependencies=demo_auth)
    def demo_retirar(porta_id: int):
        return para_painel(executar(armario.demo_retirar, porta_id))

    @app.post("/api/demo/portas/{porta_id}/expirar", dependencies=demo_auth)
    def demo_expirar(porta_id: int):
        return para_painel(executar(armario.demo_expirar, porta_id))

    @app.post("/api/demo/reiniciar", dependencies=demo_auth)
    def demo_reiniciar():
        db.apagar_tudo()
        db.registrar_evento("DEMO_REINICIADA", "banco da demonstração apagado (contas mantidas)")
        return {"ok": True}

    # ----- páginas (interface/) -----

    def pagina(nome):
        arquivo = PASTA_INTERFACE / nome
        if not arquivo.is_file():
            raise HTTPException(status_code=404, detail=f"interface/{nome} não existe")
        return FileResponse(arquivo)

    @app.get("/", include_in_schema=False)
    def inicio():
        return RedirectResponse("/loja")

    @app.get("/loja", include_in_schema=False)
    def loja():
        return pagina("loja.html")

    @app.get("/painel", include_in_schema=False, dependencies=painel_auth)
    def painel():
        # a senha é pedida já na página: o navegador guarda e reenvia nas chamadas da API
        return pagina("painel.html")

    @app.get("/{arquivo}.{extensao}", include_in_schema=False)
    def arquivo_interface(arquivo: str, extensao: str):
        """CSS e JS que as páginas carregam (painel.css, painel.js, loja.js)."""
        if extensao not in ("css", "js") or "/" in arquivo or arquivo.startswith("."):
            raise HTTPException(status_code=404)
        return pagina(f"{arquivo}.{extensao}")

    if (PASTA_INTERFACE / "imagens").is_dir():
        app.mount("/imagens", StaticFiles(directory=PASTA_INTERFACE / "imagens"), name="imagens")

    return app
