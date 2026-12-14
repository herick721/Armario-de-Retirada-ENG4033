// Loja do cliente: conta, compra e acompanhamento dos pedidos.
// Fala com a API do backend (rotas em docs/contratos.md). A sessão fica num
// cookie HttpOnly que o navegador manda sozinho; este arquivo nunca vê o token.

// Catálogo só para mostrar nome e preço. O preço que vale é o do backend.
const produtos = {
  caneca: { nome: "Caneca Stitch", preco: 39.90 },
  caderno: { nome: "Caderno salsicha - mini", preco: 44.90 },
  garrafa: { nome: "Garrafa térmica colorida", preco: 89.90 },
};

// Status do pedido (máquina de estados do backend) -> texto para o cliente
const textosStatus = {
  NA_FILA: ["Na fila · posição {fila}", "Avisaremos quando uma porta estiver disponível."],
  RESERVADO: ["Porta {porta} reservada", "Aguarde o aviso de retirada."],
  DEPOSITANDO: ["Chegando na porta {porta}", "Aguarde a conclusão do depósito."],
  PRONTO: ["Pronto na porta {porta}", "Retire até {prazo}. No armário, digite o código e aperte #."],
  RETIRANDO: ["Porta {porta} destravada", "Abra a porta e retire seu pedido."],
  RETIRADO: ["Retirado", "Pedido retirado. Obrigado!"],
  EXPIRADO: ["Prazo vencido", "Código inválido. Aguarde o contato da loja."],
  RECOLHENDO: ["Prazo vencido", "A loja está recolhendo o pedido."],
  DEVOLVIDO: ["Recolhido pela loja", "Fale com a loja para combinar a retirada."],
  CANCELADO: ["Cancelado", "Pedido cancelado e pagamento estornado (simulado)."],
};

let produtoSelecionado = null;
let idProdutoSelecionado = null;
let criandoConta = false;
let temporizador = null;
const codigosVistos = {}; // pedido -> último código gerado nesta aba (some ao recarregar)
// Só para as animações: o que já apareceu na tela não anima de novo a cada atualização
const pedidosDesenhados = new Set();
const codigosAnimados = {};
let paginaAtual = "loja";
let avisosConhecidos = null; // quantos avisos o cliente já viu (null = ainda não carregou)
let totalAvisos = 0;

const el = function (id) { return document.getElementById(id); };
const botoesProdutos = document.querySelectorAll(".botao-produto");

