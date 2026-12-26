# Staging e CI (H08/H09) — roteiro

Staging é o ambiente de teste: blueprint (`render.yaml`) somente
com web + Key Value gratuitos, banco/Supabase próprios, Mercado
Pago em credencial de teste e e-mail para caixa de teste. Serve
para provar deploy, migration, login, convite e Pix **antes** de
cliente real tocar. Produção fica fora deste blueprint de
propósito: serviço pago declarado aqui faz o Render pedir cartão
antes mesmo de o staging nascer. Nada aqui foi executado ainda:
criar o serviço é ato manual do Jonathan no painel do Render.

Limites honestos do plano free: o web dorme após 15 minutos sem
tráfego e pode demorar para acordar; filesystem efêmero; uma
instância; sem shell, sem one-off job e sem `preDeployCommand`
(recurso pago). O Key Value free é só memória: reiniciar apaga
cache/rate-limit, nunca dado do banco. SMTP nas portas usuais
pode ser bloqueado no free, então convite por e-mail só fica
provado com provedor compatível configurado. Staging free prova
fluxo, não desempenho nem disponibilidade de produção.

## CI (GitHub Actions)

O workflow esta versionado em `docs/operacao/ci-workflow.yml`
porque o conector do GitHub nao tem permissao para criar arquivo
em `.github/workflows/` (403 confirmado na publicacao). Criacao
manual, uma vez: no GitHub, Add file -> Create new file ->
`.github/workflows/ci.yml`, colar o conteudo de
`docs/operacao/ci-workflow.yml` e commitar na `main`. A partir
dai ele roda em push e PR para a `main`:
instala o lockfile, `pip-audit` (com o resíduo Pillow ignorado e
documentado), `manage.py check`, `makemigrations --check` e a
suíte completa via `scripts/rodar_testes_completos.py` (todos os
módulos `aluno/tests*.py`; `manage.py test aluno` sozinho descobre
só parte). Sem segredo: testes usam `erpway.test_settings`.
Regra: **CI vermelho não deploya**, nem staging nem produção.

## Criar o staging (manual, uma vez)

1. Supabase: projeto novo só de staging; anotar host/usuário do
   Session pooler. Nunca reaproveitar o banco de teste local nem
   o de produção.
2. Render: New → Blueprint → este repositório. O blueprint cria
   somente `erpway-staging` (web, `plan: free`) +
   `erpway-staging-redis` (Key Value, `plan: free`). Se o painel
   pedir cartão, parar: algum serviço pago voltou ao blueprint.
3. Preencher no painel, só no staging: `DJANGO_SECRET_KEY` nova,
   `DJANGO_ALLOWED_HOSTS`/`DJANGO_CSRF_TRUSTED_ORIGINS` do domínio
   staging, `ERP_BASE_URL=https://<dominio-staging>`, `ERP_DB_*`
   do Supabase staging, `SUPABASE_*` staging, `MERCADO_PAGO_*` de
   **teste**, `ERP_PLATFORM_OWNER_USERNAMES`, chave 2FA nova,
   e-mail de teste. `REDIS_URL` vem do Key Value do blueprint.
4. Banco novo e vazio (Supabase recém-criado, sem tabela nenhuma)
   não entra no ritual: a pré-checagem classifica `parar` porque
   as tabelas vivas não existem. O caminho dele é o bootstrap,
   na mesma sessão de terminal do passo abaixo apontando para
   staging: `python manage.py bootstrap_banco_vazio` (simulação:
   prova o schema `public` vazio e mostra o plano, sem gravar) e
   depois `python manage.py bootstrap_banco_vazio --aplicar`,
   digitando a frase exata `CRIAR BANCO DO ZERO`. Ele cria as 9
   tabelas vivas base sem dado, roda `migrate --database=erp`
   (apps internos + aluno 0001–0016 na ordem), liga RLS sem
   policy e pós-checa `ja_aplicadas` com 15 de 15
   `plataforma_*`. Qualquer objeto já existente no `public`
   recusa o comando inteiro: banco com estrutura ou dado nunca
   é tocado pelo bootstrap. Se a pós-checagem não fechar, não
   rodar de novo por cima: apagar o banco novo no painel e
   recomeçar.
