"""Regras do armário: o que fazer quando chega algo da loja, do painel ou do Arduino.

A ponte serial só traduz linhas de texto; quem decide é este arquivo.

Fluxo (os status estão em estados.py):

  Compra      porta livre? -> RESERVADO (cliente já vê a porta e o código)
              senão        -> NA_FILA   (cliente vê a posição; quando uma porta
                                         liberar, a fila anda e ele é avisado)
  Depósito    lojista, já no armário, clica Depositar -> DEPOSITANDO + UNLOCK
              porta abriu e fechou -> PRONTO (prazo de retirada começa, cliente avisado)
              porta não abriu      -> volta a RESERVADO (é só clicar de novo)
  Retirada    código certo -> RETIRANDO + UNLOCK
              porta abriu        -> RETIRADO (só aqui o código morre)
              porta não abriu    -> volta a PRONTO, o MESMO código continua valendo
  Expiração   prazo passou -> EXPIRADO; Recolher -> RECOLHENDO -> DEVOLVIDO

Tudo que importa fica no banco (status + `desde`); a memória só guarda
quando o LCD deve voltar ao repouso. Um único lock (RLock) em volta de cada
operação garante que a thread da serial, a das tarefas e as rotas da API
não pisam uma na outra, e que duas compras não pegam a mesma porta.

Porta que abre sem operação é violação: BEEP ALARM e alerta.
"""
import secrets
import threading
from datetime import timedelta

from backend import catalogo, codigos, config, db, estados, notificacoes
from backend import mensagens as msg


class OperacaoRecusada(Exception):
    """Pedido que não pode ser feito agora (vira HTTP 409)."""


class PedidoNaoEncontrado(Exception):
    """Vira HTTP 404. Exceção própria para um KeyError de bug não virar 404."""


