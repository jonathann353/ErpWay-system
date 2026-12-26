# Fase 6 — produção (sem deploy) e LGPD operacional

Branch `fase1`, sem merge, sem deploy e sem aplicar migration
no banco real. A migration `0009_lgpd_consentimento_solicitacao`
foi gerada e **não aplicada**; aplicar `0005`–`0009` segue o
passo separado de sempre: backup novo conferido fora dos
repositórios, pré-checagem somente leitura
(`preparar_migrations_fase1`, agora com `pronto_0009`), plano
revisto, autorização explícita e
`python manage.py migrate aluno --database=erp` (nunca sem
`--database=erp`).

## Produção preparada, nada publicado

- **Estáticos**: WhiteNoise (`whitenoise==6.8.2`) logo depois do
  `SecurityMiddleware`, `CompressedStaticFilesStorage` e cache
  longo configurável (`DJANGO_STATIC_MAX_AGE`). `collectstatic`
  provado em diretório efêmero: 22 MB, 133 arquivos `.gz`
  (brotli só se a biblioteca estiver no ambiente). Sem manifesto
  de propósito: ambiente sem `collectstatic` (teste/local) não
  quebra a tag `static`.
- **CDN fixado**: Tailwind Play `3.4.17` servido de
  `static/vendor/` (o CDN dele nao manda CORS e o navegador
  bloqueava o script com SRI) e Chart.js em
  `4.4.7` onde estavam sem versão. Font Awesome e Ionicons já
  eram fixados. Scripts de chat/rastreio de terceiro herdados
  (SendPulse/live-chat) removidos de `templates/base.html`.
- **Erros na identidade**: `handler403/404/500` com páginas
  grafite/amarelo e rodapé legal, sem detalhe interno.
- **Saúde**: `GET /healthz/` público e leve — `{"status", "app",
  "banco"}` sem dado sensível, `no-store`; confere o banco
  quando o alias `erp` está configurado (503 se não responder).
- **Logs estruturados**: uma linha JSON por evento
  (`erpway/log_format.py`) com tempo, nível, logger e mensagem;
  e-mail e token são mascarados na mensagem como rede de
  segurança. Log de produção não carrega dado pessoal nem
  segredo.
- **Cabeçalhos**: além do B07 (cookies seguros, HSTS, nosniff,
  referrer, `X-Frame-Options: DENY`), `Permissions-Policy`
  (câmera/microfone/geolocalização desligados) e
  `Cross-Origin-Opener-Policy: same-origin`. CSP estrita ficou
  de fora de propósito: os templates usam script inline e CDN;
  ligar CSP exige refatorar isso antes, não quebrar as telas.
- **`check --deploy`** limpo com ambiente de produção simulado
  (DEBUG desligado, hosts/CSRF do domínio, chave longa e
  `DJANGO_HSTS_PRELOAD=1`). Preload só deve ser ligado com o
  domínio HTTPS estável: é difícil de desfazer.
- **Deploy revisável, não executado**: `Procfile` com bind em
  `$PORT` e `render.yaml` (build com `collectstatic`,
  `healthCheckPath: /healthz/`, variáveis só por nome com
  `sync: false`). Nada disso publica sozinho; o serviço só
  nasce quando alguém conectar o repositório e aprovar no
  painel. Variáveis novas: `ERP_PRIVACIDADE_CONTATO_EMAIL`,
  `ERP_CONTROLADOR_NOME`, `ERP_PRIVACIDADE_VERSAO`,
  `ERP_RETENCAO_CONVITES_DIAS`, `ERP_RETENCAO_NOTIFICACOES_DIAS`,
  `ERP_RETENCAO_AUDITORIA_DIAS`, `DJANGO_STATIC_MAX_AGE`.

## Backup e restauração

- `python manage.py verificar_backup <arquivo>`: somente
  leitura — existência, tamanho, SHA-256 e, com `pg_restore`
  instalado, `pg_restore --list` contando as entradas. Nunca
  restaura nada.
- Ensaio de restauração: somente em banco efêmero de teste
  (container/branch descartável), restaurando o dump lá e
  rodando `validar_conexao_orm` + pré-checagem contra esse
  banco. Nunca ensaiar no banco real.
