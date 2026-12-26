# Vendor

`tailwind-3.4.17.js` é o Tailwind Play 3.4.17 (licença MIT,
Tailwind Labs), servido daqui porque o CDN oficial não envia
CORS e o navegador bloqueava o script com SRI + crossorigin,
derrubando os utilitários dos modais. O arquivo é o original,
sem alteração, conferido pelo SRI nos templates. Atualizar é
trocar o arquivo e o SRI juntos, com teste em
`aluno/tests_modais_catalogo_pix.py`.
