"use strict";

// Vitrine Achou & Comprou: lê ofertas.json (mesma pasta) e monta os cards.
// O arquivo público só traz dados do produto: foto, título, preço, loja,
// avaliação e link da oferta.

const estado = {
  ofertas: [],
  busca: "",
  loja: "",
  categoria: "",
  ordem: "relevancia",
};

const el = {
  grade: document.getElementById("grade"),
  vazio: document.getElementById("vazio"),
  info: document.getElementById("resultado-info"),
  atualizado: document.getElementById("atualizado"),
  avisoDemo: document.getElementById("aviso-demo"),
  busca: document.getElementById("busca"),
  loja: document.getElementById("filtro-loja"),
  categoria: document.getElementById("filtro-categoria"),
  ordenar: document.getElementById("ordenar"),
  lojasAtalho: document.getElementById("lojas-atalho"),
  limpar: document.getElementById("limpar-filtros"),
  filtros: document.getElementById("filtros"),
};

const moeda = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL",
});

function texto(valor) {
  return String(valor == null ? "" : valor);
}

function numero(valor) {
  const n = Number(valor);
  return Number.isFinite(n) ? n : 0;
}

// Desconto em % (0 quando a oferta não informa).
function desconto(oferta) {
  const d = numero(oferta.discountRate != null ? oferta.discountRate : oferta.discount);
  return d > 0 && d < 100 ? Math.round(d) : 0;
}

function normalizar(valor) {
  return texto(valor)
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
}

function rotuloCategoria(categoria) {
  const c = texto(categoria).trim();
  if (!c) return "";
  return c.charAt(0).toUpperCase() + c.slice(1);
}

function vendasTexto(vendas) {
  const v = numero(vendas);
  if (v <= 0) return "";
  if (v >= 1000) return `${(v / 1000).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mil vendidos`;
  return `${v} vendidos`;
}

function preencherSelect(select, valores, rotulo) {
  const atual = select.value;
  select.innerHTML = "";
  const todas = document.createElement("option");
  todas.value = "";
  todas.textContent = rotulo;
  select.appendChild(todas);
  valores.forEach((valor) => {
    const opcao = document.createElement("option");
    opcao.value = valor;
    opcao.textContent = rotuloCategoria(valor);
    select.appendChild(opcao);
  });
  select.value = valores.includes(atual) ? atual : "";
}

function montarAtalhosLoja(lojas) {
  el.lojasAtalho.innerHTML = "";
  lojas.forEach((loja) => {
    const botao = document.createElement("button");
    botao.type = "button";
    botao.textContent = loja;
    botao.dataset.loja = loja;
    botao.classList.toggle("ativo", estado.loja === loja);
    botao.addEventListener("click", () => {
      estado.loja = estado.loja === loja ? "" : loja;
      el.loja.value = estado.loja;
      renderizar();
      document.getElementById("ofertas").scrollIntoView({ behavior: "smooth" });
    });
    el.lojasAtalho.appendChild(botao);
  });
}

function ofertasFiltradas() {
  const termo = normalizar(estado.busca.trim());
  const lista = estado.ofertas.filter((oferta) => {
    if (estado.loja && texto(oferta.store) !== estado.loja) return false;
    if (estado.categoria && texto(oferta.category) !== estado.categoria) return false;
    if (termo) {
      const alvo = normalizar(
        `${texto(oferta.title)} ${texto(oferta.category)} ${texto(oferta.store)} ${texto(oferta.shopName)}`
      );
      if (!termo.split(/\s+/).every((parte) => alvo.includes(parte))) return false;
    }
    return true;
  });

  const ordenadores = {
    "menor-preco": (a, b) => numero(a.price) - numero(b.price),
    "maior-preco": (a, b) => numero(b.price) - numero(a.price),
    avaliacao: (a, b) => numero(b.rating) - numero(a.rating),
    desconto: (a, b) => desconto(b) - desconto(a),
  };
  if (ordenadores[estado.ordem]) lista.sort(ordenadores[estado.ordem]);
  return lista;
}

