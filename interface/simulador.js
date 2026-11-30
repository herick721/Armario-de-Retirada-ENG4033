/*
 * Este arquivo faz o papel de um backend + Arduino fictícios.
 * As regras ficam aqui para os botões da interface apenas solicitarem ações.
 * Na integração real, o Python e o firmware assumem essas responsabilidades.
 */
let dadosSimulados;

// Cria uma situação conhecida para repetir os testes em aula.
function reiniciarSimulacao() {
  dadosSimulados = {
    portas: [
      { id: 1, estado: "LIVRE", aberta: false, pedido_id: null, operacao: null },
      { id: 2, estado: "OCUPADA", aberta: false, pedido_id: 102, operacao: null },
    ],
    pedidos: [
      { id: 101, produto: "Caneca Stitch", status: "PAGO", porta_id: null, expira_em: null },
      { id: 102, produto: "Caderno salsicha", status: "EXPIRADO", porta_id: 2, expira_em: new Date(Date.now() - 60000).toISOString() },
      { id: 103, produto: "Garrafa térmica floral", status: "PAGO", porta_id: null, expira_em: null },
    ],
    eventos: [],
  };
  registrarEvento("INICIO", "Demonstração iniciada. Porta 1 livre; pedido #102 expirado na porta 2.");
  return "Demonstração reiniciada.";
}

function registrarEvento(tipo, detalhe, portaId = null, pedidoId = null) {
  dadosSimulados.eventos.unshift({
    quando: new Date().toISOString(),
    tipo: tipo,
    porta_id: portaId,
    pedido_id: pedidoId,
    detalhe: detalhe,
  });
}

// As três consultas equivalem às futuras rotas GET /portas, /pedidos e /eventos.
function obterDadosSimulados() {
  atualizarPrazosSimulados();
  // Devolve uma cópia: a interface recebe dados e não altera esta base por acidente.
  return structuredClone(dadosSimulados);
}

function buscarPedido(id) {
  return dadosSimulados.pedidos.find(function (pedido) {
    return pedido.id === id;
  });
}

function buscarPorta(id) {
  return dadosSimulados.portas.find(function (porta) {
    return porta.id === id;
  });
}

// Uma porta só pode participar de uma operação por vez.
function iniciarOperacaoSimulada(pedidoId, tipo) {
  atualizarPrazosSimulados();
  const pedido = buscarPedido(pedidoId);
  let porta;
  if (!pedido) {
    throw new Error("Pedido não encontrado.");
  }
  if (dadosSimulados.portas.some(function (item) {
    return item.operacao !== null && item.operacao.pedido_id === pedidoId;
  })) {
    throw new Error("Esse pedido já tem uma operação em andamento.");
  }
  if (tipo === "DEPOSITO") {
    if (pedido.status !== "PAGO") {
      throw new Error("O depósito exige um pedido pago e aguardando depósito.");
    }
    porta = dadosSimulados.portas.find(function (item) {
      return item.estado === "LIVRE" && !item.aberta && item.operacao === null;
    });
    if (!porta) {
      throw new Error("Sem porta disponível. Recolha o pedido expirado ou conclua a retirada de outro pedido.");
    }
    pedido.porta_id = porta.id;
  } else {
    if (tipo !== "RECOLHIMENTO" || pedido.status !== "EXPIRADO") {
      throw new Error("O recolhimento exige um pedido expirado.");
    }
    porta = dadosSimulados.portas.find(function (item) {
      return item.pedido_id === pedidoId;
    });
    if (!porta || porta.aberta || porta.operacao !== null) {
      throw new Error("A porta do pedido está indisponível para iniciar o recolhimento.");
    }
  }
  porta.operacao = {
    tipo: tipo,
    pedido_id: pedidoId,
    abriu: false,
    inicio: Date.now(),
    alerta: false,
  };
  registrarEvento("AUTORIZACAO", tipo + " do pedido #" + pedidoId + ": UNLOCK " + porta.id + " (simulado).", porta.id, pedidoId);
  return "Porta " + porta.id + " liberada. Use Abrir e depois Fechar na bancada de simulação.";
}

// Representa a aceitação do código no teclado. O código real não é mostrado ao lojista.
function simularCodigoValido(portaId) {
  atualizarPrazosSimulados();
  const porta = buscarPorta(portaId);
  const pedido = buscarPedido(porta.pedido_id);
  if (!pedido || pedido.status !== "DEPOSITADO" || porta.aberta || porta.operacao !== null) {
    throw new Error("A retirada exige um pedido depositado, dentro do prazo e com a porta fechada.");
  }
  // O documento consome o código ao autorizar. A porta só fica livre após abrir e fechar.
  pedido.status = "RETIRADO";
  porta.operacao = { tipo: "RETIRADA", pedido_id: pedido.id, abriu: false, inicio: Date.now(), alerta: false };
  registrarEvento("CODIGO_ACEITO", "Código válido aceito para o pedido #" + pedido.id + ". Porta " + porta.id + " liberada.", porta.id, pedido.id);
  return "Retirada autorizada. Simule abrir, retirar o produto e fechar a porta " + porta.id + ".";
}

