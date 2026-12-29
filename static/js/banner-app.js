// Banner "Baixe o app": propaganda central na pagina web quando
// ha link de download. Aparece em toda atualizacao da pagina;
// so para de aparecer se a pessoa marcar "Nao mostrar mais"
// antes de fechar. Dentro do proprio app nao aparece.
(function () {
  var banner = document.querySelector("[data-banner-app]");
  if (!banner) return;
  if (window.ReactNativeWebView) return;
  var chave = "waygym.banner-app-nao-mostrar-mais";
  try {
    if (localStorage.getItem(chave) === "1") return;
  } catch (e) { /* sem storage: mostra mesmo assim */ }
  banner.hidden = false;
  var check = banner.querySelector("[data-banner-app-nao-mostrar]");
  function fecharBanner() {
    banner.hidden = true;
    if (check && check.checked) {
      try { localStorage.setItem(chave, "1"); } catch (e) { /* ignora */ }
    }
  }
  banner.querySelectorAll("[data-banner-app-fechar]").forEach(
    function (botao) { botao.addEventListener("click", fecharBanner); });
  banner.querySelectorAll(".banner-app-botao").forEach(
    function (botao) { botao.addEventListener("click", fecharBanner); });
  banner.addEventListener("click", function (evento) {
    if (evento.target === banner) fecharBanner();
  });
  document.addEventListener("keydown", function (evento) {
    if (evento.key === "Escape" && !banner.hidden) fecharBanner();
  });
})();
