# Rollback (H09) — runbook

Deploy é manual e `autoDeployTrigger` está `off`: rollback também é
ato manual, nesta ordem. Objetivo: voltar ao último commit bom
sem perder dado.

## Código (sem migration nova no deploy ruim)

1. Render → serviço → Deploys → último deploy verde → **Rollback**
   (ou deploy manual do commit anterior, marcado por tag).
2. Smoke: `python scripts/smoke_staging.py <url>` (vale para
   produção trocando a expectativa de ambiente no `/healthz/`)
   e login de cada papel.
3. Registrar incidente: commit ruim, sintoma, hora do rollback.

## Com migration aplicada no deploy ruim

Migration não se desfaz com rollback de código. Antes de qualquer
deploy com migration em produção: backup conferido (ritual).
Se a migration quebrou:

1. Parar o serviço (suspender) para não gravar dado novo em
   schema quebrado.
2. Avaliar: correção para frente (migration nova) costuma ser
   mais segura que restaurar. Restaurar só se houver corrupção.
3. Restaurar o backup pré-deploy no banco (ensaio em
   `docs/operacao/backup-restore.md`), redeploy do commit
   anterior e smoke completo.
4. Comunicar academias afetadas com janela de dados perdidos
   (RPO do backup), sem esconder.

## Nunca

- Nunca `migrate` sem `--database=erp`.
- Nunca apagar banco/tabela como "rollback".
- Nunca deploy com CI vermelho para "testar em produção":
  staging existe para isso.
