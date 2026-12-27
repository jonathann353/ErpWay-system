# Produção WayGym — runbook de ativação

Estado: blueprint preparado em `render.producao.yaml`, **nada contratado**.
O staging gratuito segue em `render.yaml`, intocado. Domínio e INPI foram
adiados por orçamento e entram no fim, sem bloquear o resto.

## O que o blueprint declara

- Web pago (`starter`, conferir preço vigente no painel antes de assinar),
  sem dormir, healthcheck `/healthz/`, deploy manual (`autoDeployTrigger: "off"`).
- Key Value pago (`starter`) com persistência `journal-snapshot`, acesso só
  interno (`ipAllowList: []`), ligado ao web por `REDIS_URL`.
- Variáveis só por nome (`sync: false`): valores entram pelo painel do
  Render, nunca pelo git. `ERP_AMBIENTE=producao` faz o boot recusar
  subir sem Redis, sem `ERP_BASE_URL` https ou com debug ligado.

## Ordem de ativação (quando houver orçamento)

1. **Banco novo de produção** no Supabase, projeto separado de staging e do
   local. Com `.env` apontando para ele: `bootstrap_banco_vazio` em
   simulação, conferir que está vazio, aplicar com a frase exata e
   pós-checagem `ja_aplicadas`. Nunca reutilizar banco de staging/teste.
2. **Aplicar o blueprint** `render.producao.yaml` no Render e preencher as
   variáveis no painel com valores de produção: banco/Supabase novos,
   `DJANGO_SECRET_KEY` e `ERP_2FA_ENCRYPTION_KEY` novos e próprios.
3. **Endereço provisório**: sem domínio, usar o subdomínio `onrender.com`
   em `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` e
   `ERP_BASE_URL`. Healthz verde antes de qualquer convite.
4. **Dono de produção**: criar com `criar_dono_plataforma` apontando para o
   banco de produção, ativar 2FA com entrada própria no autenticador e
   guardar os códigos de recuperação fora do computador.
5. **E-mail de produção**: Gmail API com app publicado ou provedor
   transacional; provar com convite real de responsável chegando.
6. **Mercado Pago produção**: credenciais de produção só no painel,
   webhook de produção para `/webhook/`, Pix real pequeno gerado, pago e
   conferido (baixa, período estendido, notificação só ao admin).
7. **Backup agendado** do banco de produção com cópia fora do provedor e
   ensaio de restore em banco descartável antes da primeira academia.
8. **Monitoramento** no `/healthz/` de produção com alerta por e-mail e
   rollback conferido uma vez, como já provado no staging.
9. **Domínio e marca (final)**: registrar `waygym.com.br` e
   `gestaoway.com.br`, apontar DNS, trocar `ERP_BASE_URL`/hosts/CSRF,
   remetente de e-mail no domínio e protocolar WayGym no INPI
   (classes 9 e 42).
10. **Piloto assistido** com a primeira academia antes de venda aberta,
    com revisão jurídica dos textos de privacidade/termos.

## Regras que não mudam

- Migration nunca roda no deploy: ritual manual com backup conferido
  antes de publicar código que depende de schema novo.
- Credencial de teste nunca entra em produção e vice-versa.
- Deploy só manual, depois do CI verde, com rollback conhecido.
