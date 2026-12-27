# Pacote 8 — endurecimento web (M05/M06/M07/B04/B05 parcial/M13)

- CDN pinadas com SRI sha384 e crossorigin: Chart.js 4.4.7,
  Font Awesome 6.4.0/5.15.1, Alpine 3.14.8 e Highcharts 11.4.8
  (antes `3.x.x` e sem versao). Fontes Google seguem sem SRI
  porque o CSS varia por navegador; a CSP fecha as origens
  permitidas. O Tailwind Play 3.4.17 saiu do CDN em 2026-12-26:
  o cdn.tailwindcss.com nao manda CORS, entao SRI + crossorigin
  bloqueava o script e os utilitarios dos modais sumiam. Ele e
  servido de `static/vendor/tailwind-3.4.17.js`, com o mesmo
  SRI; ver `docs/modais-catalogo-pix.md`. Em 2026-12-27 o Play
  saiu de vez: CSS compilado no build
  (`static/css/tailwind.css`, regenerar com `npm install &&
  npm run css`, Tailwind 3.4.17 pinado em package.json/lock) e
  o Alpine saiu das abas do admin (JS puro).
- CSP em toda resposta (inclusive erro/redirect), CORP
  same-origin e X-Permitted-Cross-Domain-Policies none. Scripts e
  `unsafe-eval` removido. Blocos `<script>`/`<style>` inline
  levam nonce por requisicao; `unsafe-inline` resta so nos
  atributos (`script-src-attr`/`style-src-attr`, onclick/style=
  das telas atuais), sem liberar bloco injetado. Remover tambem
  dos atributos exige migrar os handlers para addEventListener.
  `ERP_CONTENT_SECURITY_POLICY` no
  ambiente substitui a politica padrao.
- CSV do dono neutraliza formula injection como relatorio e LGPD.
- Importacao le com teto (2 MB + 1 byte), XLSX confere total
  descompactado (20 MB), numero de arquivos e razao de
  compressao antes de abrir; CSV tem teto de colunas, celula e
  linhas durante a leitura. Corpo/upload tem teto no Django.
- KPI financeiro em Decimal; ultimo pago e o aprovado mais
  recente, nunca o pendente do topo.
- Foto legada por URL so https ou caminho local; template morto
  com formulario externo neutralizado.
