// Area do dono: modais, abas, confirmacao empilhada e navegacao.
// Sem framework: o servidor renderiza os dados; aqui so interacao.
(function () {
  "use strict";
  var pilha = [];

  function abrirModal(id) {
    var fundo = document.getElementById(id);
    if (!fundo) return;
    fundo.classList.add("aberto");
    pilha.push(fundo);
    document.body.style.overflow = "hidden";
    var foco = fundo.querySelector(
      "input:not([type=hidden]):not([readonly]), select, textarea, button");
    if (foco) foco.focus();
  }

  function fecharModal(fundo) {
    fundo = fundo || pilha[pilha.length - 1];
    if (!fundo) return;
    fundo.classList.remove("aberto");
    pilha = pilha.filter(function (item) { return item !== fundo; });
    if (!pilha.length) document.body.style.overflow = "";
  }

  document.querySelectorAll("[data-abrir-modal]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      abrirModal(botao.getAttribute("data-abrir-modal"));
      var aba = botao.getAttribute("data-aba");
      if (aba) ativarAba(botao.getAttribute("data-abrir-modal"), aba);
    });
  });
  document.querySelectorAll("[data-fechar-modal]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      fecharModal(botao.closest(".modal-fundo"));
    });
  });
  document.querySelectorAll(".modal-fundo").forEach(function (fundo) {
    fundo.addEventListener("click", function (evento) {
      if (evento.target === fundo) fecharModal(fundo);
    });
  });
  document.addEventListener("keydown", function (evento) {
    if (evento.key === "Escape") fecharModal();
  });

  function ativarAba(modalId, aba) {
    var modal = document.getElementById(modalId);
    if (!modal) return;
    modal.querySelectorAll(".aba").forEach(function (botao) {
      botao.classList.toggle("ativa",
        botao.getAttribute("data-aba-alvo") === aba);
    });
    modal.querySelectorAll(".painel-aba").forEach(function (painel) {
      painel.classList.toggle("ativo",
        painel.getAttribute("data-painel") === aba);
    });
  }
  document.querySelectorAll(".aba").forEach(function (botao) {
    botao.addEventListener("click", function () {
      var modal = botao.closest(".modal-fundo");
      ativarAba(modal.id, botao.getAttribute("data-aba-alvo"));
    });
  });
  document.querySelectorAll("[data-ir-aba]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      var modal = botao.closest(".modal-fundo");
      if (modal) ativarAba(modal.id, botao.getAttribute("data-ir-aba"));
    });
  });

  // Slug automatico a partir do nome, ate o dono editar o slug.
  function slugify(texto) {
    return texto.normalize("NFD").replace(/[\u0300-\u036f]/g, "")
      .toLowerCase().replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "").slice(0, 60);
  }
  document.querySelectorAll("[data-slug-de]").forEach(function (campo) {
    var form = campo.closest("form");
    var origem = form ? form.querySelector(
      "[name='" + campo.getAttribute("data-slug-de") + "']") : null;
    if (!origem) return;
    var editado = campo.value !== "";
    campo.addEventListener("input", function () { editado = true; });
    origem.addEventListener("input", function () {
      if (!editado) campo.value = slugify(origem.value);
    });
  });

  // Aviso ao trocar responsavel/e-mail e dica de alteracoes nao salvas.
  document.querySelectorAll("form[data-form-academia]").forEach(function (form) {
    var modal = form.closest(".modal-fundo");
    var dica = modal ? modal.querySelector("[data-dica-salvar]") : null;
    var aviso = form.querySelector("[data-aviso-troca]");
    var nomeOriginal = (form.querySelector("[name=nome_responsavel]") || {}).value;
    var emailOriginal = (form.querySelector("[name=email_responsavel]") || {}).value;
    form.addEventListener("input", function () {
      if (dica) {
        dica.textContent = "Alteracoes nao salvas";
        dica.classList.add("alterado");
      }
      if (aviso) {
        var nome = form.querySelector("[name=nome_responsavel]").value;
        var email = form.querySelector("[name=email_responsavel]").value;
        aviso.hidden = nome === nomeOriginal && email === emailOriginal;
      }
    });
    var vencimento = form.querySelector("[name=vencimento]");
    var diaFixo = form.querySelector("[name=vencimento_dia_fixo]");
    function ajustarDiaFixo() {
      if (!vencimento || !diaFixo) return;
      var fixo = vencimento.value === "dia_fixo";
      diaFixo.disabled = !fixo;
      diaFixo.closest(".campo").style.opacity = fixo ? "1" : ".45";
      if (fixo && !diaFixo.value) diaFixo.value = "10";
    }
    if (vencimento) {
      vencimento.addEventListener("change", ajustarDiaFixo);
      ajustarDiaFixo();
    }
  });

  // Assinatura SaaS: selecionar o plano preenche mensalidade e
  // implantacao com os valores da tabela; os campos continuam
  // editaveis (desconto por academia) e so o dia de vencimento
  // e preenchido a mao. Sem trocar o plano, nada e sobrescrito:
  // assinatura salva abre com os valores dela.
  document.querySelectorAll("[data-form-assinatura-saas]")
    .forEach(function (form) {
      var plano = form.querySelector("[name=plano_saas]");
      var mensalidade = form.querySelector("[name=valor_mensal]");
      var implantacao = form.querySelector(
        "[name=valor_implantacao]");
      if (!plano || !mensalidade || !implantacao) return;
      plano.addEventListener("change", function () {
        var opcao = plano.options[plano.selectedIndex];
        if (!opcao) return;
        mensalidade.value = opcao.getAttribute("data-mensalidade");
        implantacao.value = opcao.getAttribute("data-implantacao");
      });
    });

  // Confirmacao empilhada: status da academia e cancelar convite.
  var formConfirmacao = document.getElementById("form-confirmacao");
  document.querySelectorAll("[data-confirmar]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      document.getElementById("confirmacao-titulo").textContent =
        botao.getAttribute("data-confirmar");
      document.getElementById("confirmacao-texto").textContent =
        botao.getAttribute("data-confirmar-texto") || "";
      var botaoAcao = document.getElementById("confirmacao-acao");
      botaoAcao.textContent = botao.getAttribute("data-confirmar-botao");
      botaoAcao.className = "btn " +
        (botao.getAttribute("data-confirmar-perigo") === "1"
          ? "btn-perigo" : "btn-primario");
      formConfirmacao.action = botao.getAttribute("data-confirmar-url");
      var campoAcao = document.getElementById("confirmacao-campo-acao");
      campoAcao.value = botao.getAttribute("data-confirmar-valor") || "";
      var motivo = document.getElementById("confirmacao-motivo");
      var obrigatorio =
        botao.getAttribute("data-confirmar-motivo") === "obrigatorio";
      var semMotivo =
        botao.getAttribute("data-confirmar-motivo") === "nenhum";
      document.getElementById("confirmacao-campo-motivo").hidden = semMotivo;
      motivo.required = obrigatorio;
      motivo.value = "";
      document.getElementById("confirmacao-motivo-ajuda").textContent =
        obrigatorio
          ? "Obrigatorio: fica registrado na auditoria."
          : "Opcional: fica registrado na auditoria.";
      abrirModal("modal-confirmacao");
    });
  });

  // Switch de modulo: grava na hora, so naquela academia.
  document.querySelectorAll("[data-switch-modulo]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      var ligado = botao.getAttribute("aria-checked") === "true";
      botao.setAttribute("aria-checked", ligado ? "false" : "true");
      var form = botao.closest("form");
      form.querySelector("[name=ativo]").value = ligado ? "0" : "1";
      form.submit();
    });
  });

  // Navegacao lateral/inferior acompanha a secao visivel.
  var secoes = ["inicio", "academias", "convites", "auditoria"];
  function marcarNav(id) {
    document.querySelectorAll("[data-nav]").forEach(function (link) {
      link.classList.toggle("ativo",
        link.getAttribute("data-nav") === id);
    });
  }
  if ("IntersectionObserver" in window) {
    var observador = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (entrada) {
        if (entrada.isIntersecting) marcarNav(entrada.target.id);
      });
    }, { rootMargin: "-42% 0px -50% 0px" });
    secoes.forEach(function (id) {
      var secao = document.getElementById(id);
      if (secao) observador.observe(secao);
    });
  }


  // Retorno de erro de um POST: reabre só o cadastro ou o perfil na
  // aba certa. Sucesso volta sem estes marcadores e nenhum modal abre.
  var corpo = document.body;
  if (corpo.getAttribute("data-novo") === "1") abrirModal("modal-cadastrar");
  var abrir = corpo.getAttribute("data-abrir");
  if (abrir) {
    abrirModal("modal-academia-" + abrir);
    ativarAba("modal-academia-" + abrir,
      corpo.getAttribute("data-aba") || "dados");
    marcarNav("academias");
    var erroAcao = corpo.getAttribute("data-erro-acao");
    if (erroAcao) {
      var modal = document.getElementById("modal-academia-" + abrir);
      var botao = modal ? modal.querySelector(
        "[data-confirmar-valor='" + erroAcao + "']") : null;
      if (botao) {
        botao.click();
        document.getElementById("confirmacao-motivo").value =
          corpo.getAttribute("data-erro-motivo") || "";
      }
    }
  }
})();
