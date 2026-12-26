# Pacote 8 — endurecimento web (M05/M06/M07/B04/B05 parcial/M13)

- CDN pinadas com SRI sha384 e crossorigin: Tailwind Play 3.4.17,
  Chart.js 4.4.7, Font Awesome 6.4.0/5.15.1, Alpine 3.14.8 e
  Highcharts 11.4.8 (antes `3.x.x` e sem versao). Fontes Google
  seguem sem SRI porque o CSS varia por navegador; a CSP fecha
  as origens permitidas.
- CSP em toda resposta (inclusive erro/redirect), CORP
  same-origin e X-Permitted-Cross-Domain-Policies none. Scripts e
  estilos inline atuais exigem `unsafe-inline` e o Tailwind Play
  exige `unsafe-eval`; compilar o CSS no build e o passo que
  permite remover os dois. `ERP_CONTENT_SECURITY_POLICY` no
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
