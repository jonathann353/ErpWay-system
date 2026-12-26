# Monitoramento e alertas (H09) — plano

O app já emite logs JSON mascarados e `/healthz/` honesto
(ambiente, banco, cache compartilhado; 503 em staging/produção
sem banco). Falta ligar isso a alerta que acorda alguém.

## Mínimo antes de produção

1. **Uptime:** monitor externo (ex.: UptimeRobot/Better Stack)
   batendo em `https://<dominio>/healthz/` a cada 1–5 min, com
   alerta por e-mail/WhatsApp se sair de 200 por 2 checagens.
2. **Erros:** error tracking (ex.: Sentry) com DSN por ambiente
   (`SENTRY_DSN`, a implementar quando a conta existir — não
   entra neste pacote para não adicionar dependência sem conta).
   Regra: sem dado pessoal no payload, mesmo padrão dos logs.
3. **Logs:** retenção no Render conferida; busca por
   `"level": "ERROR"` e por 503 repetido em `/notificacoes/`
   (sinal de banco transitório).
4. **Banco/Redis:** alertas do Supabase/Render para CPU, conexões
   e memória; revisão mensal de tamanho e de queries lentas.
5. **Alerta sintético de teste:** derrubar o staging de propósito
   (suspender o serviço) e confirmar que o alerta chega; registrar
   data aqui. Sem esse teste, monitoramento é teoria.

| Data | Teste | Resultado |
|---|---|---|
| — | — | ainda não executado |