function formatarPreco(preco) {
  return preco.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

function formatarData(iso) {
  return new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function textoDoStatus(pedido) {
  const [titulo, texto] = textosStatus[pedido.status] || [pedido.status, ""];
  const trocar = function (frase) {
    return frase.replaceAll("{porta}", pedido.porta_id)
      .replace("{fila}", pedido.posicao_fila)
      .replace("{prazo}", pedido.expira_em ? formatarData(pedido.expira_em) : "");
  };
  return [trocar(titulo), trocar(texto)];
}

async function chamarApi(metodo, rota, corpo) {
  const opcoes = { method: metodo, headers: {} };
  if (corpo !== undefined) {
    opcoes.headers["Content-Type"] = "application/json";
    opcoes.body = JSON.stringify(corpo);
  }
  const resposta = await fetch(rota, opcoes);
  const dados = await resposta.json().catch(function () { return {}; });
  if (!resposta.ok) {
    const erro = new Error(typeof dados.detail === "string" ? dados.detail : "Erro " + resposta.status);
    erro.status = resposta.status;
    throw erro;
  }
  return dados;
}

// ---------- conta ----------

function mostrarLogado(cliente) {
  el("saudacao").textContent = "Olá, " + cliente.nome;
  el("area-conta").hidden = false;
  el("formulario-conta").hidden = true;
  el("formulario-pagamento").hidden = !el("confirmacao").hidden;
  el("navegacao").hidden = false;
  mostrarPagina("loja");
  atualizarPedidos();
}

function mostrarDeslogado() {
  clearTimeout(temporizador);
  el("area-conta").hidden = true;
  el("formulario-conta").hidden = false;
  el("formulario-pagamento").hidden = true;
  el("confirmacao").hidden = true;
  el("navegacao").hidden = true;
  mostrarPagina("loja");
  Object.keys(codigosVistos).forEach(function (id) { delete codigosVistos[id]; });
  Object.keys(codigosAnimados).forEach(function (id) { delete codigosAnimados[id]; });
  pedidosDesenhados.clear();
  avisosConhecidos = null;
  el("contador-avisos").hidden = true;
  ultimaVersao = "";
  el("lista-pedidos").replaceChildren();
  el("lista-avisos").replaceChildren();
}

function alternarModo() {
  criandoConta = !criandoConta;
  el("campo-nome").hidden = !criandoConta;
  el("conta-nome").required = criandoConta;
  el("conta-senha").autocomplete = criandoConta ? "new-password" : "current-password";
  el("botao-conta").textContent = criandoConta ? "Criar conta" : "Entrar";
  el("titulo-conta").textContent = criandoConta
    ? "Crie sua conta para comprar e acompanhar seus pedidos."
    : "Entre na sua conta para comprar e acompanhar seus pedidos.";
  el("texto-trocar").textContent = criandoConta ? "Já tem conta?" : "Ainda não tem conta?";
  el("trocar-modo").textContent = criandoConta ? "Entrar" : "Criar conta";
  el("erro-conta").hidden = true;
}

async function enviarConta(evento) {
  evento.preventDefault();
  el("erro-conta").hidden = true;
  el("botao-conta").disabled = true;
  const corpo = { email: el("conta-email").value, senha: el("conta-senha").value };
  try {
    let cliente;
    if (criandoConta) {
      corpo.nome = el("conta-nome").value;
      cliente = await chamarApi("POST", "/api/contas", corpo);
    } else {
      cliente = await chamarApi("POST", "/api/login", corpo);
    }
    el("conta-senha").value = "";
    mostrarLogado(cliente);
  } catch (erro) {
    el("erro-conta").textContent = erro.status === 422 ? "Confira os dados digitados." : erro.message;
    el("erro-conta").hidden = false;
  } finally {
    el("botao-conta").disabled = false;
  }
}

async function sair() {
  await chamarApi("POST", "/api/logout").catch(function () {});
  reiniciarCompra();
  mostrarDeslogado();
}

// ---------- compra ----------

function selecionarProduto(idProduto) {
  idProdutoSelecionado = idProduto;
  produtoSelecionado = produtos[idProduto];
  el("nome-escolhido").textContent = produtoSelecionado.nome;
  el("preco-escolhido").textContent = formatarPreco(produtoSelecionado.preco);
  el("botao-pagar").disabled = false;
  reanimar(document.querySelector(".linha-resumo"), "trocou");
  botoesProdutos.forEach(function (botao) {
    const escolhido = botao.dataset.produto === idProduto;
    el("cartao-" + botao.dataset.produto).classList.toggle("selecionado", escolhido);
    botao.setAttribute("aria-pressed", String(escolhido));
    botao.textContent = escolhido ? "Selecionado" : "Escolher";
  });
}

async function confirmarPagamento(evento) {
  evento.preventDefault();
  if (idProdutoSelecionado === null) {
    return;
  }
  el("botao-pagar").disabled = true;
  el("erro-pagamento").hidden = true;
  let pedido;
  try {
    pedido = await chamarApi("POST", "/api/pedidos", { produto_id: idProdutoSelecionado });
  } catch (erro) {
    if (erro.status === 401) {
      mostrarDeslogado();
      return;
    }
    el("erro-pagamento").textContent = "Não foi possível falar com o servidor. Tente de novo.";
    el("erro-pagamento").hidden = false;
    el("botao-pagar").disabled = false;
    return;
  }
  el("resumo-confirmado").textContent = pedido.produto + " · " + formatarPreco(pedido.preco);
  if (pedido.codigo) {
    codigosVistos[pedido.id] = pedido.codigo; // porta livre: o código já veio na compra
  }
  el("formulario-pagamento").hidden = true;
  el("confirmacao").hidden = false;
  botoesProdutos.forEach(function (botao) { botao.disabled = true; });
  atualizarPedidos();
  el("nova-compra").focus();
}

function reiniciarCompra() {
  produtoSelecionado = null;
  idProdutoSelecionado = null;
  el("nome-escolhido").textContent = "Escolha um produto";
  el("preco-escolhido").textContent = "—";
  el("resumo-confirmado").textContent = "";
  el("confirmacao").hidden = true;
  el("formulario-pagamento").hidden = el("area-conta").hidden;
  el("botao-pagar").disabled = true;
  botoesProdutos.forEach(function (botao) {
    botao.disabled = false;
    botao.textContent = "Escolher";
    botao.setAttribute("aria-pressed", "false");
    el("cartao-" + botao.dataset.produto).classList.remove("selecionado");
  });
}

// ---------- meus pedidos ----------

function desenharPedidos(pedidos) {
  const lista = el("lista-pedidos");
  lista.replaceChildren();
  if (pedidos.length === 0) {
    const vazio = document.createElement("li");
    vazio.className = "ajuda";
    vazio.textContent = "Você ainda não fez pedidos.";
    lista.append(vazio);
  }
  pedidos.forEach(function (pedido) {
    const item = document.createElement("li");
    if (!pedidosDesenhados.has(pedido.id)) {
      item.className = "entrando"; // pedido novo na lista: entra deslizando
      pedidosDesenhados.add(pedido.id);
    }
    const [titulo, texto] = textoDoStatus(pedido);
    const nome = document.createElement("strong");
    nome.textContent = pedido.produto;
    const situacao = document.createElement("p");
    situacao.className = "status-pedido";
    situacao.dataset.status = pedido.status;
    situacao.textContent = titulo;
    item.append(nome, situacao);
    if (!["RETIRADO", "CANCELADO"].includes(pedido.status)) {
      const detalhe = document.createElement("p");
      detalhe.className = "ajuda";
      detalhe.textContent = texto;
      item.append(detalhe);
    }
    if (pedido.pode_gerar_codigo) {
      if (codigosVistos[pedido.id]) {
        const codigo = document.createElement("p");
        codigo.className = "codigo";
        codigo.textContent = codigosVistos[pedido.id];
        if (codigosAnimados[pedido.id] !== codigosVistos[pedido.id]) {
          codigo.classList.add("revelando"); // código novo: sai do desfoque
          codigosAnimados[pedido.id] = codigosVistos[pedido.id];
        }
        item.append(codigo);
      }
      const botao = document.createElement("button");
      botao.type = "button";
      botao.className = "secundario";
      botao.dataset.pedido = pedido.id;
      botao.textContent = codigosVistos[pedido.id] ? "Gerar outro código" : "Ver código de retirada";
      item.append(botao);
    }
    lista.append(item);
  });
}

function desenharAvisos(avisos) {
  const lista = el("lista-avisos");
  lista.replaceChildren();
  if (avisos.length === 0) {
    const vazio = document.createElement("li");
    vazio.textContent = "Nenhum aviso por enquanto.";
    lista.append(vazio);
  }
  avisos.forEach(function (aviso) {
    const item = document.createElement("li");
    const titulo = document.createElement("strong");
    titulo.textContent = aviso.assunto;
    const texto = document.createElement("p");
    texto.className = "texto-aviso";
    texto.textContent = aviso.texto;
    const data = document.createElement("time");
    data.className = "data-aviso";
    data.dateTime = aviso.quando;
    data.textContent = formatarData(aviso.quando);
    item.append(data, titulo, texto);
    lista.append(item);
  });
  atualizarContadorAvisos(avisos.length);
}

// Selo no sino com os avisos que chegaram desde a última visita à página de avisos
function atualizarContadorAvisos(total) {
  const chegouAviso = avisosConhecidos !== null && total > totalAvisos;
  totalAvisos = total;
  if (avisosConhecidos === null || paginaAtual === "avisos") {
    avisosConhecidos = total;
  }
  const novos = total - avisosConhecidos;
  const contador = el("contador-avisos");
  contador.hidden = novos <= 0;
  contador.textContent = novos > 9 ? "9+" : String(novos);
  el("nav-avisos").setAttribute("aria-label", novos > 0 ? "Avisos, " + novos + (novos === 1 ? " novo" : " novos") : "Avisos");
  if (chegouAviso && paginaAtual !== "avisos") {
    reanimar(el("nav-avisos"), "tocando");
  }
}

// Recomeça uma animação de CSS mesmo que a classe já esteja no elemento
function reanimar(elemento, classe) {
  elemento.classList.remove(classe);
  void elemento.offsetWidth;
  elemento.classList.add(classe);
}

let ultimaVersao = "";

// Consulta a cada 3 s: a fila andou? o pedido ficou pronto?
async function atualizarPedidos() {
  clearTimeout(temporizador);
  try {
    const [pedidos, avisos] = await Promise.all([
      chamarApi("GET", "/api/meus-pedidos"),
      chamarApi("GET", "/api/avisos"),
    ]);
    const versao = JSON.stringify([pedidos, avisos, codigosVistos]);
    if (versao !== ultimaVersao) {
      desenharPedidos(pedidos);
      desenharAvisos(avisos);
      ultimaVersao = versao;
    }
  } catch (erro) {
    if (erro.status === 401) {
      mostrarDeslogado();
      return;
    }
    // servidor fora do ar por um instante: tenta de novo
  }
  temporizador = setTimeout(atualizarPedidos, 3000);
}

async function gerarCodigo(pedidoId) {
  try {
    const resposta = await chamarApi("POST", "/api/pedidos/" + encodeURIComponent(pedidoId) + "/codigo");
    codigosVistos[pedidoId] = resposta.codigo;
  } catch (erro) {
    // o pedido mudou de status (ex.: acabou de ser retirado): a lista atualizada mostra a situação
  }
  atualizarPedidos();
}

// ---------- navegação ----------
function mostrarPagina(pagina) {
  const trocou = pagina !== paginaAtual;
  paginaAtual = pagina;
  if (pagina === "avisos") {
    atualizarContadorAvisos(totalAvisos);
  }
  if (trocou && window.scrollY > 0) {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  el("pagina-loja").hidden = pagina !== "loja";
  el("meus-pedidos").hidden = pagina !== "pedidos";
  el("pagina-avisos").hidden = pagina !== "avisos";
  ["loja", "pedidos", "avisos"].forEach(function (nome) {
    const botao = el("nav-" + nome);
    if (nome === pagina) botao.setAttribute("aria-current", "page");
    else botao.removeAttribute("aria-current");
  });
}
["loja", "pedidos", "avisos"].forEach(function (pagina) {
  el("nav-" + pagina).addEventListener("click", function () { mostrarPagina(pagina); });
});
el("ver-pedidos").addEventListener("click", function () { mostrarPagina("pedidos"); });

// ---------- início ----------

botoesProdutos.forEach(function (botao) {
  botao.addEventListener("click", function () {
    selecionarProduto(botao.dataset.produto);
  });
});
el("formulario-pagamento").addEventListener("submit", confirmarPagamento);
el("formulario-conta").addEventListener("submit", enviarConta);
el("trocar-modo").addEventListener("click", alternarModo);
el("botao-sair").addEventListener("click", sair);
el("nova-compra").addEventListener("click", reiniciarCompra);
el("lista-pedidos").addEventListener("click", function (evento) {
  const botao = evento.target.closest("button[data-pedido]");
  if (botao && !botao.disabled) {
    botao.disabled = true;
    botao.textContent = "Gerando…";
    gerarCodigo(botao.dataset.pedido);
  }
});

// Cabeçalho de vidro fica mais baixo e ganha sombra quando a página rola
window.addEventListener("scroll", function () {
  document.querySelector(".cabecalho").classList.toggle("rolou", window.scrollY > 8);
}, { passive: true });

chamarApi("GET", "/api/eu").then(mostrarLogado, mostrarDeslogado);
