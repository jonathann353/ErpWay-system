/* Mobile admin/instrutor/aluno: folha Mais + KPI em grupos de 4. */
(function () {
  "use strict";
  function fecharMais() {
    var fundo = document.querySelector("[data-mais-fundo]");
    var botao = document.querySelector("[data-abrir-mais]");
    if (!fundo) return;
    fundo.classList.add("hidden");
    if (botao) botao.setAttribute("aria-expanded", "false");
  }
  function abrirMais() {
    var fundo = document.querySelector("[data-mais-fundo]");
    var botao = document.querySelector("[data-abrir-mais]");
    if (!fundo) return;
    fundo.classList.remove("hidden");
    if (botao) botao.setAttribute("aria-expanded", "true");
    var fechar = fundo.querySelector("[data-fechar-mais]");
    if (fechar) fechar.focus();
  }
  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-abrir-mais]").forEach(function (b) {
      b.addEventListener("click", abrirMais);
    });
    document.querySelectorAll("[data-fechar-mais]").forEach(function (b) {
      b.addEventListener("click", fecharMais);
    });
    var fundo = document.querySelector("[data-mais-fundo]");
    if (fundo) {
      fundo.addEventListener("click", function (e) {
        if (e.target === fundo) fecharMais();
      });
      fundo.querySelectorAll("a,button").forEach(function (item) {
        if (!item.hasAttribute("data-fechar-mais")) {
          item.addEventListener("click", fecharMais);
        }
      });
    }
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") fecharMais();
    });
    document.querySelectorAll("[data-kpi-carrossel]").forEach(function (grade) {
      var cards = Array.prototype.slice.call(
        grade.querySelectorAll(":scope > .erp-kpi-card"));
      if (!cards.length) return;
      var paginas = [];
      for (var i = 0; i < cards.length; i += 4) {
        var pagina = document.createElement("div");
        pagina.className = "pv-kpi-pagina";
        pagina.setAttribute("role", "group");
        pagina.setAttribute(
          "aria-label",
          "Indicadores " + (i + 1) + " a " +
            Math.min(i + 4, cards.length) + " de " + cards.length);
        cards.slice(i, i + 4).forEach(function (card) {
          pagina.appendChild(card);
        });
        grade.appendChild(pagina);
        paginas.push(pagina);
      }
      grade.classList.add("pv-kpi-carrossel");
      if (paginas.length < 2) return;

      var pontos = document.createElement("div");
      pontos.className = "pv-kpi-pontos";
      pontos.setAttribute("aria-label", "Grupos de indicadores");
      var botoes = paginas.map(function (pagina, indice) {
        var ponto = document.createElement("button");
        ponto.type = "button";
        ponto.className = "pv-kpi-ponto";
        ponto.setAttribute(
          "aria-label", "Ver grupo " + (indice + 1) +
            " de " + paginas.length + " de indicadores");
        ponto.addEventListener("click", function () {
          grade.scrollTo({
            left: pagina.offsetLeft - grade.offsetLeft,
            behavior: "smooth"
          });
        });
        pontos.appendChild(ponto);
        return ponto;
      });
      grade.insertAdjacentElement("afterend", pontos);

      function marcarAtual() {
        var largura = grade.clientWidth || 1;
        var atual = Math.max(0, Math.min(
          paginas.length - 1, Math.round(grade.scrollLeft / largura)));
        botoes.forEach(function (ponto, indice) {
          ponto.classList.toggle("ativo", indice === atual);
          if (indice === atual) {
            ponto.setAttribute("aria-current", "true");
          } else {
            ponto.removeAttribute("aria-current");
          }
        });
      }
      var rolagemPendente = false;
      grade.addEventListener("scroll", function () {
        if (rolagemPendente) return;
        rolagemPendente = true;
        window.requestAnimationFrame(function () {
          rolagemPendente = false;
          marcarAtual();
        });
      }, { passive: true });
      window.addEventListener("resize", marcarAtual);
      marcarAtual();

      /* Deslizar nao pode virar toque em Detalhes ou no card-link. */
      var inicioX = null;
      var deslizou = false;
      grade.addEventListener("pointerdown", function (e) {
        inicioX = e.clientX;
        deslizou = false;
      }, { passive: true });
      grade.addEventListener("pointermove", function (e) {
        if (inicioX !== null && Math.abs(e.clientX - inicioX) > 8) {
          deslizou = true;
        }
      }, { passive: true });
      grade.addEventListener("click", function (e) {
        if (!deslizou) return;
        e.preventDefault();
        e.stopPropagation();
        deslizou = false;
      }, true);
    });
    document.querySelectorAll(".erp-kpi-card").forEach(function (card) {
      var texto = card.querySelector("p:not(.rotulo):not(.valor)");
      if (!texto || texto.textContent.trim().length < 55) return;
      var botao = document.createElement("button");
      botao.type = "button";
      botao.className = "pv-kpi-detalhe-btn";
      botao.textContent = "Detalhes";
      botao.setAttribute("aria-expanded", "false");
      botao.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        var aberto = card.classList.toggle("expandido");
        botao.textContent = aberto ? "Ocultar" : "Detalhes";
        botao.setAttribute("aria-expanded", String(aberto));
      });
      card.appendChild(botao);
    });
  });
})();
