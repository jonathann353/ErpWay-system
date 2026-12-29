// Banner "Baixe o app": aparece na pagina web (celular) quando
// ha link de download configurado; fechar esconde por 14 dias
// neste aparelho. Dentro do proprio app nao aparece.
(function () {
  var banner = document.querySelector("[data-banner-app]");
  if (!banner) return;
  if (window.ReactNativeWebView) return;
  var chave = "waygym.banner-app-propaganda-v2-fechado-ate";
  try {
    var ate = Number(localStorage.getItem(chave) || 0);
    if (ate && Date.now() < ate) return;
  } catch (e) { /* sem storage: mostra mesmo assim */ }
  banner.hidden = false;
  function fecharBanner() {
    banner.hidden = true;
    try {
      localStorage.setItem(
        chave, String(Date.now() + 14 * 24 * 60 * 60 * 1000));
    } catch (e) { /* ignora */ }
  }
  banner.querySelectorAll("[data-banner-app-fechar]").forEach(
    function (botao) { botao.addEventListener("click", fecharBanner); });
  banner.addEventListener("click", function (evento) {
    if (evento.target === banner) fecharBanner();
  });
})();
