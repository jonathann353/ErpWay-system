# Checklist pré-deploy (Fase 6) — nada aqui foi executado

Só executar com decisão explícita de publicar. Ordem importa:
banco e backup antes de código no ar.

## Banco e migrations
- [ ] Backup novo fora dos repositórios + `verificar_backup`
      (tamanho, SHA-256 anotado, `pg_restore --list` abrindo).
- [ ] Ensaio de restauração em banco efêmero de teste.
- [ ] `preparar_migrations_fase1` (somente leitura) classificou
      o cenário; se `parar`, parar.
- [ ] Plano revisto e autorização explícita para aplicar
      `0005`–`0009` com
      `python manage.py migrate aluno --database=erp`.
- [ ] Backfill do legado (`backfill_academia_legado`, dry-run
      antes) e conferência de isolamento entre academias.
- [ ] Banco novo de produção criado (o atual é de teste, com
      dados fake) ou decisão registrada de reaproveitar.

## Ambiente (valores só no painel, nunca no git)
- [ ] `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY` longa e nova,
      `DJANGO_ALLOWED_HOSTS` e `DJANGO_CSRF_TRUSTED_ORIGINS`
      do domínio real.
- [ ] `ERP_DB_*`, `SUPABASE_*`, `MERCADO_PAGO_*` (incl.
      `MERCADO_PAGO_NOTIFICATION_URL` pública) preenchidos.
- [ ] `ERP_PLATFORM_OWNER_USERNAMES` só com o dono;
      `ERP_2FA_ENCRYPTION_KEY` guardada fora do servidor.
- [ ] `REDIS_URL` para cache compartilhado entre workers.
- [ ] SMTP (`ERP_EMAIL_*`, `ERP_BASE_URL` pública) e convite
      real de teste recebido.
- [ ] `ERP_PRIVACIDADE_CONTATO_EMAIL` publicado e textos
      revistos juridicamente antes da venda.
- [ ] `DJANGO_HSTS_PRELOAD=1` só com HTTPS estável no domínio.
- [ ] Túnel local fechado e `DJANGO_ALLOW_TUNNEL` desligado.

## Código e serviço
- [ ] Merge da `fase1` decidido e feito; suíte completa verde
      no commit que vai ao ar.
- [ ] `collectstatic` no build (WhiteNoise) e página abrindo
      com CSS/imagens em produção.
- [ ] `/healthz/` respondendo 200 e ligado ao health check.
- [ ] Webhook do Mercado Pago cadastrado na URL pública e Pix
      de teste gerado/cancelado sem pagar; depois, pagamento
      real pequeno conferido de ponta a ponta.
- [ ] Logs JSON sem dado pessoal/segredo conferidos no painel.
- [ ] API Flask antiga: logs sem chamadas do ERP, serviço
      suspenso, chaves revogadas e repositório arquivado.

## LGPD e operação
- [ ] Privacidade/termos revisados juridicamente; canal do
      encarregado respondendo.
- [ ] Exportação do titular e solicitação de exclusão
      testadas com conta de teste em produção.
- [ ] `retencao_dados` em dry-run revisado; `--aplicar` só com
      decisão registrada.
- [ ] Rotina de backup agendada fora do servidor + verificação
      periódica com `verificar_backup`.
