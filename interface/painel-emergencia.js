/* Emergência: abrir ou trancar portas pelo site, sem pedido.
 * Arquivo separado do painel.js para a seção ficar fácil de achar e de tirar.
 * Rotas (docs/contratos.md): POST /api/emergencia/abrir e /api/emergencia/trancar,
 * com {porta: n} para uma porta ou {} para todas. Aberta, a porta tranca sozinha
 * quando fecha (clique da chave) ou em 30 s. O mesmo vale para o código mestre
 * digitado no teclado (abre todas; digitado de novo, tranca todas).
 */
(function () {
  const areaMensagem = document.getElementById("mensagem");

  function avisar(texto, erro) {
    areaMensagem.textContent = texto;
    areaMensagem.classList.toggle("erro", erro);
  }

  async function chamar(acao, porta) {
    const corpo = porta ? { porta: porta } : {};
    const resposta = await fetch("/api/emergencia/" + acao, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo),
    });
    const dados = await resposta.json().catch(function () { return {}; });
    if (!resposta.ok) {
      throw new Error(dados.detail || "Erro " + resposta.status);
    }
    return dados;
  }

  function nomePortas(lista) {
    if (lista.length === 0) {
      return "nenhuma porta";
    }
    return (lista.length === 1 ? "porta " : "portas ") + lista.join(" e ");
  }

  async function executar(acao, porta) {
    const alvo = porta ? "a porta " + porta : "TODAS as portas";
    if (acao === "abrir" && !window.confirm("Abrir " + alvo + " agora? Fica registrado nos eventos.")) {
      return;
    }
    try {
      const dados = await chamar(acao, porta);
      if (acao === "abrir") {
        avisar("Emergência: " + nomePortas(dados.abertas) + " destravada(s). Tranca ao fechar ou em 30 s.", false);
      } else {
        avisar("Emergência: " + nomePortas(dados.trancadas) + " trancada(s).", false);
      }
    } catch (erro) {
      avisar(erro.message, true);
    }
  }

  function botao(texto, acao, porta) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "botao leve";
    b.textContent = texto;
    // sem data-acao: o ouvinte de cliques do painel.js não pega estes botões
    b.addEventListener("click", function () {
      executar(acao, porta);
    });
    return b;
  }

  async function montar() {
    let portas = [];
    try {
      const resposta = await fetch("/api/painel");
      portas = (await resposta.json()).portas.map(function (p) { return p.id; });
    } catch (erro) {
      return;  // o painel.js já mostra a falha
    }
    const secao = document.createElement("section");
    secao.className = "bloco emergencia";
    secao.setAttribute("aria-labelledby", "titulo-emergencia");
    secao.style.margin = "28px 0";

    const titulo = document.createElement("div");
    titulo.className = "titulo-secao";
    const h2 = document.createElement("h2");
    h2.id = "titulo-emergencia";
    h2.textContent = "Usar em emergência";
    const etiqueta = document.createElement("span");
    etiqueta.className = "etiqueta amarela";
    etiqueta.textContent = "FICA NOS EVENTOS";
    titulo.append(h2, etiqueta);

    const texto = document.createElement("p");
    texto.className = "legenda";
    texto.textContent = "Abre ou tranca portas sem pedido. Os pedidos não mudam de situação; " +
      "trancar uma porta em depósito, retirada ou recolha desfaz essa operação.";

    const botoes = document.createElement("div");
    botoes.className = "botoes-simulacao";
    portas.forEach(function (id) {
      botoes.append(botao("Abrir porta " + id, "abrir", id));
    });
    botoes.append(botao("Abrir todas", "abrir", null));
    portas.forEach(function (id) {
      botoes.append(botao("Trancar porta " + id, "trancar", id));
    });
    botoes.append(botao("Trancar todas", "trancar", null));

    secao.append(titulo, texto, botoes);
    const bancada = document.querySelector(".simulador");
    bancada.parentNode.insertBefore(secao, bancada);
  }

  montar();
})();
