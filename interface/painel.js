/* 1. Elementos HTML. Os nomes à direita são os ids escritos em painel.html. */
const areaPortas = document.getElementById("portas");
const corpoPedidos = document.getElementById("pedidos");
const listaEventos = document.getElementById("eventos");
const areaControles = document.getElementById("controles-simulacao");
const mensagem = document.getElementById("mensagem");
const sincronizacao = document.getElementById("sincronizacao");
let ultimaVersao = "";
let atualizando = false;
let executandoAcao = false;

/* 2. Pontos de integração. Hoje chamam o simulador; depois chamam as rotas HTTP.
 * async permite que o restante do painel já use await para esperar uma resposta.
 * O formato de portas/pedidos/eventos deve ser combinado com a Pessoa 2.
 */
async function consultarDados() {
  return obterDadosSimulados();
}

async function solicitarDeposito(pedidoId) {
  return iniciarOperacaoSimulada(pedidoId, "DEPOSITO");
}

async function solicitarRecolhimento(pedidoId) {
  return iniciarOperacaoSimulada(pedidoId, "RECOLHIMENTO");
}

/* 3. Construção da tela. textContent insere texto, sem interpretar HTML dos dados. */
function criarTexto(tag, texto, classe = "") {
  const elemento = document.createElement(tag);
  elemento.textContent = texto;
  elemento.className = classe;
  return elemento;
}

function criarBotao(texto, acao, id, desabilitado = false) {
  const botao = criarTexto("button", texto, "botao leve");
  botao.type = "button";
  // data-acao e data-id ficam no próprio botão para o clique identificar a operação.
  botao.dataset.acao = acao;
  botao.dataset.id = id;
  botao.disabled = desabilitado;
  return botao;
}

function adicionarCaracteristica(cartao, nome, valor) {
  const linha = criarTexto("div", "", "caracteristica");
  linha.append(criarTexto("span", nome), criarTexto("strong", valor));
  cartao.append(linha);
}

function instrucaoPorta(porta) {
  if (porta.operacao !== null) {
    if (porta.operacao.alerta) {
      return "Retirada sem abertura confirmada. Verifique a porta; ela continua ocupada.";
    }
    if (porta.aberta) {
      return "Conclua a colocação ou retirada do produto e feche a porta.";
    }
    return "Porta liberada para " + porta.operacao.tipo.toLowerCase() + ". Abra e depois feche para concluir.";
  }
  if (porta.aberta) {
    return "Feche a porta. Uma porta aberta fica indisponível para novo depósito.";
  }
  if (porta.estado === "LIVRE") {
    return "Disponível. O sistema escolhe esta porta quando houver um depósito.";
  }
  return "Contém o pedido indicado. Consulte a situação na tabela de pedidos.";
}

function desenharPortas(portas) {
  areaPortas.replaceChildren();
  portas.forEach(function (porta) {
    let classe = "porta";
    let ocupacao = "Livre";
    let cor = "etiqueta";
    if (porta.estado === "OCUPADA") {
      classe += " ocupada";
      ocupacao = "Ocupada";
      cor += " roxa";
    }
    if (porta.operacao !== null) {
      classe += " operando";
      ocupacao = "Em operação";
      cor = "etiqueta amarela";
    }
    const cartao = criarTexto("article", "", classe);
    const topo = criarTexto("div", "", "topo-porta");
    topo.append(criarTexto("h3", "Porta " + porta.id), criarTexto("span", ocupacao, cor));
    cartao.append(topo);
    let situacaoFisica = "Fechada";
    if (porta.aberta) {
      situacaoFisica = "Aberta";
    }
    adicionarCaracteristica(cartao, "Sensor", situacaoFisica);
    let pedidoId = porta.pedido_id;
    if (porta.operacao !== null) {
      pedidoId = porta.operacao.pedido_id;
    }
    let pedidoTexto = "Nenhum";
    if (pedidoId !== null) {
      pedidoTexto = "#" + pedidoId;
    }
    adicionarCaracteristica(cartao, "Pedido", pedidoTexto);
    cartao.append(criarTexto("p", instrucaoPorta(porta), "instrucao-porta"));
    areaPortas.append(cartao);
  });
}

function desenharPedidos(pedidos, portas) {
  corpoPedidos.replaceChildren();
  const nomesStatus = {
    PAGO: "Aguardando depósito",
    DEPOSITADO: "Pronto para retirada",
    EXPIRADO: "Expirado",
    RETIRADO: "Retirado",
    DEVOLVIDO: "Recolhido pelo lojista",
  };
  pedidos.forEach(function (pedido) {
    const linha = document.createElement("tr");
    linha.dataset.pedido = pedido.id;
    linha.append(criarTexto("td", "#" + pedido.id), criarTexto("td", pedido.produto));
    const portaEmOperacao = portas.find(function (porta) {
      return porta.operacao !== null && porta.operacao.pedido_id === pedido.id;
    });
    let textoStatus = nomesStatus[pedido.status];
    let textoPorta = "—";
    if (pedido.porta_id !== null) {
      textoPorta = String(pedido.porta_id);
    }
    if (portaEmOperacao) {
      textoStatus = portaEmOperacao.operacao.tipo.toLowerCase() + " em andamento";
      textoPorta = String(portaEmOperacao.id);
    }
    linha.append(criarTexto("td", textoStatus), criarTexto("td", textoPorta));
    const celulaAcao = document.createElement("td");
    if (portaEmOperacao) {
      celulaAcao.textContent = "Aguarde o fechamento";
    } else if (pedido.status === "PAGO") {
      celulaAcao.append(criarBotao("Depositar", "depositar", pedido.id));
    } else if (pedido.status === "EXPIRADO") {
      celulaAcao.append(criarBotao("Recolher", "recolher", pedido.id));
    } else {
      celulaAcao.textContent = "—";
    }
    linha.append(celulaAcao);
    corpoPedidos.append(linha);
  });
}