- Antes de aplicar `0005`–`0009`: backup novo + verificação
  acima + hash anotado fora dos repositórios.

## LGPD operacional

Texto claro e mecanismo no sistema, **sem prometer
conformidade jurídica absoluta**: privacidade e termos são
texto operacional próprio do ERP Way e precisam de **revisão
jurídica antes da venda** (controlador/operador, prazos de
retenção e canal do encarregado incluídos).

- **Rotas públicas** `/privacidade/` e `/termos/` na identidade
  grafite/amarelo, com academia controladora × plataforma
  operadora, dados coletados, finalidades, compartilhamento,
  retenção, direitos e contato configurável por ambiente
  (`ERP_PRIVACIDADE_CONTATO_EMAIL`; sem ele, o texto manda
  procurar a academia em vez de inventar canal). Links no
  login, no convite e nos rodapés. Os textos herdados de
  terceiros foram removidos do repositório.
- **Ciência registrada**: aceite de convite (responsável e
  primeiro acesso) e salvar no onboarding exigem o checkbox de
  privacidade/termos; o registro guarda versão dos textos,
  origem, papel, registro, ator e data (`ConsentimentoTitular`,
  migration `0009`). Sem o checkbox, nada é criado/salvo.
  "Pular por agora" no onboarding não é consentimento. Nenhum
  consentimento de marketing embutido. Sem as tabelas da
  `0009`, aceite/onboarding avisam honestamente que aguardam a
  migration, em vez de fingir que registraram.
- **Direitos do titular** em `/meus-dados/` (menu do aluno,
  instrutor e admin):
  - aluno/instrutor exporta **só os próprios dados, só da
    academia dele**, em JSON ou CSV
    (`/meus-dados/exportar.json|.csv`);
  - solicitação de exclusão/anonimização fica **pendente para
    o admin da academia decidir**; nada é apagado no pedido;
  - aprovada, anonimiza identificadores (nome, documento,
    contato, foto, vínculo de login, conta desativada) e
    **preserva histórico financeiro e auditoria** retidos, com
    trilha (`lgpd_exclusao_concluida`); recusada guarda o
    motivo para o titular;
  - admin exporta **só a academia dele**
    (`/meus-dados/academia.json|.csv`) e decide as
    solicitações dela; admin de outra academia não decide;
  - o **dono da plataforma não entra** em `/meus-dados/` nem
    exporta dado de aluno: sem impersonação, como no resto do
    sistema. Escalação ao dono é processo/metadado, não acesso
    ao dado.
  - A rota continua alcançável com academia suspensa ou trial
    vencido (direito do titular não espera assinatura), mas a
    view revalida vínculo/conta/registro a cada pedido.
- **Retenção configurável**: `python manage.py retencao_dados`
  é dry-run por padrão (só contagens, sem dado pessoal):
  convites expirados/revogados além do prazo, notificações
  lidas antigas e auditoria além do prazo. Exclusão somente
  com `--aplicar` explícito, e mesmo assim **nunca** apaga
  auditoria, consentimento ou solicitação do titular — são
  prova retida para revisão jurídica. Prazos por ambiente
  (`ERP_RETENCAO_*_DIAS`, padrões 365/180/1825).

## Testes

Suíte completa explícita (módulos nomeados, incluindo
`aluno.tests_fase6`): **270 testes OK** (249 antes + 21 novos).
Cobertura nova: rotas públicas e contato configurável, healthz,
cabeçalhos, 404 na identidade, WhiteNoise configurado, ciência
recusada/registrada (convite e onboarding), aviso sem a `0009`,
exportação só própria/do tenant (JSON/CSV), admin só a academia
dele, dono fora, exclusão solicitada/aprovada anonimizando e
preservando o financeiro, admin de outra academia não decide,
recusa com motivo, retenção dry-run × `--aplicar` e log
mascarado/JSON. `check`, `makemigrations --check` e
`sqlmigrate aluno 0009` conferidos; `collectstatic` e
`check --deploy` simulado acima.

Limite honesto: sem navegador no ambiente efêmero, privacidade
e termos não foram fotografados desktop/mobile; o HTML usa a
identidade e o viewport responsivo do sistema e a conferência
visual entra no roteiro noturno.
