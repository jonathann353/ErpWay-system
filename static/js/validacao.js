/* Validacao visual global + popup de sucesso/erro.
   Servidor continua autoridade: aqui so antecipa o erro no campo,
   com contorno/texto vermelhos, foco no primeiro e aria. */
(function () {
  "use strict";
  var contador = 0;

  function rotulo(campo) {
    var texto = "";
    if (campo.id) {
      var associado = document.querySelector(
        'label[for="' + CSS.escape(campo.id) + '"]');
      if (associado) texto = associado.textContent;
    }
    if (!texto) {
      var pai = campo.closest("label");
      if (pai) {
        texto = Array.prototype.filter.call(pai.childNodes, function (no) {
          return no.nodeType === 3;
        }).map(function (no) { return no.textContent; }).join(" ");
        if (!texto.trim()) {
          var span = pai.querySelector("span");
          texto = span ? span.textContent : "";
        }
      }
    }
    texto = (texto || campo.getAttribute("aria-label") ||
      campo.placeholder || campo.name || "Campo")
      .replace(/\s+/g, " ").trim();
    return texto.length > 70 ? texto.slice(0, 67) + "..." : texto;
  }

  function mensagem(campo) {
    var nome = rotulo(campo);
    var v = campo.validity || {};
    if (campo.type === "checkbox" && !campo.checked) {
      return "Marque esta opção para continuar: " + nome;
    }
    if (campo.type === "radio") return "Selecione uma opção: " + nome;
    if (v.valueMissing || (campo.required && !String(campo.value || "").trim())) {
      return nome + " é obrigatório.";
    }
    if (v.typeMismatch && campo.type === "email") {
      return "Informe um e-mail válido em " + nome + ".";
    }
    if (v.rangeUnderflow) return nome + " deve ser no mínimo " + campo.min + ".";
    if (v.rangeOverflow) return nome + " deve ser no máximo " + campo.max + ".";
    if (v.stepMismatch) return nome + " está fora do passo permitido.";
    if (v.tooShort) return nome + " está curto demais.";
    if (v.tooLong) return nome + " está longo demais.";
    if (v.patternMismatch) return nome + " está em formato inválido.";
    return nome + " está inválido. Confira o valor.";
  }

  function valido(campo) {
    if (campo.disabled || campo.readOnly || campo.type === "hidden") return true;
    if (campo.type === "checkbox") return !campo.required || campo.checked;
    if (campo.type === "radio") {
      if (!campo.required) return true;
      var grupo = campo.form
        ? campo.form.querySelectorAll(
            'input[type="radio"][name="' + CSS.escape(campo.name) + '"]')
        : [campo];
      return Array.prototype.some.call(grupo, function (item) {
        return item.checked;
      });
    }
    if (campo.required && !String(campo.value || "").trim()) return false;
    return !campo.validity || campo.validity.valid;
  }

  function embrulho(campo) {
    return campo.closest(
      "label, .erp-field, .campo, .pv-field, .form-group") ||
      campo.parentElement;
  }

  function limpar(campo) {
    campo.classList.remove("campo-invalido");
    campo.removeAttribute("aria-invalid");
    var caixa = embrulho(campo);
    if (caixa) caixa.classList.remove("campo-invalido-wrap");
    var erro = campo._erpErro;
    if (erro) {
      var descritos = (campo.getAttribute("aria-describedby") || "")
        .split(/\s+/).filter(function (id) { return id && id !== erro.id; });
      if (descritos.length) {
        campo.setAttribute("aria-describedby", descritos.join(" "));
      } else {
        campo.removeAttribute("aria-describedby");
      }
      erro.remove();
      campo._erpErro = null;
    }
  }

  function marcar(campo) {
    limpar(campo);
    campo.classList.add("campo-invalido");
    campo.setAttribute("aria-invalid", "true");
    var caixa = embrulho(campo);
    if (caixa) caixa.classList.add("campo-invalido-wrap");
    var erro = document.createElement("span");
    contador += 1;
    erro.id = "erro-campo-" + contador;
    erro.className = "campo-erro";
    erro.setAttribute("role", "alert");
    erro.textContent = mensagem(campo);
    if (campo.type === "checkbox" || campo.type === "radio") {
      var alvo = caixa || campo;
      alvo.insertAdjacentElement("afterend", erro);
    } else {
      campo.insertAdjacentElement("afterend", erro);
    }
    campo._erpErro = erro;
    var descritos = (campo.getAttribute("aria-describedby") || "")
      .split(/\s+/).filter(Boolean);
    if (descritos.indexOf(erro.id) < 0) descritos.push(erro.id);
    campo.setAttribute("aria-describedby", descritos.join(" "));
  }

  function campos(form) {
    return Array.prototype.slice.call(form.querySelectorAll(
      "input, select, textarea")).filter(function (campo) {
        return campo.type !== "hidden" && !campo.disabled && !campo.readOnly;
      });
  }

  function validarFormulario(form) {
    var invalidos = [];
    var radiosVistos = {};
    campos(form).forEach(function (campo) {
      if (campo.type === "radio") {
        if (radiosVistos[campo.name]) return;
        radiosVistos[campo.name] = true;
      }
      if (valido(campo)) limpar(campo);
      else { marcar(campo); invalidos.push(campo); }
    });
    if (invalidos.length) {
      var primeiro = invalidos[0];
      if (primeiro.scrollIntoView) primeiro.scrollIntoView({ behavior: "smooth", block: "center" });
      window.setTimeout(function () { primeiro.focus(); }, 60);
      return false;
    }
    return true;
  }
  window.erpValidarFormulario = validarFormulario;

  /* A validacao vermelha e a nossa; o balao nativo do navegador
     nao pode preemptar o submit antes dela. Servidor segue
     autoridade. */
  document.querySelectorAll("form").forEach(function (form) {
    form.noValidate = true;
  });

  /* Step-up em fetch nunca vira so um toast sem saida: se o
     servidor mandar a URL de confirmacao guiada, vai para ela e
     volta para a tela de origem depois de confirmar. */
  window.erpIrParaConfirmacao = function (dados) {
    var url = dados && dados.step_up_url;
    if (typeof url !== "string") return false;
    if (url.indexOf("/confirmar-dispositivo/") !== 0) return false;
    window.location.href = url;
    return true;
  };

  document.addEventListener("submit", function (evento) {
    var form = evento.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (evento.submitter && evento.submitter.formNoValidate) return;
    if (form.hasAttribute("data-sem-validacao")) return;
    if (!validarFormulario(form)) {
      evento.preventDefault();
      evento.stopPropagation();
      evento.stopImmediatePropagation();
    }
  }, true);

  ["input", "change"].forEach(function (tipo) {
    document.addEventListener(tipo, function (evento) {
      var campo = evento.target;
      if (!campo.matches || !campo.matches("input, select, textarea")) return;
      if (campo.classList.contains("campo-invalido") && valido(campo)) {
        limpar(campo);
      }
      if (campo.type === "radio" && campo.form) {
        campos(campo.form).forEach(function (item) {
          if (item.name === campo.name && valido(item)) limpar(item);
        });
      }
    }, true);
  });

  function fecharPopup(popup) {
    popup.classList.remove("visivel");
    window.setTimeout(function () { popup.remove(); }, 220);
  }

  function popup(texto, tipo) {
    if (!texto) return;
    var caixa = document.querySelector(".erp-popups");
    if (!caixa) {
      caixa = document.createElement("div");
      caixa.className = "erp-popups";
      document.body.appendChild(caixa);
    }
    var item = document.createElement("div");
    item.className = "erp-popup erp-popup-" + (tipo || "success");
    item.setAttribute("role", tipo === "error" ? "alert" : "status");
    item.setAttribute("aria-live", tipo === "error" ? "assertive" : "polite");
    var icone = document.createElement("span");
    icone.className = "erp-popup-icone";
    icone.setAttribute("aria-hidden", "true");
    icone.textContent = tipo === "error" ? "!" : "✓";
    var corpo = document.createElement("span");
    corpo.className = "erp-popup-texto";
    corpo.textContent = texto;
    var fechar = document.createElement("button");
    fechar.type = "button";
    fechar.className = "erp-popup-fechar";
    fechar.setAttribute("aria-label", "Fechar aviso");
    fechar.textContent = "✕";
    fechar.addEventListener("click", function () { fecharPopup(item); });
    item.appendChild(icone);
    item.appendChild(corpo);
    item.appendChild(fechar);
    caixa.appendChild(item);
    window.requestAnimationFrame(function () {
      item.classList.add("visivel");
    });
    window.setTimeout(function () { fecharPopup(item); }, 6000);
    return item;
  }
  window.erpToast = popup;
  window.erpPopupSucesso = function (texto) { return popup(texto, "success"); };
  window.erpPopupErro = function (texto) { return popup(texto, "error"); };

  document.querySelectorAll("[data-erp-popup]").forEach(function (origem) {
    popup(origem.textContent.trim(),
      origem.getAttribute("data-erp-popup") || "success");
    origem.remove();
  });

  /* Erro vindo do servidor num modal: marca os campos nomeados. */
  document.querySelectorAll("[data-campos-invalidos]").forEach(function (origem) {
    var form = origem.closest("form") ||
      document.querySelector(origem.getAttribute("data-form-alvo") || "");
    if (!form) return;
    var nomes = (origem.getAttribute("data-campos-invalidos") || "")
      .split(",").map(function (nome) { return nome.trim(); })
      .filter(Boolean);
    var primeiro = null;
    nomes.forEach(function (nome) {
      var campo = form.querySelector(
        '[name="' + CSS.escape(nome) + '"]');
      if (campo) { marcar(campo); primeiro = primeiro || campo; }
    });
    if (primeiro) {
      window.setTimeout(function () {
        if (primeiro.scrollIntoView) primeiro.scrollIntoView({ behavior: "smooth", block: "center" });
        primeiro.focus();
      }, 80);
    }
  });
})();