// Representa DOOR n OPEN ou DOOR n CLOSED recebido do Arduino.
function simularSensor(portaId, abrir) {
  atualizarPrazosSimulados();
  const porta = buscarPorta(portaId);
  if (porta.aberta === abrir) {
    throw new Error("A porta já está nesse estado.");
  }
  porta.aberta = abrir;
  registrarEvento("SENSOR", "DOOR " + portaId + (abrir ? " OPEN" : " CLOSED"), portaId, porta.pedido_id);
  if (abrir) {
    porta.aberta_desde = Date.now();
    porta.alerta_aberta = false;
    if (porta.operacao !== null) {
      porta.operacao.abriu = true;
    } else {
      registrarEvento("ALERTA", "Porta " + portaId + " abriu sem autorização recente (violação simulada).", portaId, porta.pedido_id);
    }
  } else {
    // Fechar sem ter aberto na operação não confirma depósito/recolhimento.
    if (porta.operacao !== null && porta.operacao.abriu) {
      concluirOperacaoSimulada(porta);
    }
  }
  return "Sensor da porta " + portaId + " atualizado para " + (abrir ? "aberta." : "fechada e travada.");
}

function concluirOperacaoSimulada(porta) {
  const operacao = porta.operacao;
  const pedido = buscarPedido(operacao.pedido_id);
  if (operacao.tipo === "DEPOSITO") {
    pedido.status = "DEPOSITADO";
    pedido.expira_em = new Date(Date.now() + 48 * 60 * 60 * 1000).toISOString();
    porta.estado = "OCUPADA";
    porta.pedido_id = pedido.id;
    registrarEvento("DEPOSITO", "Pedido #" + pedido.id + " depositado na porta " + porta.id + ". Prazo de 48 horas iniciado.", porta.id, pedido.id);
  } else {
    if (operacao.tipo === "RECOLHIMENTO") {
      pedido.status = "DEVOLVIDO";
    }
    porta.estado = "LIVRE";
    porta.pedido_id = null;
    registrarEvento("CONCLUSAO", "Pedido #" + pedido.id + ": " + pedido.status + ". Porta " + porta.id + " livre após fechamento.", porta.id, pedido.id);
  }
  porta.operacao = null;
}

function simularExpiracao(portaId) {
  atualizarPrazosSimulados();
  const porta = buscarPorta(portaId);
  const pedido = buscarPedido(porta.pedido_id);
  if (!pedido || pedido.status !== "DEPOSITADO" || porta.operacao !== null) {
    throw new Error("Escolha uma porta com pedido depositado e sem operação em andamento.");
  }
  pedido.expira_em = new Date(Date.now() - 1).toISOString();
  atualizarPrazosSimulados();
  return "Prazo do pedido #" + pedido.id + " antecipado. Agora o lojista pode recolhê-lo.";
}

// É chamada nas consultas e ações. Os tempos são de demonstração, no próprio navegador.
function atualizarPrazosSimulados() {
  dadosSimulados.portas.forEach(function (porta) {
    const operacao = porta.operacao;
    if (operacao !== null && !operacao.abriu && Date.now() - operacao.inicio >= 15000) {
      if (operacao.tipo === "RETIRADA") {
        // Código consumido + ausência de abertura exige verificação. O compartimento segue ocupado.
        if (!operacao.alerta) {
          operacao.alerta = true;
          registrarEvento("ALERTA", "Retirada autorizada sem abertura na porta " + porta.id + ". Porta retravada; verificar fisicamente.", porta.id, operacao.pedido_id);
        }
      } else {
        if (operacao.tipo === "DEPOSITO") {
          buscarPedido(operacao.pedido_id).porta_id = null;
        }
        registrarEvento("ALERTA", "Operação cancelada na porta " + porta.id + ": ninguém abriu em 15 segundos. Porta retravada.", porta.id, operacao.pedido_id);
        porta.operacao = null;
      }
    }
    if (porta.aberta && !porta.alerta_aberta && Date.now() - porta.aberta_desde >= 60000) {
      porta.alerta_aberta = true;
      registrarEvento("ALERTA", "Porta " + porta.id + " aberta por mais de 60 segundos.", porta.id, porta.pedido_id);
    }
  });
  dadosSimulados.pedidos.forEach(function (pedido) {
    if (pedido.status === "DEPOSITADO" && Date.now() >= new Date(pedido.expira_em).getTime()) {
      pedido.status = "EXPIRADO";
      registrarEvento("ALERTA", "Pedido #" + pedido.id + " expirou. O produto continua na porta " + pedido.porta_id + ".", pedido.porta_id, pedido.id);
    }
  });
}

reiniciarSimulacao();