5. Migration em banco que já existe é ritual manual, porque
   `preDeployCommand` é pago e o free não tem shell/one-off job.
   Antes de publicar código que depende de schema novo: na
   máquina local, numa sessão de terminal apontando `ERP_DB_*`
   para o banco de **staging** (valores só no terminal/painel,
   nunca no chat), com `ERP_AMBIENTE=staging`,
   `ERP_BASE_URL=https://<dominio-staging>` e um `REDIS_URL`
   presente só para o boot fail-closed, rodar
   `python manage.py ritual_migrations` (simulação) e, conferido
   o plano, `python manage.py ritual_migrations --aplicar`
   digitando a frase exata. O ritual faz backup conferido fora
   do repositório e aplica com `--database=erp`. Cenário `parar`
   ou `pronto_registrar_internas` não entra na automação: parar
   e seguir o roteiro manual de
   `docs/fase1/aplicar-migrations.md`. Nunca rodar o ritual
   apontando para produção por engano: conferir o host de
   staging antes da frase de confirmação.
6. Deploy manual do staging no painel
   (`autoDeployTrigger: "off"`). O deploy não roda migration.
7. Criar o dono de staging também é comando local contra o banco
   de staging (sem shell no free), na mesma sessão de terminal
   do passo 5: `python manage.py criar_dono_plataforma`, depois
   ativar o 2FA pela tela do dono já no ar.
8. Seed demo (fake, idempotente), idem local contra staging:
   `python manage.py seed_demo_staging` (simula) e depois com
   `--aplicar --confirmo "SEED DEMO STAGING"`. Recusa em produção.

## Smoke depois de cada deploy de staging

Automático, sem credencial:

```bash
python scripts/smoke_staging.py https://<dominio-staging>
```

Confere `/healthz/` (ambiente staging, banco ok, cache
compartilhado), páginas públicas, estático 200 e redirect
HTTP→HTTPS. Manual, nesta ordem: login do dono com 2FA, convite
de responsável recebido na caixa de teste com link https, aceite,
login admin/instrutor/aluno, Pix de teste gerado e cancelado sem
pagar, importação pequena, restart do serviço mantendo a sessão
(prova C01). No free há um worker só: Redis compartilhado entre
workers só se prova em plano pago; aqui prova-se cache fora do
processo e a perda dele ao reiniciar o Key Value, sem perder
sessão nem dado do banco.

## Promover para produção

Produção não está neste blueprint. Quando for a hora: blueprint
e plano pagos próprios (web + Key Value persistente), CI verde no
commit, smoke de staging verde no mesmo commit e ritual de
backup conferido do banco de produção antes de qualquer
migration. Deploy de produção manual no painel.
Rollback: `docs/operacao/rollback.md`.

## E-mail no staging (Gmail API HTTPS)

SMTP é bloqueado no Render free (convite falhou com `OSError`).
O blueprint declara `ERP_EMAIL_BACKEND=gmail_api`; preencher no
painel, sem commitar valores: `ERP_GMAIL_CLIENT_ID`,
`ERP_GMAIL_CLIENT_SECRET`, `ERP_GMAIL_REFRESH_TOKEN` e
`ERP_EMAIL_FROM` (remetente da conta Gmail autorizada). App OAuth
externo em teste emite refresh token de vida curta (`invalid_grant`
depois): publicar o app (branding, home e privacidade públicas)
antes de gerar o token. Local continua SMTP como fallback.

Diagnóstico sem expor segredo nem endereço completo, numa sessão
de terminal com as variáveis do ambiente alvo (valores só no
terminal/painel, nunca no chat):

```text
python manage.py diagnostico_email --para <endereco-de-teste>
python manage.py diagnostico_email --para <endereco-de-teste> --enviar
```

Sem `--enviar` é simulação. Com `--enviar`, a saída mostra HTTP e
`message_id`/`thread_id` mascarados; o mesmo rastro mascarado vai
para o log do servidor em cada envio aceito. `message_id`
presente prova que a Gmail API aceitou a mensagem — chegada se
confere na caixa de entrada, no spam e no e-mail do responsável
cadastrado. HTTP 200 sem `id` não conta mais como enviado, e
recusa mostra só HTTP/código seguro, sem corpo da resposta.
