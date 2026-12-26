# Backup e restore (H09) — rotina e ensaio

Hoje o backup é manual antes de migration (cultura provada).
Falta: agendamento, cópia fora do provedor e restore ensaiado.
Este documento é o plano; executar é ato do Jonathan nos painéis.

## Rotina proposta

- **Banco (Supabase):** ativar backup diário/PITR no plano do
  projeto de produção quando ele existir. Além disso, dump lógico
  semanal fora do provedor: `pg_dump -Fc` do alias `erp` para
  pasta fora dos repositórios, com `verificar_backup` (tamanho,
  SHA-256, `pg_restore --list`) e retenção de 8 semanas.
- **Segredos:** `DJANGO_SECRET_KEY`, `ERP_2FA_ENCRYPTION_KEY` e
  credenciais de provedor guardados fora do servidor (gerenciador
  de senhas). Sem a chave 2FA, o 2FA do dono não se recupera.
- **Código:** GitHub é a cópia; release de produção marcada com
  tag anotada do commit deployado.

## Ensaio de restore (antes de cobrar de academia real)

1. Criar banco PostgreSQL efêmero (projeto Supabase descartável
   ou Postgres local).
2. Restaurar o dump mais recente com `pg_restore` nele.
3. Apontar um ambiente local/staging descartável para esse banco
   (`ERP_DB_*`), rodar `preparar_migrations_fase1` e abrir
   `/healthz/`, login do dono e uma tela de academia.
4. Registrar data, duração (RTO) e idade do dump (RPO) neste
   arquivo, na tabela abaixo. Repetir a cada trimestre.

| Data | Dump de | RPO | RTO | Resultado |
|---|---|---|---|---|
| — | — | — | — | ainda não ensaiado |
