# Staging e CI (H08/H09) — roteiro

Staging é o ambiente igual ao de produção, mas de teste: mesmo
blueprint (`render.yaml`), banco/Supabase/Redis próprios, Mercado
Pago em credencial de teste e e-mail para caixa de teste. Serve
para provar deploy, migration, login, convite e Pix **antes** de
cliente real tocar. Nada aqui foi executado ainda: criar o serviço
é ato manual do Jonathan no painel do Render.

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
   `erpway-staging` + `erpway-staging-redis` e também declara
   `erpway-system` + `erpway-redis` (produção). Se ainda não for
   hora da produção, suspender/ignorar os de produção no painel.
3. Preencher no painel, só no staging: `DJANGO_SECRET_KEY` nova,
   `DJANGO_ALLOWED_HOSTS`/`DJANGO_CSRF_TRUSTED_ORIGINS` do domínio
   staging, `ERP_BASE_URL=https://<dominio-staging>`, `ERP_DB_*`
   do Supabase staging, `SUPABASE_*` staging, `MERCADO_PAGO_*` de
   **teste**, `ERP_PLATFORM_OWNER_USERNAMES`, chave 2FA nova,
   SMTP de teste. `REDIS_URL` vem do serviço Redis do blueprint.
4. Deploy manual do staging. O `preDeployCommand` roda
   `python manage.py migrate aluno --database=erp` no banco
   staging antes de o serviço novo receber tráfego.
5. Criar o dono de staging pelo shell do serviço:
   `python manage.py criar_dono_plataforma` e ativar o 2FA.
6. Seed demo (fake, idempotente):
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
pagar, importação pequena alternando pedidos (prova Redis entre
workers), restart do serviço mantendo a sessão (prova C01).

## Promover para produção

Só com CI verde no commit, smoke de staging verde no mesmo commit
e ritual de backup conferido do banco de produção. Deploy de
produção é manual no painel (`autoDeploy: false` nos dois).
Rollback: `docs/operacao/rollback.md`.
