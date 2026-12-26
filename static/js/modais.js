/* Modais das telas da academia: um comportamento so.
   Abrir/fechar por X, clique fora, Fechar/Cancelar e Escape, com
   trava de rolagem do fundo. Vale tambem para modal criado depois
   (ex.: QR Code do Pix), porque o clique e delegado no documento. */
(function () {
  'use strict';

  function aberto(m) {
    return m && !m.classList.contains('hidden');
  }

  function sincronizarFundo() {
    var modais = document.querySelectorAll('.erp-modal');
    if (!modais.length) return;
    var algum = Array.prototype.some.call(modais, aberto);
    document.documentElement.style.overflow = algum ? 'hidden' : '';
    document.body.style.overflow = algum ? 'hidden' : '';
  }

  function fechar(m) {
    if (!m) return;
    m.classList.add('hidden');
    m.classList.remove('flex');
    m.setAttribute('aria-hidden', 'true');
    sincronizarFundo();
  }

  function abrir(m) {
    if (!m) return;
    m.classList.remove('hidden');
    m.classList.add('flex');
    m.removeAttribute('aria-hidden');
    var card = m.querySelector('.erp-modal-card') || m;
    card.scrollTop = 0;
    sincronizarFundo();
    var alvo = card.querySelector(
      'input:not([type="hidden"]):not([disabled]), select:not([disabled]), textarea:not([disabled])');
    if (alvo && window.matchMedia('(min-width: 641px)').matches) {
      try { alvo.focus({ preventScroll: true }); } catch (e) { alvo.focus(); }
    }
  }

  window.openModal = function (id) { abrir(document.getElementById(id)); };
  window.closeModal = function (id) { fechar(document.getElementById(id)); };
  window.fecharModal = window.closeModal;
  window.abrirModal = window.openModal;

  function preparar(m) {
    var card = m.querySelector('.erp-modal-card') || m.firstElementChild;
    if (!card) return;
    if (!card.querySelector('.pv-x,[aria-label="Fechar"]')) {
      var x = document.createElement('button');
      x.type = 'button';
      x.className = 'pv-x pv-x-auto';
      x.setAttribute('aria-label', 'Fechar');
      x.textContent = '✕';
      card.prepend(x);
    }
    var botoes = Array.prototype.slice.call(card.querySelectorAll('button'));
    var temFechar = botoes.some(function (b) {
      return /^(fechar|cancelar)$/i.test((b.textContent || '').trim());
    });
    if (!temFechar) {
      var foot = document.createElement('div');
      foot.className = 'pv-mfoot';
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'erp-btn erp-btn-ghost';
      b.textContent = 'Fechar';
      foot.appendChild(b);
      card.appendChild(foot);
    }
    if (!aberto(m)) m.setAttribute('aria-hidden', 'true');
  }

  document.querySelectorAll('.erp-modal').forEach(preparar);

  /* Modal que nasce depois (QR Code) ganha X/Fechar do mesmo jeito. */
  if (window.MutationObserver) {
    new MutationObserver(function (mutacoes) {
      mutacoes.forEach(function (mutacao) {
        Array.prototype.forEach.call(mutacao.addedNodes, function (no) {
          if (!no.querySelectorAll) return;
          if (no.classList && no.classList.contains('erp-modal')) preparar(no);
          no.querySelectorAll('.erp-modal').forEach(preparar);
        });
      });
      sincronizarFundo();
    }).observe(document.body, { childList: true, subtree: true });
    /* Quem abre/fechando mexendo na classe direto tambem sincroniza. */
    new MutationObserver(function (mutacoes) {
      mutacoes.forEach(function (mutacao) {
        var m = mutacao.target;
        if (!m.classList || !m.classList.contains('erp-modal')) return;
        if (aberto(m)) m.removeAttribute('aria-hidden');
        else m.setAttribute('aria-hidden', 'true');
      });
      sincronizarFundo();
    }).observe(document.body, {
      attributes: true, attributeFilter: ['class'], subtree: true
    });
  }

  document.addEventListener('click', function (ev) {
    if (ev.target.classList && ev.target.classList.contains('erp-modal')) {
      fechar(ev.target);
      return;
    }
    var modal = ev.target.closest ? ev.target.closest('.erp-modal') : null;
    if (!modal) return;
    var btn = ev.target.closest ? ev.target.closest('button') : null;
    if (!btn || btn.disabled) return;
    var txt = (btn.textContent || '').trim();
    if (btn.classList.contains('pv-x') ||
        btn.getAttribute('aria-label') === 'Fechar' ||
        /^(fechar|cancelar)$/i.test(txt)) {
      fechar(modal);
    }
  });

  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape') return;
    var abertos = Array.prototype.filter.call(
      document.querySelectorAll('.erp-modal'), aberto);
    if (abertos.length) fechar(abertos[abertos.length - 1]);
  });

  sincronizarFundo();
})();
