# B06+B07 — Pix sem duplicar, produção HTTPS e 2FA do dono

Último pacote antes de produção na ordem combinada em
2026-12-23 (B02 → B01+B03+B05 → B04 → B06+B07). Migration nova:
`0007_dois_fatores_dono`, **gerada e não aplicada**. As
migrations `0005`, `0006` e `0007` continuam para o passo
separado de aplicação, com backup conferido, plano e
autorização — nada aqui aplica migrate.

## B06 — Pix idempotente

- **Referência determinística** da mensalidade, sem dado
  pessoal: `erpway-v1-<academia>-<aluno>-<AAAAMM>-<plano>-<centavos>`,
  com sufixo `-gN` quando a tentativa anterior da mesma
  mensalidade terminou cancelada/expirada/recusada. A chave de
  idempotência enviada ao Mercado Pago (`x-idempotency-key`)
  deriva da referência: clique duplo e retry caem no mesmo Pix.
- **Clique duplo/retry devolve o pendente válido existente**
  (mesma competência e valor, com QR), sem chamar o provedor e
  sem notificar de novo.
- **Aprovado na competência bloqueia** novo Pix ("já consta
  como paga") e nunca é cancelado nem regride.
- **Pendentes antigos só saem com cancelamento confirmado** no
  provedor. Sem confirmação, nenhum QR novo é gerado
  (fail-closed); leitura de pagamentos que falha também não
  gera QR.
- **Intenção registrada antes do provedor** com
  `mp_payment_id = intencao:<referência>` único: dois cliques
  simultâneos disputam a mesma linha; quem perde recebe o QR
  existente ou 409 para tentar de novo. Se o provedor recusar,
  a intenção é liberada. Se o QR nascer e a gravação local
  falhar, o QR é entregue mesmo assim e o webhook reconcilia
  pela referência.
- **Máquina de estados** `intencao → pending/in_process →
  approved/cancelled/expired/rejected`, com atualização
  condicional ao status atual (ORM e fallback Supabase com a
  mesma condição): terminal não regride, repetição não muda
  nada e **notifica o admin uma única vez** (instrutor nunca).
  `data_pagamento` só é carimbada na aprovação.
- **Webhook** continua exigindo assinatura e nunca aprova pelo
  payload: status, valor e referência vêm da consulta
  verificada ao provedor. Pagamento órfão (QR nasceu, registro
  local falhou) é reconciliado pela referência determinística,
  conferindo aluno, academia e valor verificados. Divergência
  não aprova: registra pendência de reconciliação na auditoria
  (`pix_webhook_divergente`, só id mascarado e motivo) e
  responde `divergent`/`ignored`.
- **Reconciliação somente leitura**:
  `python manage.py reconciliar_pix` lista contagens e ids
  mascarados de intenções velhas, pendentes sem QR, aprovados
  sem `data_pagamento` e divergências auditadas. Não grava
  nada. Correção é manual: conferir no painel do provedor;
  intenção velha sem pagamento correspondente pode ser apagada
  no banco depois dessa conferência.

Limite honesto: a competência é inferida do mês de
`criado_em` (o schema não tem coluna de competência) e o valor
precisa bater com o plano atual; mensalidade paga com valor
antigo após troca de plano no mesmo mês não bloqueia um Pix
novo pelo valor novo — conferir na reconciliação.

## B07 — Produção HTTPS, sessão e cache

Com `DJANGO_DEBUG=False`, os padrões seguros ligam sozinhos:
cookies de sessão/CSRF `Secure` + `HttpOnly` + `SameSite=Lax`,
`SECURE_SSL_REDIRECT`, HSTS de um ano com subdomínios,
`nosniff`, referrer policy e `X-Frame-Options: DENY`.
Local em HTTP segue funcionando com `DJANGO_DEBUG=True`.

Variáveis (só nomes; valores ficam no `.env`/painel):

- `DJANGO_CSRF_TRUSTED_ORIGINS` — origens HTTPS separadas por
  vírgula.
- `DJANGO_TRUST_PROXY_HEADERS` — só atrás de proxy reverso que
  termina o TLS e manda `X-Forwarded-Proto`/`Host`.
- `DJANGO_HSTS_SECONDS`, `DJANGO_HSTS_INCLUDE_SUBDOMAINS`,
  `DJANGO_HSTS_PRELOAD` — preload só quando o domínio estiver
  pronto para a lista dos navegadores (difícil de desfazer).
- `DJANGO_SESSION_COOKIE_AGE` (padrão 12 h),
  `DJANGO_SESSION_SAVE_EVERY_REQUEST` (padrão ligado: renova a
  cada uso), `DJANGO_SESSION_EXPIRE_AT_BROWSER_CLOSE`.
- `REDIS_URL` — presente, o cache vira Redis compartilhado
  (trava de login e rate limits valem entre processos);
  ausente, cache local de processo, declarado em
  `CACHE_COMPARTILHADO=False` — aceitável num processo só,
  não em produção com mais de um worker.
- `ERP_2FA_ENCRYPTION_KEY` — chave que cifra o segredo TOTP
  do dono. Sem ela, a ativação do 2FA é recusada com aviso.

`python manage.py check --deploy` com ambiente de produção
simulado (DEBUG off, host, origens CSRF, preload ligado):
sem issues. Em produção real, o `SECRET_KEY` precisa ser
longo e aleatório, gerado fora do repositório.

## B07 — Dois fatores do dono (TOTP)

- Ativação na área do dono, em **Dois fatores**
  (`/dono/dois-fatores/`): QR e segredo aparecem **uma única
  vez**, a ativação só liga depois da confirmação por código
  do aplicativo autenticador, e os 8 códigos de recuperação
  aparecem uma única vez (no banco, só hash).
- O segredo TOTP fica **cifrado** com
  `ERP_2FA_ENCRYPTION_KEY`; sem a chave ou sem a tabela da
  migration `0007`, nada grava e a tela diz o motivo. O login
  segue como antes até a migration ser aplicada no passo
  separado — **2FA só ativa depois da `0007`**.
- Com 2FA ativo, o login do dono pede senha e depois o código
  (TOTP ou recuperação de uso único), com a mesma trava de
  tentativas do login. A sessão pendente não abre a área.
- Desativar exige **senha atual + código válido**. Ativação,
  desativação e início são auditados, sem segredo.
- Dono sem 2FA continua entrando e é convidado a ativar pelo
  aviso na área dele.
- **Recuperação sem bypass silencioso**: perdeu o celular e os
  códigos, a saída é manual e registrada — com acesso ao banco
  de produção, apagar a linha de `plataforma_dois_fatores_dono`
  do usuário dono (e registrar o fato fora do sistema), entrar
  com senha e reativar. Não existe código mestre nem reset por
  e-mail.

## Pré-checagem de migrations

`preparar_migrations_fase1` conhece a sequência completa:
`pronto_0005` → `pronto_0006` → `pronto_0007` →
`ja_aplicadas`. Estado parcial continua parando com motivo.
Aplicar segue o roteiro de `aplicar-migrations.md`, sempre
com `--database=erp`, backup conferido e autorização.

## Testes

`aluno/tests_b06_b07.py`: clique duplo gera um Pix só,
aprovado bloqueia, pendente não cancelado bloqueia QR novo,
expirado libera com nova referência, webhook repetido
notifica uma vez, órfão reconciliado no tenant certo,
divergente não aprova e audita, terminal não regride,
cookies/HSTS por ambiente, Redis por `REDIS_URL`, 2FA
ativar/logar/errado/recuperação uso único/desativar e recusa
sem chave. Suíte: 206 → 223 testes.
