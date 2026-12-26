/* Animacoes de entrada e pos-login.
   Sem biblioteca externa (CSP 'self'): canvas proprio para
   particulas/aneis da versao 1, contagem dos cards reais e
   saida por tempo, clique, toque ou tecla. Movimento
   reduzido encerra quase de imediato. */
(function () {
  "use strict";
  var reduzido = window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function particulas(canvas) {
    if (!canvas || reduzido) return;
    var ctx = canvas.getContext("2d");
    if (!ctx) return;
    var largura, altura, pontos = [], mouse = { x: 0, y: 0 }, tempo = 0;
    function dimensionar() {
      var dpr = Math.min(window.devicePixelRatio || 1, 2);
      largura = window.innerWidth;
      altura = window.innerHeight;
      canvas.width = largura * dpr;
      canvas.height = altura * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      pontos = [];
      for (var i = 0; i < 150; i++) {
        pontos.push({
          x: Math.random() * largura,
          y: Math.random() * altura,
          z: Math.random() * 2 + 0.3,
          tamanho: Math.random() * 2,
          velocidade: Math.random() * 0.8 + 0.2
        });
      }
    }
    dimensionar();
    window.addEventListener("resize", dimensionar);
    window.addEventListener("mousemove", function (evento) {
      mouse.x = (evento.clientX - largura / 2) * 0.015;
      mouse.y = (evento.clientY - altura / 2) * 0.015;
    });
    (function desenhar() {
      if (!document.body.contains(canvas)) return;
      tempo += 0.008;
      ctx.clearRect(0, 0, largura, altura);
      pontos.forEach(function (p) {
        p.y -= p.velocidade * p.z;
        p.x += mouse.x * p.z * 0.02;
        if (p.y < 0) { p.y = altura; p.x = Math.random() * largura; }
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.tamanho * p.z, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(255,208,0," + (0.18 + p.z * 0.24) + ")";
        ctx.shadowBlur = 12;
        ctx.shadowColor = "#ffd000";
        ctx.fill();
        ctx.shadowBlur = 0;
      });
      for (var i = 0; i < 3; i++) {
        ctx.beginPath();
        ctx.ellipse(
          largura / 2 + mouse.x, altura / 2 + mouse.y,
          180 + i * 75 + Math.sin(tempo) * 12, 60 + i * 35,
          tempo * (i % 2 ? 1 : -1), 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(255,208,0," + (0.13 - i * 0.028) + ")";
        ctx.lineWidth = 1;
        ctx.shadowBlur = 15;
        ctx.shadowColor = "#ffd000";
        ctx.stroke();
        ctx.shadowBlur = 0;
      }
      window.requestAnimationFrame(desenhar);
    })();
  }

  function contar(raiz) {
    raiz.querySelectorAll("[data-anim-valor]").forEach(function (el) {
      var alvo = parseInt(el.getAttribute("data-anim-valor"), 10);
      if (isNaN(alvo)) return;
      var sufixo = el.getAttribute("data-anim-sufixo") || "";
      if (reduzido || alvo === 0) {
        el.textContent = alvo + sufixo;
        return;
      }
      var inicio = null;
      function passo(marca) {
        if (!inicio) inicio = marca;
        var fracao = Math.min((marca - inicio) / 1400, 1);
        el.textContent = Math.round(alvo * fracao) + sufixo;
        if (fracao < 1) window.requestAnimationFrame(passo);
      }
      window.requestAnimationFrame(passo);
    });
  }

  document.querySelectorAll("[data-animacao]").forEach(function (raiz) {
    particulas(raiz.querySelector("canvas"));
    contar(raiz);
    var destino = raiz.getAttribute("data-anim-destino") || "";
    var espera = parseInt(raiz.getAttribute("data-anim-espera"), 10);
    if (isNaN(espera)) espera = 2400;
    if (reduzido) espera = Math.min(espera, 350);
    var encerrado = false;
    function encerrar() {
      if (encerrado) return;
      encerrado = true;
      raiz.classList.add("anim-saindo");
      window.setTimeout(function () {
        if (destino) {
          window.location.assign(destino);
        } else {
          raiz.remove();
          var campo = document.getElementById("username");
          if (campo && window.matchMedia("(pointer:fine)").matches) {
            campo.focus();
          }
        }
      }, reduzido ? 30 : 460);
    }
    var temporizador = window.setTimeout(encerrar, espera);
    function pular(evento) {
      if (evento.type === "keydown" &&
          ["Tab", "Shift", "Control", "Alt", "Meta"].indexOf(evento.key) >= 0) {
        return;
      }
      window.clearTimeout(temporizador);
      encerrar();
    }
    raiz.addEventListener("click", pular);
    document.addEventListener("keydown", pular);
  });
})();