class Armario:
    def __init__(self, ponte):
        self.ponte = ponte
        self._lock = threading.RLock()
        self._lcd_repouso_em = None  # quando a mensagem temporária do LCD acaba

    # ================= loja =================

    def comprar(self, cliente: dict, produto_id: str) -> tuple[dict, str | None]:
        """Cria o pedido (pagamento simulado). Devolve (pedido, codigo ou None).

        Se tiver porta livre o pedido já sai RESERVADO e o código vem junto.
        Se não, fica NA_FILA e o código só existe depois da reserva.
        """
        produto = catalogo.buscar(produto_id)
        if produto is None:
            raise PedidoNaoEncontrado("produto não existe")
        with self._lock:
            pedido = {
                "_id": secrets.token_hex(6),  # aleatório: não dá para chutar pedidos vizinhos
                "cliente_email": cliente["_id"],
                "cliente_nome": cliente["nome"],
                "produto_id": produto["id"],
                "produto": produto["nome"],
                "preco": produto["preco"],
                "status": estados.STATUS_INICIAL,
                "desde": db.agora(),
                "criado_em": db.agora(),
                "codigo_hmac": None,
                "porta_id": None,
                "prazo_deposito": None,
                "expira_em": None,
                "porta_abriu": False,
            }
            db.inserir_pedido(pedido)
            db.registrar_evento("PEDIDO_CRIADO", f"{produto['nome']} para {cliente['nome']}",
                                pedido_id=pedido["_id"])
            self._avancar_fila(sem_aviso=pedido["_id"])  # quem acabou de comprar vê na tela
            pedido = db.buscar_pedido(pedido["_id"])
            codigo = None
            if pedido["status"] == "RESERVADO":
                codigo = self._trocar_codigo(pedido)
            return pedido, codigo

    def gerar_novo_codigo(self, pedido_id: str, email: str) -> str:
        """Botão 'ver código' da loja: cada clique gera um código novo e o anterior morre."""
        with self._lock:
            pedido = self._buscar(pedido_id)
            if pedido["cliente_email"] != email:
                raise PedidoNaoEncontrado("pedido não encontrado")  # não revela que existe
            if pedido["status"] not in estados.PODE_GERAR_CODIGO:
                raise OperacaoRecusada(f"pedido está {pedido['status']}, não dá para gerar código agora")
            return self._trocar_codigo(pedido)

    # ================= painel =================

    def iniciar_deposito(self, pedido_id: str) -> dict:
        """O lojista está na frente do armário e clica Depositar: a porta reservada destrava."""
        with self._lock:
            pedido = self._exigir(pedido_id, "RESERVADO", "depositar")
            self._exigir_arduino()
            pedido = estados.aplicar(pedido, "iniciar_deposito", porta_abriu=False)
            return self._destravar(pedido, msg.DEPOSITO)

    def iniciar_recolha(self, pedido_id: str) -> dict:
        with self._lock:
            pedido = self._exigir(pedido_id, "EXPIRADO", "recolher")
            self._exigir_arduino()
            pedido = estados.aplicar(pedido, "iniciar_recolha", porta_abriu=False)
            return self._destravar(pedido, msg.RECOLHA)

    def cancelar(self, pedido_id: str) -> dict:
        """Cancela com estorno simulado. A porta (se tinha) libera e a fila anda."""
        with self._lock:
            pedido = self._buscar(pedido_id)
            try:
                pedido = estados.aplicar(pedido, "cancelar", codigo_hmac=None)
            except estados.TransicaoInvalida:
                raise OperacaoRecusada(f"pedido está {pedido['status']}, não dá para cancelar") from None
            notificacoes.avisar(pedido, "cancelado")
            self._avancar_fila()
            return db.buscar_pedido(pedido_id)

    def destravar_teclado(self) -> None:
        with self._lock:
            codigos.destravar_teclado()
            db.registrar_evento("TECLADO_DESTRAVADO", "liberado pelo lojista")
            self._enviar_sem_falhar(msg.lcd(msg.REPOUSO))
            self._lcd_repouso_em = None

    def unlock_manual(self, porta_id: int) -> None:
        """Rota de teste do painel: a porta abrir logo depois não é violação."""
        with self._lock:
            db.atualizar_porta(porta_id, manual_ate=db.agora() + timedelta(seconds=config.TEMPO_UNLOCK_MANUAL))

    # ================= Arduino =================

    def arduino_ligou(self, linha: str) -> None:
        """HELLO: o Arduino (re)iniciou e trancou tudo. Operações em andamento são desfeitas."""
        with self._lock:
            db.registrar_evento("ARDUINO_LIGOU", linha)
            for porta in db.listar_portas():
                pedido = db.operacao_na_porta(porta["_id"])
                if pedido:
                    self._operacao_falhou(pedido, "Arduino reiniciou")
            self._enviar_sem_falhar(msg.lcd(msg.REPOUSO))
            self._lcd_repouso_em = None

    def codigo_digitado(self, codigo: str) -> None:
        # O código digitado NUNCA vai para o log: o painel não pode ver códigos.
        with self._lock:
            bloqueio = codigos.segundos_de_bloqueio()
            if bloqueio:
                db.registrar_evento("TENTATIVA_BLOQUEADA", f"teclado bloqueado por mais {bloqueio}s")
                self._enviar_sem_falhar("BEEP ERR")
                self._lcd_temporario(msg.lcd(msg.BLOQUEADO, segundos=bloqueio), bloqueio)
                return

            pedido, motivo = codigos.identificar(codigo)
            if motivo == "em_andamento":
                self._lcd_temporario(msg.lcd(msg.JA_DESTRAVADA, porta=pedido["porta_id"]))
                return
            if motivo != "ok":
                self._codigo_errado(motivo, pedido)
                return

            codigos.registrar_acerto()
            pedido = estados.aplicar(pedido, "iniciar_retirada", porta_abriu=False)
            try:
                self._destravar(pedido, msg.RETIRADA)
                self._enviar_sem_falhar("BEEP OK")
            except ConnectionError:
                pass  # _destravar já voltou o pedido para PRONTO e avisou o painel

    def porta_mudou(self, porta_id: int, aberta: bool) -> None:
        with self._lock:
            porta = db.buscar_porta(porta_id)
            if porta is None:
                db.registrar_evento("MENSAGEM_INVALIDA", f"porta {porta_id} não existe")
                return
            agora = db.agora()
            db.atualizar_porta(porta_id, aberta=aberta, aberta_desde=agora if aberta else None, alertou_aberta=False)
            db.registrar_evento("PORTA_ABERTA" if aberta else "PORTA_FECHADA",
                                f"porta {porta_id} {'abriu' if aberta else 'fechou'}", porta_id=porta_id)

            pedido = db.operacao_na_porta(porta_id)
            if aberta:
                if pedido is None:
                    manual = porta.get("manual_ate")
                    if manual and manual > agora:
                        db.atualizar_porta(porta_id, manual_ate=None)
                    else:
                        db.registrar_evento("ALERTA_VIOLACAO", f"porta {porta_id} abriu sem UNLOCK", porta_id=porta_id)
                        self._enviar_sem_falhar("BEEP ALARM")
                elif pedido["status"] == "RETIRANDO":
                    # a porta abriu de verdade: agora sim o código morre
                    estados.aplicar(pedido, "porta_abriu", retirado_em=agora, codigo_hmac=None)
                else:
                    db.marcar_pedido(pedido["_id"], porta_abriu=True)
                return

            # fechou
            if pedido and pedido.get("porta_abriu"):
                if pedido["status"] == "DEPOSITANDO":
                    pronto = estados.aplicar(
                        pedido, "depositar", expira_em=agora + timedelta(minutes=config.PRAZO_RETIRADA_MIN))
                    notificacoes.avisar(pronto, "pronto")
                elif pedido["status"] == "RECOLHENDO":
                    estados.aplicar(pedido, "recolher", codigo_hmac=None)
                self._enviar_sem_falhar(msg.lcd(msg.REPOUSO))
            elif not pedido and db.pedido_na_porta(porta_id) is None:
                # retirada terminou (pedido já RETIRADO) ou porta vazia fechada
                self._enviar_sem_falhar(msg.lcd(msg.REPOUSO))
            self._avancar_fila()  # porta fechada e vazia: a fila pode andar

    # ================= tarefas periódicas =================

    def verificar_prazos(self) -> None:
        """Chamada a cada segundo pela thread de tarefas."""
        with self._lock:
            agora = db.agora()

            # porta destravada que não abriu: desfaz, sem perder nada
            for pedido in db.operacoes_vencidas(agora - timedelta(seconds=config.TEMPO_PARA_ABRIR)):
                self._operacao_falhou(pedido, f"porta não abriu em {config.TRAVA_FIRMWARE} s")
                self._enviar_sem_falhar(msg.lcd(msg.REPOUSO))

            # prazo de retirada
            for pedido in db.listar_vencidos(agora):
                try:
                    expirado = estados.aplicar(pedido, "expirar")
                except estados.TransicaoInvalida:
                    continue  # foi retirado no mesmo instante
                db.registrar_evento("ALERTA_PRAZO_VENCIDO", f"recolha o pedido da porta {pedido['porta_id']}",
                                    porta_id=pedido["porta_id"], pedido_id=pedido["_id"])
                notificacoes.avisar(expirado, "expirado")

            # lojista atrasado para depositar
            for pedido in db.reservas_atrasadas(agora):
                db.marcar_pedido(pedido["_id"], alertou_atraso=True)
                db.registrar_evento("ALERTA_DEPOSITO_ATRASADO",
                                    f"porta {pedido['porta_id']} reservada e ainda sem depósito",
                                    porta_id=pedido["porta_id"], pedido_id=pedido["_id"])

            # porta aberta demais
            for porta in db.listar_portas():
                desde = porta.get("aberta_desde")
                if porta["aberta"] and desde and not porta.get("alertou_aberta") \
                        and (agora - desde).total_seconds() > config.TEMPO_PORTA_ABERTA:
                    db.atualizar_porta(porta["_id"], alertou_aberta=True)
                    db.registrar_evento("ALERTA_PORTA_ABERTA_DEMAIS",
                                        f"porta {porta['_id']} aberta há mais de {config.TEMPO_PORTA_ABERTA}s",
                                        porta_id=porta["_id"])

            # LCD volta ao repouso depois de mensagem temporária
            if self._lcd_repouso_em and agora >= self._lcd_repouso_em:
                self._lcd_repouso_em = None
                self._enviar_sem_falhar(msg.lcd(msg.REPOUSO))

            # rede de segurança: depois de um reinício, por exemplo
            self._avancar_fila()

    # ================= demo (só com --fake) =================

    def demo_expirar(self, porta_id: int) -> dict:
        with self._lock:
            pedido = db.pedido_na_porta(porta_id)
            if pedido is None or pedido["status"] != "PRONTO":
                raise OperacaoRecusada("não há pedido pronto nessa porta")
            db.marcar_pedido(pedido["_id"], expira_em=db.agora() - timedelta(seconds=1))
            self.verificar_prazos()
            return db.buscar_pedido(pedido["_id"])

    def demo_retirar(self, porta_id: int) -> dict:
        """Faz de conta que o cliente digitou o código certo da porta."""
        with self._lock:
            pedido = db.pedido_na_porta(porta_id)
            if pedido is None or pedido["status"] != "PRONTO":
                raise OperacaoRecusada("não há pedido pronto nessa porta")
            pedido = estados.aplicar(pedido, "iniciar_retirada", porta_abriu=False)
            db.registrar_evento("DEMO_CODIGO_VALIDO", f"bancada simulou código da porta {porta_id}",
                                porta_id=porta_id, pedido_id=pedido["_id"])
            return self._destravar(pedido, msg.RETIRADA)

    # ================= internos =================

    def _buscar(self, pedido_id: str) -> dict:
        pedido = db.buscar_pedido(pedido_id)
        if pedido is None:
            raise PedidoNaoEncontrado("pedido não encontrado")
        return pedido

    def _exigir(self, pedido_id: str, status: str, acao: str) -> dict:
        pedido = self._buscar(pedido_id)
        if pedido["status"] != status:
            raise OperacaoRecusada(f"pedido está {pedido['status']}, só dá para {acao} pedido {status}")
        return pedido

    def _exigir_arduino(self) -> None:
        if not self.ponte.disponivel():
            raise ConnectionError("Arduino não está respondendo")

    def _trocar_codigo(self, pedido: dict) -> str:
        codigo, codigo_hmac = codigos.gerar_codigo()
        if not db.trocar_codigo(pedido["_id"], codigo_hmac):
            raise OperacaoRecusada("o pedido mudou de status, tente de novo")
        db.registrar_evento("CODIGO_GERADO", "cliente gerou um código novo (o anterior deixou de valer)",
                            porta_id=pedido.get("porta_id"), pedido_id=pedido["_id"])
        return codigo

    def _porta_livre(self) -> int | None:
        """Primeira porta fechada, sem pedido e sem destravamento manual."""
        agora = db.agora()
        for porta in db.listar_portas():
            manual = porta.get("manual_ate")
            if porta["aberta"] or (manual and manual > agora):
                continue
            if db.pedido_na_porta(porta["_id"]) is None:
                return porta["_id"]
        return None

    def _avancar_fila(self, sem_aviso: str | None = None) -> None:
        while True:
            fila = db.fila()
            if not fila:
                return
            porta_id = self._porta_livre()
            if porta_id is None:
                return
            prazo = db.agora() + timedelta(minutes=config.PRAZO_DEPOSITO_MIN)
            reservado = estados.aplicar(fila[0], "reservar", porta_id=porta_id, prazo_deposito=prazo,
                                        alertou_atraso=False)
            if reservado["_id"] != sem_aviso:
                notificacoes.avisar(reservado, "reservado")

    def _destravar(self, pedido: dict, lcd) -> dict:
        porta_id = pedido["porta_id"]
        try:
            self._enviar(f"UNLOCK {porta_id}")
        except ConnectionError:
            self._operacao_falhou(pedido, "Arduino desconectado")
            self._enviar_sem_falhar(msg.lcd(msg.FALHA))
            raise
        self._lcd_repouso_em = None  # a mensagem da operação fica até ela terminar
        self._enviar_sem_falhar(msg.lcd(lcd, porta=porta_id))
        return db.buscar_pedido(pedido["_id"])

    def _operacao_falhou(self, pedido: dict, motivo: str) -> None:
        evento = {"DEPOSITANDO": "deposito_falhou", "RETIRANDO": "retirada_falhou",
                  "RECOLHENDO": "recolha_falhou"}[pedido["status"]]
        try:
            estados.aplicar(pedido, evento)
        except estados.TransicaoInvalida:
            return
        tipo = {"deposito_falhou": "DEPOSITO", "retirada_falhou": "RETIRADA", "recolha_falhou": "RECOLHA"}[evento]
        extra = " (o código continua valendo)" if tipo == "RETIRADA" else ""
        db.registrar_evento(f"{tipo}_NAO_ABERTA", f"{motivo}{extra}",
                            porta_id=pedido["porta_id"], pedido_id=pedido["_id"])

    def _codigo_errado(self, motivo: str, pedido: dict | None) -> None:
        self._enviar_sem_falhar("BEEP ERR")
        if motivo == "vencido":
            db.registrar_evento("CODIGO_VENCIDO", "cliente digitou código depois do prazo",
                                porta_id=pedido.get("porta_id"), pedido_id=pedido["_id"])
            self._lcd_temporario(msg.lcd(msg.VENCIDO))
            return
        if motivo == "ja_usado":
            db.registrar_evento("ALERTA_CODIGO_REUSADO", "código de pedido já retirado")
        else:
            db.registrar_evento("CODIGO_RECUSADO", motivo)
        restantes, bloqueio = codigos.registrar_erro()
        if bloqueio:
            db.registrar_evento("ALERTA_TECLADO_BLOQUEADO",
                                f"{bloqueio}s após {config.ERROS_PARA_BLOQUEAR} erros")
            self._lcd_temporario(msg.lcd(msg.BLOQUEADO, segundos=bloqueio), bloqueio)
        elif motivo == "nao_pronto":
            self._lcd_temporario(msg.lcd(msg.NAO_PRONTO))
        else:
            self._lcd_temporario(msg.lcd(msg.INVALIDO, restantes=restantes))

    def _lcd_temporario(self, comando: str, segundos: int | None = None) -> None:
        self._enviar_sem_falhar(comando)
        self._lcd_repouso_em = db.agora() + timedelta(seconds=segundos or config.TEMPO_MENSAGEM_LCD)

    def _enviar(self, comando: str) -> None:
        self.ponte.enviar(comando)

    def _enviar_sem_falhar(self, comando: str) -> None:
        try:
            self._enviar(comando)
        except ConnectionError:
            pass
