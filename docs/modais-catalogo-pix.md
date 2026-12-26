# Modais, catálogo e cancelamento de Pix (2026-12-26)

Correção dos defeitos vistos no staging pelo celular: modal de
exercícios do instrutor com elementos amontoados, "Catálogo
indisponível agora" e cancelar o Pix pendente preso no toast
"Confirme sua identidade para esta ação sensível".

## Causas reais

1. **Tailwind bloqueado no navegador.** As telas de admin,
   instrutor, aluno e pagamentos carregavam o Tailwind Play de
   `cdn.tailwindcss.com` com SRI + `crossorigin="anonymous"`.
   Esse CDN não envia `Access-Control-Allow-Origin`, então o
   navegador bloqueava o script e todos os utilitários sumiam:
   `.hidden` interno não escondia (resumo vazio e seleção manual
   apareciam juntos), grades viravam pilha e espaçamentos
   colapsavam. Correção: o mesmo Tailwind Play 3.4.17, com o
   mesmo SRI, servido de `static/vendor/tailwind-3.4.17.js`;
   `cdn.tailwindcss.com` saiu da CSP. O essencial do modal
   (`.hidden`, rolagem interna, cabeçalho/rodapé fixos, grades
   de campos) também mora em `static/css/identidade.css`, sem
   depender de utilitário.
2. **Catálogo bloqueado pelo CSP.** Instrutor e aluno buscavam
   `catalogo.json` direto de `raw.githubusercontent.com` no
   navegador, mas a CSP é `connect-src 'self'`. Correção:
   `GET /api/catalogo-exercicios/` (admin/instrutor/aluno)
   entrega o catálogo já validado no servidor, no commit fixado
   do repositório do catálogo, com `gif_url`, grupo,
   equipamento e nível. Se o servidor não alcança o catálogo,
   responde `disponivel: false` e a tela mantém a digitação
   manual com o aviso honesto.
3. **Step-up genérico em `/cancelar/`.** Qualquer POST com
   `/cancelar/` no caminho era tratado como ação sensível,
   incluindo cancelar o próprio Pix pendente. A regra genérica
   saiu; cancelar academia do dono continua sensível por
   `/dono/academias/`, e excluir aluno/instrutor, convite,
   importação, exportação LGPD e POST em Meus dados seguem com
   step-up. Fetch que recebe `step_up_url` agora vai para a
   confirmação guiada (`erpIrParaConfirmacao` em
   `static/js/validacao.js`), nunca só mostra o toast.

## Contrato dos modais

- Um comportamento só em `static/js/modais.js`: abrir/fechar por
  X, clique fora, Fechar/Cancelar e Escape, trava de rolagem do
  fundo, X/Fechar automáticos quando faltam e modal criado
  depois (QR Code do Pix) no mesmo padrão. A área do dono segue
  com `static/js/dono.js`.
- Modal centralizado também no mobile, altura máxima com
  rolagem interna, título/X e rodapé de ações sempre
  alcançáveis, labels visíveis e validação vermelha global.
- Treino → exercícios: salvar o treino abre o modal de
  exercícios com aluno e treino no resumo e sem pedir seleção
  de novo; na seleção manual o resumo acompanha a troca de
  aluno/treino. Séries/repetições e intervalo/carga ficam em
  grade responsiva com label em cada campo.

## Conferência

Render real dos templates com fixture, mobile 390px e desktop,
antes/depois, abrindo cada modal de admin, instrutor, aluno,
dono, conferência, importação, Meus dados e pagamentos, mais
interação de salvar treino, resumo, catálogo, adicionar
exercício, validação vermelha, erro mantendo dados e fechar
pelos quatro jeitos. Regressões em
`aluno/tests_modais_catalogo_pix.py`.
