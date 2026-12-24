# Fase 1 — Convite e primeiro acesso do responsável

O dono cadastra a academia na área do dono e o sistema convida o
responsável pelo contrato por e-mail. Ele abre o link, cria o
próprio usuário e senha e entra como **admin daquela academia**, já
pronta. O dono da plataforma continua separado: sem impersonação,
sem entrar na conta da academia.

## Fluxo

1. **Emissão** — cadastrar academia, trocar responsável/e-mail ou
   clicar em reenviar revoga o convite pendente anterior e emite um
   novo, válido por 7 dias. Só o hash do token fica no banco
   (`plataforma_convite_academia.token_hash`); o token cru só existe
   no link do e-mail — nunca em log, auditoria ou tela do dono.
2. **Envio** — acontece depois do commit da emissão, para o link
   nunca apontar para convite que sofreu rollback. Sucesso carimba
   `enviado_em`. Sem SMTP configurado, sem a migration `0004`
   aplicada ou com recusa do servidor de e-mail, o convite fica
   **envio pendente com o motivo** na área do dono e no checklist —
   nunca "enviado" fingido. Motivos: `smtp_nao_configurado`,
   `migration_0004_pendente`, `falha_no_envio`.
3. **Aceite** — `GET/POST /convite/<token>/`, tela pública na
   identidade grafite/amarelo. Mostra academia e papel; o
   responsável cria username e senha forte com confirmação.
   Link inválido, convite cancelado/expirado/já utilizado e
   academia suspensa/cancelada mostram erro claro sem criar conta.
   Username duplicado/reservado ao dono, senha fraca ou divergente
   também recusam sem consumir o convite. Tentativas repetidas são
   limitadas por token + IP (429).
4. **Consumo único transacional** — conta comum
   (`is_superuser=False`, `is_staff=False`, nunca dono), vínculo
   `plataforma_vinculo_academia` com papel `admin`, consumo do
   convite e auditoria gravam juntos ou nada grava. Dois cliques
   simultâneos não criam duas contas: a linha do convite é travada.
5. **Login** — o login da academia reconhece o admin vinculado e
   abre a dashboard. Academia suspensa/cancelada bloqueia login e
   operação do admin vinculado com mensagem clara. Admin vinculado
   recebe 403 em `/dono/`. Contas legadas sem vínculo seguem como
   antes nesta etapa.

Auditoria registra emissão, envio, falha de envio, reenvio,
cancelamento e aceite — sem token e sem senha.

## E-mail (SMTP por ambiente)

Nenhum segredo vai para o repositório. Variáveis (nomes apenas;
valores só no `.env` local/painel):

- `ERP_EMAIL_BACKEND` — padrão SMTP; `console` só para teste local
  (o e-mail, com o link, aparece no terminal — nunca em produção).
- `ERP_EMAIL_HOST`, `ERP_EMAIL_PORT` (padrão 587)
- `ERP_EMAIL_HOST_USER`, `ERP_EMAIL_HOST_PASSWORD`
- `ERP_EMAIL_USE_TLS` (padrão 1), `ERP_EMAIL_USE_SSL` (padrão 0)
- `ERP_EMAIL_TIMEOUT` (padrão 10)
- `ERP_EMAIL_FROM` — remetente; sem ele, envio fica pendente.
- `ERP_BASE_URL` — base pública do link (ex.:
  `https://erp.exemplo.com`); vazio usa o host do pedido do dono.

Usuário SMTP sem senha é configuração pela metade: o sistema não
tenta enviar e mostra o motivo. Nenhum e-mail real sai em teste
(backend em memória).

## Migration 0004 (gerada, não aplicada)

`aluno/migrations/0004_vinculo_academia.py` cria só a tabela
`plataforma_vinculo_academia` (usuário ↔ academia, papel, ativo) e
seus índices — `sqlmigrate` sem `ALTER`/`DROP` em tabela existente.
O router manda o model só para o alias `erp`.

Enquanto a `0004` não for aplicada no banco real, o convite é
emitido mas o envio fica pendente com o motivo
`migration_0004_pendente`, e a tela de aceite responde que o
primeiro acesso ainda não foi liberado. Aplicar é etapa separada,
com backup conferido, plano e autorização própria — ver
`aplicar-migrations.md` (cenário `pronto_0004` da pré-checagem
`preparar_migrations_fase1`).

## Limite honesto desta etapa

O vínculo amarra o admin à academia e o status da academia
(suspensa/cancelada) bloqueia o acesso dele, mas as tabelas de
domínio atuais (aluno, instrutor, treino, pagamentos...) ainda não
têm `academia_id`: o isolamento dos dados entre academias é o
pacote seguinte. Até lá, não vender como multi-tenant isolado.
Contas legadas sem vínculo preservam o comportamento atual.

## Validação local (sem aplicar a 0004)

```bash
git fetch origin
git checkout fase1
git pull
python manage.py test aluno --settings=erpway.test_settings
python manage.py check --settings=erpway.test_settings
python manage.py makemigrations --check --dry-run --settings=erpway.test_settings
python manage.py sqlmigrate aluno 0004 --settings=erpway.test_settings
python manage.py preparar_migrations_fase1
python manage.py runserver
```

Esperado: testes verdes, `No changes detected`, SQL da `0004` só
com `CREATE TABLE plataforma_vinculo_academia` e índices, e a
pré-checagem em `pronto_0004` (0001–0003 aplicadas). Na área do
dono, cadastrar/reenviar mostra o convite como envio pendente
aguardando a migration `0004`. **Não aplicar `migrate` nesta
etapa.**
