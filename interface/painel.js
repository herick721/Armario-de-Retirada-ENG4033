/* 1. Elementos HTML. Os nomes à direita são os ids escritos em painel.html. */
const areaPortas = document.getElementById("portas");
const corpoPedidos = document.getElementById("pedidos");
const listaEventos = document.getElementById("eventos");
const areaControles = document.getElementById("controles-simulacao");
const mensagem = document.getElementById("mensagem");
const sincronizacao = document.getElementById("sincronizacao");
const botaoReiniciar = document.getElementById("reiniciar");
const botaoTeclado = document.getElementById("destravar-teclado");
const bancada = document.querySelector(".simulador");
let ultimaVersao = "";
let atualizando = false;
let executandoAcao = false;
// Só para as animações: o que mudou desde a última tela ganha um destaque rápido
let primeiraTela = true;
const resumoAnterior = new Map(); // "porta-1" / "pedido-abc" -> situação desenhada antes
const eventosVistos = new Set();

function mudouDesdeAntes(chave, situacao) {
  const antes = resumoAnterior.get(chave);
  resumoAnterior.set(chave, situacao);
  return !primeiraTela && antes !== undefined && antes !== situacao;
}

/* 2. Pontos de integração com o backend (rotas em docs/contratos.md).
 * A senha do lojista é pedida pelo navegador ao abrir /painel e reenviada sozinha.
 */
async function chamarApi(metodo, rota, corpo) {
  const opcoes = { method: metodo, headers: {} };
  if (corpo !== undefined) {
    opcoes.headers["Content-Type"] = "application/json";
    opcoes.body = JSON.stringify(corpo);
  }
  const resposta = await fetch(rota, opcoes);
  const dados = await resposta.json().catch(function () { return {}; });
  if (!resposta.ok) {
    throw new Error(dados.detail || "Erro " + resposta.status);
  }
  return dados;
}

async function consultarDados() {
  return chamarApi("GET", "/api/painel");
}

async function solicitarDeposito(pedidoId) {
  await chamarApi("POST", "/api/pedidos/" + encodeURIComponent(pedidoId) + "/depositar");
  return "Porta destravada. Coloque o pedido e feche a porta.";
}

async function solicitarRecolhimento(pedidoId) {
  await chamarApi("POST", "/api/pedidos/" + encodeURIComponent(pedidoId) + "/recolher");
  return "Porta destravada. Retire o pedido vencido e feche a porta.";
}

async function solicitarCancelamento(pedidoId) {
  await chamarApi("POST", "/api/pedidos/" + encodeURIComponent(pedidoId) + "/cancelar");
  return "Pedido cancelado. Estorno simulado.";
}

/* Bancada: só existe com o backend em modo --fake. Faz o papel do Arduino.
   A chave da porta só dá um clique quando a porta fecha: é o único sinal de porta. */
async function simularFechamento(portaId) {
  const linha = "DOOR " + portaId + " CLOSED";
  await chamarApi("POST", "/api/demo/linha", { linha: linha });
  return "Sensor simulado: " + linha;
}

async function simularCodigoValido(portaId) {
  await chamarApi("POST", "/api/demo/portas/" + portaId + "/retirar");
  return "Código aceito. Porta " + portaId + " destravada para o cliente.";
}

async function simularExpiracao(portaId) {
  await chamarApi("POST", "/api/demo/portas/" + portaId + "/expirar");
  return "Prazo do pedido da porta " + portaId + " encerrado.";
}

async function reiniciarSimulacao() {
  await chamarApi("POST", "/api/demo/reiniciar");
  return "Demonstração reiniciada.";
}

async function destravarTeclado() {
  await chamarApi("POST", "/api/teclado/destravar");
  return "Teclado liberado.";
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
    return "Porta liberada para " + porta.operacao.tipo.toLowerCase() + ". Abra e depois feche para concluir.";
  }
  if (porta.estado === "LIVRE") {
    return "Disponível. A próxima compra ou o primeiro da fila fica com esta porta.";
  }
  if (porta.estado === "RESERVADA") {
    return "Reservada para o pedido indicado. Já no armário, clique em Depositar.";
  }
  return "Contém o pedido indicado. Consulte a situação na tabela de pedidos.";
}

