// Reduz a foto no navegador antes de enviar (quadrada, JPEG).
// O reenvio preserva o botao clicado e o campo oculto acao;
// foto pequena e ampliada para o minimo aceito pelo servidor.
document.querySelectorAll("[data-foto-form]").forEach(function (form) {
  form.addEventListener("submit", function (ev) {
    var botao = ev.submitter || form.querySelector('button[name="acao"]');
    var input = form.querySelector('input[type="file"][name="foto"]');
    var arq = input && input.files && input.files[0];
    if (!arq || form.dataset.pronto) return;
    ev.preventDefault();
    function enviar(blob) {
      if (blob) {
        try {
          var dt = new DataTransfer();
          dt.items.add(new File([blob], "foto.jpg", { type: "image/jpeg" }));
          input.files = dt.files;
        } catch (e) { /* mantem o arquivo original */ }
      }
      form.dataset.pronto = "1";
      form.requestSubmit(botao);
    }
    function desenhar(largura, altura, desenha) {
      var lado = Math.min(largura, altura);
      var dest = Math.min(1024, Math.max(512, lado));
      var cv = document.createElement("canvas");
      cv.width = dest; cv.height = dest;
      desenha(cv.getContext("2d"), (largura - lado) / 2,
              (altura - lado) / 2, lado, dest);
      cv.toBlob(enviar, "image/jpeg", 0.85);
    }
    var preparar = window.createImageBitmap
      ? createImageBitmap(arq) : Promise.reject(new Error("sem bitmap"));
    preparar.then(function (bmp) {
      desenhar(bmp.width, bmp.height, function (ctx, x, y, lado, dest) {
        ctx.drawImage(bmp, x, y, lado, lado, 0, 0, dest, dest);
      });
    }).catch(function () {
      var url = URL.createObjectURL(arq), img = new Image();
      img.onload = function () {
        desenhar(img.naturalWidth, img.naturalHeight,
          function (ctx, x, y, lado, dest) {
            ctx.drawImage(img, x, y, lado, lado, 0, 0, dest, dest);
          });
        URL.revokeObjectURL(url);
      };
      img.onerror = function () { URL.revokeObjectURL(url); enviar(null); };
      img.src = url;
    });
  });
});