function desenharEventos(eventos) {
  listaEventos.replaceChildren();
  // slice limita apenas a exibição aos 12 mais recentes; a base continua com o histórico.
  eventos.slice(0, 12).forEach(function (evento) {
    let classe = "evento";
    if (evento.tipo === "ALERTA") {
      classe += " alerta";
    }
    const item = criarTexto("li", "", classe);
    const data = new Date(evento.quando);
    const horario = criarTexto("time", data.toLocaleTimeString("pt-BR"));
    horario.dateTime = evento.quando;
    item.append(horario, criarTexto("p", evento.detalhe));
    listaEventos.append(item);
  });
}

function desenharControles(portas, pedidos) {
  areaControles.replaceChildren();
  portas.forEach(function (porta) {
    const caixa = criarTexto("div", "", "controle-porta");
    caixa.append(criarTexto("h3", "Simular porta " + porta.id));
    const botoes = criarTexto("div", "", "botoes-simulacao");
    const pedido = pedidos.find(function (item) {
      return item.id === porta.pedido_id;
    });
    let podeTestarPedido = false;
    if (pedido && pedido.status === "DEPOSITADO" && porta.operacao === null) {
      podeTestarPedido = true;
    }
    botoes.append(
      criarBotao("Abrir " + porta.id, "abrir", porta.id, porta.aberta),
      criarBotao("Fechar " + porta.id, "fechar", porta.id, !porta.aberta),
      criarBotao("Código válido " + porta.id, "retirar", porta.id, !podeTestarPedido || porta.aberta),
      criarBotao("Expirar " + porta.id, "expirar", porta.id, !podeTestarPedido)
    );
    caixa.append(botoes);
    areaControles.append(caixa);
  });
}

/* 4. Consultar e redesenhar. A tela só é reconstruída quando os dados mudam. */
async function atualizarPainel() {
  if (atualizando) {
    return;
  }
  atualizando = true;
  try {
    const dados = await consultarDados();
    const versao = JSON.stringify(dados);
    if (versao !== ultimaVersao) {
      // Guarda o foco de um botão antes de substituir os elementos da tela.
      const ativo = document.activeElement;
      const acaoAtiva = ativo.dataset.acao;
      const idAtivo = ativo.dataset.id;
      desenharPortas(dados.portas);
      desenharPedidos(dados.pedidos, dados.portas);
      desenharEventos(dados.eventos);
      desenharControles(dados.portas, dados.pedidos);
      ultimaVersao = versao;
      if (acaoAtiva) {
        const substituto = document.querySelector('[data-acao="' + acaoAtiva + '"][data-id="' + idAtivo + '"]');
        if (substituto && !substituto.disabled) {
          substituto.focus();
        }
      }
    }
    sincronizacao.textContent = "Consulta local · " + new Date().toLocaleTimeString("pt-BR");
  } catch (erro) {
    mostrarMensagem("Falha ao atualizar o painel. " + erro.message, true);
  } finally {
    atualizando = false;
  }
}

function mostrarMensagem(texto, erro = false) {
  mensagem.textContent = texto;
  mensagem.classList.toggle("erro", erro);
}

/* 5. Cliques. O mesmo ouvinte atende também aos botões criados depois pelo JS. */
async function executarAcao(acao, id) {
  if (executandoAcao) {
    return;
  }
  executandoAcao = true;
  try {
    let resultado;
    if (acao === "depositar") {
      resultado = await solicitarDeposito(id);
    } else if (acao === "recolher") {
      resultado = await solicitarRecolhimento(id);
    } else if (acao === "abrir") {
      resultado = simularSensor(id, true);
    } else if (acao === "fechar") {
      resultado = simularSensor(id, false);
    } else if (acao === "retirar") {
      resultado = simularCodigoValido(id);
    } else if (acao === "expirar") {
      resultado = simularExpiracao(id);
    } else if (acao === "reiniciar") {
      resultado = reiniciarSimulacao();
    } else {
      throw new Error("Ação desconhecida.");
    }
    mostrarMensagem(resultado);
  } catch (erro) {
    mostrarMensagem(erro.message, true);
  } finally {
    await atualizarPainel();
    executandoAcao = false;
  }
}

document.addEventListener("click", function (evento) {
  const botao = evento.target.closest("button[data-acao]");
  if (botao && !botao.disabled) {
    // dataset sempre retorna texto. Number converte o id para o número usado na base fictícia.
    executarAcao(botao.dataset.acao, Number(botao.dataset.id));
  }
});

document.getElementById("reiniciar").addEventListener("click", function () {
  executarAcao("reiniciar", 0);
});

atualizarPainel();
setInterval(function () {
  if (!executandoAcao) {
    atualizarPainel();
  }
}, 1000);
