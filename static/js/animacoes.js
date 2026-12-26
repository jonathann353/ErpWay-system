/* Animacoes de entrada e pos-login.
   Sem biblioteca externa (CSP 'self'): canvas proprio para
   particulas/aneis da versao 1, contagem dos cards reais e
   saida por tempo, clique, toque ou tecla. Movimento
   reduzido encerra quase de imediato. */
(function () {
  "use strict";
  var reduzido = window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function particulas(canvas, suave) {
    if (!canvas) return;
    if (reduzido && !suave) return;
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
      var total = suave
        ? Math.min(70, Math.max(36, Math.round(largura / 18)))
        : 150;
      for (var i = 0; i < total; i++) {
        pontos.push({
          x: Math.random() * largura,
          y: Math.random() * altura,
          z: Math.random() * 2 + 0.3,
          tamanho: Math.random() * 2,
          velocidade: (Math.random() * 0.8 + 0.2) * (suave ? 0.45 : 1)
        });
      }
    }
    dimensionar();
    window.addEventListener("resize", dimensionar);
    window.addEventListener("mousemove", function (evento) {
      mouse.x = (evento.clientX - largura / 2) * 0.015;
      mouse.y = (evento.clientY - altura / 2) * 0.015;
    });
    function desenhar() {
      if (!document.body.contains(canvas)) return;
      if (document.hidden ||
          (suave && document.querySelector(".anim-fundo"))) {
        window.requestAnimationFrame(desenhar);
        return;
      }
      tempo += suave ? 0.004 : 0.008;
      ctx.clearRect(0, 0, largura, altura);
      pontos.forEach(function (p) {
        p.y -= p.velocidade * p.z;
        p.x += mouse.x * p.z * 0.02;
        if (p.y < 0) { p.y = altura; p.x = Math.random() * largura; }
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.tamanho * p.z, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(255,208,0," + ((0.18 + p.z * 0.24) * (suave ? 0.8 : 1)) + ")";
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
        ctx.strokeStyle = "rgba(255,208,0," + ((0.13 - i * 0.028) * (suave ? 0.85 : 1)) + ")";
        ctx.lineWidth = 1;
        ctx.shadowBlur = 15;
        ctx.shadowColor = "#ffd000";
        ctx.stroke();
        ctx.shadowBlur = 0;
      }
      if (!reduzido) window.requestAnimationFrame(desenhar);
    }
    desenhar();
    if (reduzido) {
      window.addEventListener("resize", desenhar);
    }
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

  function progresso(raiz, pct, etapa) {
    pct = Math.max(0, Math.min(100, Math.round(pct)));
    var barra = raiz.querySelector("[data-anim-progresso]");
    if (barra) {
      barra.setAttribute("aria-valuenow", pct);
      var preenchimento = barra.querySelector("i");
      if (preenchimento) preenchimento.style.width = pct + "%";
    }
    var texto = raiz.querySelector("[data-anim-etapa]");
    if (texto && etapa) {
      texto.textContent = etapa + " ";
      var b = document.createElement("b");
      b.setAttribute("data-anim-pct", "");
      b.textContent = pct + "%";
      texto.appendChild(b);
    } else {
      var pctEl = raiz.querySelector("[data-anim-pct]");
      if (pctEl) pctEl.textContent = pct + "%";
    }
    return pct;
  }

  function preCarregarAtivos(html, raiz) {
    var doc = new DOMParser().parseFromString(html, "text/html");
    var urls = [];
    doc.querySelectorAll(
      "link[rel='stylesheet'][href], script[src], img[src]"
    ).forEach(function (el) {
      var url = el.getAttribute("href") || el.getAttribute("src");
      if (url && urls.indexOf(url) < 0 && urls.length < 40) {
        urls.push(url);
      }
    });
    if (!urls.length) return Promise.resolve();
    var feitos = 0;
    return Promise.all(urls.map(function (url) {
      return new Promise(function (resolver) {
        var terminou = false;
        function fim() {
          if (terminou) return;
          terminou = true;
          feitos += 1;
          progresso(raiz, 72 + (feitos / urls.length) * 23,
                    "Preparando a sua tela…");
          resolver();
        }
        var imagem = /\.(png|jpe?g|gif|webp|svg)(\?|$)/i.test(url);
        if (imagem) {
          var img = new Image();
          img.onload = fim;
          img.onerror = fim;
          img.src = url;
        } else {
          var link = document.createElement("link");
          link.rel = "preload";
          link.as = /\.css(\?|$)/i.test(url) ? "style" : "script";
          link.href = url;
          link.onload = fim;
          link.onerror = fim;
          document.head.appendChild(link);
        }
        window.setTimeout(fim, 4000);
      });
    }));
  }

  document.querySelectorAll("[data-login-fundo]").forEach(
    function (fundo) {
      particulas(fundo.querySelector("canvas"), true);
    });

  document.querySelectorAll("[data-animacao]").forEach(function (raiz) {
    particulas(raiz.querySelector("canvas"));
    contar(raiz);
    var destino = raiz.getAttribute("data-anim-destino") || "";
    var modo = raiz.getAttribute("data-anim-modo") || "";
    var espera = parseInt(
      raiz.getAttribute("data-anim-espera") || "0", 10);
    var comecou = Date.now();
    var minimo = reduzido ? 0 :
      (modo === "pos-login" ? 1100 : espera);
    var encerrado = false;
    var htmlPronto = null;

    function revelar() {
      if (encerrado) return;
      encerrado = true;
      progresso(raiz, 100, "Pronto");
      raiz.classList.add("anim-saindo");
      window.setTimeout(function () {
        if (destino && htmlPronto) {
          try {
            window.history.replaceState(null, "", destino);
            document.open();
            document.write(htmlPronto);
            document.close();
            return;
          } catch (erro) { /* cai na navegacao normal */ }
        }
        if (destino) {
          window.location.assign(destino);
        } else {
          raiz.remove();
          var campo = document.getElementById("username");
          if (campo && window.matchMedia("(pointer:fine)").matches) {
            campo.focus();
          }
        }
      }, reduzido ? 30 : 300);
    }

    function quandoMinimo() {
      var falta = minimo - (Date.now() - comecou);
      if (falta > 0) {
        window.setTimeout(revelar, falta);
      } else {
        revelar();
      }
    }

    function pular(evento) {
      if (evento.type === "keydown" &&
          ["Tab", "Shift", "Control", "Alt", "Meta"].indexOf(evento.key) >= 0) {
        return;
      }
      if (destino && !htmlPronto) {
        evento.preventDefault();
        encerrado = true;
        window.location.assign(destino);
        return;
      }
      /* Pular e imediato: os 10s da abertura/fechamento sao
         o tempo maximo da animacao, nunca uma espera forcada. */
      revelar();
    }
    raiz.addEventListener("click", pular);
    document.addEventListener("keydown", pular);

    if (modo === "abertura" || modo === "fechamento") {
      /* Abertura e fechamento duram 10s (data-anim-espera),
         pulaveis a qualquer momento. No fechamento a sessao
         ja foi encerrada no servidor antes desta tela: a
         animacao nunca atrasa a seguranca. A barra acompanha
         o tempo decorrido; na abertura, se a pagina ainda
         estiver carregando aos 10s, espera o load. */
      var etapa = modo === "abertura" ?
        "Carregando…" : "Encerrando a sessão…";
      var carregou = modo === "fechamento" ||
        document.readyState === "complete";
      if (!carregou) {
        window.addEventListener("load", function () {
          carregou = true;
          if (Date.now() - comecou >= minimo) revelar();
        });
      }
      if (reduzido) {
        revelar();
        return;
      }
      var relogio = window.setInterval(function () {
        if (encerrado) {
          window.clearInterval(relogio);
          return;
        }
        var fracao = Math.min(
          (Date.now() - comecou) / minimo, 1);
        progresso(raiz, fracao * 100, etapa);
        if (fracao >= 1 && carregou) {
          window.clearInterval(relogio);
          revelar();
        }
      }, 100);
      return;
    }

    /* Pos-login: a tela do papel e buscada e preparada atras da
       animacao (validacoes, banco e renderizacao no servidor,
       depois CSS/JS/imagens). A barra anda com essas etapas e
       a animacao so sai com a tela pronta, sem tela preta. */
    progresso(raiz, 8, "Validando a sessão e buscando seus dados…");
    fetch(destino, {
      credentials: "same-origin",
      headers: { "Accept": "text/html" }
    }).then(function (resposta) {
      var urlFinal = new URL(resposta.url, window.location.href);
      if (!resposta.ok || urlFinal.pathname !==
          new URL(destino, window.location.href).pathname) {
        /* Sessao/dispositivo/erro: quem decide e o servidor. */
        encerrado = true;
        window.location.assign(resposta.url || destino);
        return null;
      }
      progresso(raiz, 30, "Montando o seu painel…");
      var total = parseInt(
        resposta.headers.get("content-length") || "0", 10);
      if (!resposta.body || !resposta.body.getReader) {
        return resposta.text();
      }
      var leitor = resposta.body.getReader();
      var decodificador = new TextDecoder();
      var recebido = 0;
      var partes = [];
      function ler() {
        return leitor.read().then(function (trecho) {
          if (trecho.done) return partes.join("");
          recebido += trecho.value.length;
          partes.push(decodificador.decode(
            trecho.value, { stream: true }));
          var fracao = total > 0
            ? Math.min(recebido / total, 1)
            : Math.min(recebido / 300000, 0.9);
          progresso(raiz, 30 + fracao * 40,
                    "Montando o seu painel…");
          return ler();
        });
      }
      return ler();
    }).then(function (html) {
      if (html === null || encerrado) return;
      htmlPronto = html;
      progresso(raiz, 72, "Preparando a sua tela…");
      return preCarregarAtivos(html, raiz);
    }).then(function () {
      if (encerrado || !htmlPronto) return;
      progresso(raiz, 97, "Quase lá…");
      quandoMinimo();
    }).catch(function () {
      if (encerrado) return;
      progresso(raiz, 72,
        "Não foi possível pré-carregar; abrindo o painel…");
      window.setTimeout(function () {
        if (!encerrado) {
          encerrado = true;
          window.location.assign(destino);
        }
      }, 900);
    });
  });
})();