function desenharPortas(portas) {
  areaPortas.replaceChildren();
  portas.forEach(function (porta) {
    let classe = "porta";
    let ocupacao = "Livre";
    let cor = "etiqueta";
    if (porta.estado === "OCUPADA" || porta.estado === "RESERVADA") {
      classe += " ocupada";
      ocupacao = porta.estado === "OCUPADA" ? "Ocupada" : "Reservada";
      cor += " roxa";
    }
    if (porta.operacao !== null) {
      classe += " operando";
      ocupacao = "Em operação";
      cor = "etiqueta amarela";
    }
    const situacao = porta.estado + "|" + (porta.operacao ? porta.operacao.tipo : "") + "|" + porta.pedido_id;
    if (mudouDesdeAntes("porta-" + porta.id, situacao)) {
      classe += " mudou";
    }
    const cartao = criarTexto("article", "", classe);
    const topo = criarTexto("div", "", "topo-porta");
    topo.append(criarTexto("h3", "Porta " + porta.id), criarTexto("span", ocupacao, cor));
    cartao.append(topo);
    let situacaoTrava = "Trancada";
    if (porta.operacao !== null) {
      situacaoTrava = "Destravada";
    }
    adicionarCaracteristica(cartao, "Trava", situacaoTrava);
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
    NA_FILA: "Na fila",
    RESERVADO: "Aguardando depósito",
    DEPOSITANDO: "Depositando",
    PRONTO: "Pronto para retirada",
    RETIRANDO: "Cliente retirando",
    RETIRADO: "Retirado",
    EXPIRADO: "Expirado",
    RECOLHENDO: "Recolhendo",
    DEVOLVIDO: "Recolhido pelo lojista",
    CANCELADO: "Cancelado",
  };
  pedidos.forEach(function (pedido) {
    const linha = document.createElement("tr");
    linha.dataset.pedido = pedido.id;
    linha.append(criarTexto("td", "#" + pedido.id), criarTexto("td", pedido.produto));
    const portaEmOperacao = portas.find(function (porta) {
      return porta.operacao !== null && porta.operacao.pedido_id === pedido.id;
    });
    let textoStatus = nomesStatus[pedido.status] || pedido.status;
    if (pedido.posicao_fila !== null) {
      textoStatus += " (" + pedido.posicao_fila + "º)";
    }
    if (pedido.deposito_atrasado) {
      textoStatus += " · atrasado";
    }
    let textoPorta = "—";
    if (pedido.porta_id !== null) {
      textoPorta = String(pedido.porta_id);
    }
    if (portaEmOperacao) {
      textoStatus = portaEmOperacao.operacao.tipo.toLowerCase() + " em andamento";
      textoPorta = String(portaEmOperacao.id);
    }
    linha.append(criarTexto("td", textoStatus), criarTexto("td", textoPorta));
    if (mudouDesdeAntes("pedido-" + pedido.id, textoStatus)) {
      linha.classList.add("mudou");
    }
    const celulaAcao = document.createElement("td");
    if (portaEmOperacao) {
      celulaAcao.textContent = "Aguarde o fechamento";
    } else if (pedido.status === "RESERVADO") {
      celulaAcao.append(criarBotao("Depositar", "depositar", pedido.id), " ",
        criarBotao("Cancelar", "cancelar", pedido.id));
    } else if (pedido.status === "NA_FILA") {
      celulaAcao.append(criarBotao("Cancelar", "cancelar", pedido.id));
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
    if (evento.nivel === "alerta") {
      classe += " alerta";
    }
    const chave = evento.quando + "|" + evento.detalhe;
    if (!primeiraTela && !eventosVistos.has(chave)) {
      classe += " novo";
    }
    eventosVistos.add(chave);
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
    if (pedido && pedido.status === "PRONTO" && porta.operacao === null) {
      podeTestarPedido = true;
    }
    botoes.append(
      // trancada, o clique não chega ao backend (o firmware ignora)
      criarBotao("Fechar " + porta.id, "fechar", porta.id, porta.operacao === null),
      criarBotao("Código válido " + porta.id, "retirar", porta.id, !podeTestarPedido),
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
    // o contador de bloqueio muda a cada segundo: fora da comparação para não redesenhar à toa
    const versao = JSON.stringify([dados.portas, dados.pedidos, dados.eventos, dados.demo,
      dados.teclado_bloqueado_por > 0]);
    if (versao !== ultimaVersao) {
      // Guarda o foco de um botão antes de substituir os elementos da tela.
      const ativo = document.activeElement;
      const acaoAtiva = ativo.dataset.acao;
      const idAtivo = ativo.dataset.id;
      desenharPortas(dados.portas);
      desenharPedidos(dados.pedidos, dados.portas);
      desenharEventos(dados.eventos);
      desenharControles(dados.portas, dados.pedidos);
      bancada.hidden = !dados.demo;
      botaoReiniciar.hidden = !dados.demo;
      botaoTeclado.hidden = dados.teclado_bloqueado_por === 0;
      ultimaVersao = versao;
      primeiraTela = false;
      if (acaoAtiva) {
        const substituto = document.querySelector('[data-acao="' + acaoAtiva + '"][data-id="' + idAtivo + '"]');
        if (substituto && !substituto.disabled) {
          substituto.focus();
        }
      }
    }
    sincronizacao.textContent = "Atualizado · " + new Date().toLocaleTimeString("pt-BR");
  } catch (erro) {
    mostrarMensagem("Falha ao atualizar o painel. " + erro.message, true);
  } finally {
    atualizando = false;
  }
}

function mostrarMensagem(texto, erro = false) {
  const repetida = mensagem.textContent === texto && mensagem.classList.contains("erro") === erro;
  mensagem.textContent = texto;
  mensagem.classList.toggle("erro", erro);
  if (!repetida) {
    // recomeça a animação de entrada (o mesmo erro a cada segundo não fica tremendo)
    mensagem.classList.remove("nova");
    void mensagem.offsetWidth;
    mensagem.classList.add("nova");
  }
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
    } else if (acao === "cancelar") {
      resultado = await solicitarCancelamento(id);
    } else if (acao === "fechar") {
      resultado = await simularFechamento(id);
    } else if (acao === "retirar") {
      resultado = await simularCodigoValido(id);
    } else if (acao === "expirar") {
      resultado = await simularExpiracao(id);
    } else if (acao === "reiniciar") {
      resultado = await reiniciarSimulacao();
    } else if (acao === "teclado") {
      resultado = await destravarTeclado();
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
    // dataset sempre retorna texto: o id do pedido é texto (ex.: a3f9c1d2e4b5) e o da porta, um número.
    executarAcao(botao.dataset.acao, botao.dataset.id);
  }
});

botaoReiniciar.addEventListener("click", function () {
  executarAcao("reiniciar", 0);
});

botaoTeclado.addEventListener("click", function () {
  executarAcao("teclado", 0);
});

// Cabeçalho de vidro fica mais baixo e ganha sombra quando a página rola
window.addEventListener("scroll", function () {
  document.querySelector(".cabecalho").classList.toggle("rolou", window.scrollY > 8);
}, { passive: true });

atualizarPainel();
setInterval(function () {
  if (!executandoAcao) {
    atualizarPainel();
  }
}, 1000);