function criarCard(oferta) {
  const artigo = document.createElement("article");
  artigo.className = "cartao";

  const url = texto(oferta.url) || "#";
  const titulo = texto(oferta.title) || "Produto em oferta";

  const foto = document.createElement("a");
  foto.className = "cartao-foto";
  foto.href = url;
  foto.target = "_blank";
  foto.rel = "sponsored noopener";
  foto.setAttribute("aria-label", `Ver oferta: ${titulo}`);

  const img = document.createElement("img");
  img.src = texto(oferta.image);
  img.alt = titulo;
  img.loading = "lazy";
  foto.appendChild(img);

  const d = desconto(oferta);
  if (d > 0) {
    const selo = document.createElement("span");
    selo.className = "selo-desconto";
    selo.textContent = `-${d}%`;
    foto.appendChild(selo);
  }

  if (oferta.store) {
    const seloLoja = document.createElement("span");
    seloLoja.className = "selo-loja";
    seloLoja.textContent = texto(oferta.store);
    foto.appendChild(seloLoja);
  }
  artigo.appendChild(foto);

  const corpo = document.createElement("div");
  corpo.className = "cartao-corpo";

  const h3 = document.createElement("h3");
  h3.className = "cartao-titulo";
  const linkTitulo = document.createElement("a");
  linkTitulo.href = url;
  linkTitulo.target = "_blank";
  linkTitulo.rel = "sponsored noopener";
  linkTitulo.textContent = titulo;
  h3.appendChild(linkTitulo);
  corpo.appendChild(h3);

  const meta = [];
  if (numero(oferta.rating) > 0) {
    meta.push(`★ ${numero(oferta.rating).toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}`);
  }
  const vendas = vendasTexto(oferta.sales);
  if (vendas) meta.push(vendas);
  if (meta.length) {
    const p = document.createElement("p");
    p.className = "cartao-meta";
    p.textContent = meta.join(" · ");
    corpo.appendChild(p);
  }

  const preco = document.createElement("p");
  preco.className = "cartao-preco";
  const valor = document.createElement("span");
  valor.className = "preco";
  valor.textContent = moeda.format(numero(oferta.price));
  preco.appendChild(valor);
  if (numero(oferta.priceMax) > numero(oferta.price)) {
    const ate = document.createElement("span");
    ate.className = "preco-ate";
    ate.textContent = `opções até ${moeda.format(numero(oferta.priceMax))}`;
    preco.appendChild(ate);
  }
  corpo.appendChild(preco);

  const botao = document.createElement("a");
  botao.className = "botao-comprar";
  botao.href = url;
  botao.target = "_blank";
  botao.rel = "sponsored noopener";
  botao.textContent = "Ver oferta";
  corpo.appendChild(botao);

  artigo.appendChild(corpo);
  return artigo;
}

function renderizar() {
  const lista = ofertasFiltradas();
  el.grade.innerHTML = "";
  lista.forEach((oferta) => el.grade.appendChild(criarCard(oferta)));
  el.vazio.hidden = lista.length > 0;
  el.grade.hidden = lista.length === 0;
  el.info.textContent =
    lista.length === 1
      ? "1 oferta encontrada"
      : `${lista.length} ofertas encontradas`;
  el.lojasAtalho.querySelectorAll("button").forEach((botao) => {
    botao.classList.toggle("ativo", botao.dataset.loja === estado.loja);
  });
}

function limparFiltros() {
  estado.busca = "";
  estado.loja = "";
  estado.categoria = "";
  estado.ordem = "relevancia";
  el.busca.value = "";
  el.loja.value = "";
  el.categoria.value = "";
  el.ordenar.value = "relevancia";
  renderizar();
}

el.filtros.addEventListener("submit", (evento) => evento.preventDefault());
el.busca.addEventListener("input", () => {
  estado.busca = el.busca.value;
  renderizar();
});
el.loja.addEventListener("change", () => {
  estado.loja = el.loja.value;
  renderizar();
});
el.categoria.addEventListener("change", () => {
  estado.categoria = el.categoria.value;
  renderizar();
});
el.ordenar.addEventListener("change", () => {
  estado.ordem = el.ordenar.value;
  renderizar();
});
el.limpar.addEventListener("click", limparFiltros);

async function carregar() {
  try {
    const resposta = await fetch("ofertas.json", { cache: "no-cache" });
    if (!resposta.ok) throw new Error(`HTTP ${resposta.status}`);
    const dados = await resposta.json();
    estado.ofertas = Array.isArray(dados.offers) ? dados.offers : [];

    el.avisoDemo.hidden = dados.demo !== true;

    if (dados.generatedAt && dados.demo !== true) {
      const data = new Date(dados.generatedAt);
      if (!Number.isNaN(data.getTime())) {
        el.atualizado.textContent = `Atualizado em ${data.toLocaleString("pt-BR", {
          day: "2-digit",
          month: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
        })}`;
        el.atualizado.hidden = false;
        const rodape = document.getElementById("atualizado-rodape");
        if (rodape) {
          rodape.textContent = `Ofertas atualizadas em ${data.toLocaleString("pt-BR", {
            day: "2-digit",
            month: "2-digit",
            year: "numeric",
            hour: "2-digit",
            minute: "2-digit",
          })}.`;
          rodape.hidden = false;
        }
      }
    }

    const lojas = [...new Set(estado.ofertas.map((o) => texto(o.store)).filter(Boolean))].sort();
    const categorias = [...new Set(estado.ofertas.map((o) => texto(o.category)).filter(Boolean))].sort();
    preencherSelect(el.loja, lojas, "Todas as lojas");
    preencherSelect(el.categoria, categorias, "Todas as categorias");
    montarAtalhosLoja(lojas);
    const statOfertas = document.getElementById("stat-ofertas");
    const statLojas = document.getElementById("stat-lojas");
    const statDesconto = document.getElementById("stat-desconto");
    if (statOfertas) statOfertas.textContent = estado.ofertas.length;
    if (statLojas) statLojas.textContent = lojas.length;
    if (statDesconto) {
      const maior = estado.ofertas.reduce((m, o) => Math.max(m, desconto(o)), 0);
      statDesconto.textContent = maior > 0 ? `-${Math.round(maior)}%` : "–";
    }
  } catch (erro) {
    estado.ofertas = [];
  }
  renderizar();
}

document.querySelectorAll(".categorias-atalho button, .categorias-pills button").forEach((botao) => {
  botao.addEventListener("click", () => {
    el.busca.value = botao.dataset.busca || "";
    estado.busca = el.busca.value;
    renderizar();
    document.getElementById("ofertas").scrollIntoView({ behavior: "smooth" });
  });
});

carregar();
