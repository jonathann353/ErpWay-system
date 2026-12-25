/* Mobile admin/instrutor/aluno: folha Mais + detalhe do KPI. */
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
