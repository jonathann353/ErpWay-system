# Backup e restore — rotina e ensaio

Backup conferido e ensaio de restore têm comandos próprios, com
simulação por padrão e travas contra restaurar no banco errado:

```bash
python manage.py backup_banco            # simulação
python manage.py backup_banco --aplicar  # grava e confere
python manage.py ensaio_restore <backup.dump>            # simulação
python manage.py ensaio_restore <backup.dump> --aplicar  # frase exata
```

## O que cada comando garante

- `backup_banco`: `pg_dump -Fc` do alias `erp` para fora do
  repositório (`backups-erpway` ao lado dele, ou
  `--backup-dir`/`ERP_BACKUP_DIR`), conferência de tamanho,
  SHA-256 e `pg_restore --list` exigindo `django_migrations` e
  `auth_user`, parcial removido em falha. A saída mostra a origem
  mascarada e nunca senha ou URL com credencial.
  `--retencao-semanas 8` apaga só `backup-erp-*.dump` antigos da
  pasta padrão, mantendo sempre os 4 mais recentes. Sem a opção,
  nada é apagado.
- `ensaio_restore`: destino só pelas variáveis
  `ERP_RESTORE_DB_HOST`, `ERP_RESTORE_DB_NAME`,
  `ERP_RESTORE_DB_USER` e `ERP_RESTORE_DB_PASSWORD` (opcionais:
  `ERP_RESTORE_DB_PORT`, `ERP_RESTORE_DB_SSLMODE`,
  `ERP_RESTORE_AMBIENTE=ensaio`), preenchidas só no terminal ou
  em arquivo local ignorado pelo Git. Recusa destino igual à
  origem — inclusive o mesmo projeto Supabase alcançado por
  pooler ou direto —, ambiente de produção e destino não vazio
  (schema `public` provado vazio na simulação, antes da frase e
  de novo imediatamente antes de restaurar). `pg_restore` roda
  sem `--clean`, em transação única e com `--exit-on-error`,
  depois da frase exata `RESTAURAR EM BANCO DESCARTAVEL`.
  Pós-checagem: cenário `ja_aplicadas`, 17 de 17 tabelas
  `plataforma_*`, contagens agregadas sem dado pessoal, RPO
  (idade do dump) e RTO (restore + pós-checagem).

Nunca restaure por cima de staging, produção ou do banco local
existente. Se o restore falhar no meio, apague o projeto
descartável e recomece com outro vazio.

## Roteiro do ensaio com o staging (um passo por vez)

Na pasta do ERP, no terminal de sempre (Git Bash). O `.env`
principal volta ao lugar depois de cada troca, mesmo se o
comando falhar, porque o `;` separa as partes.

1. **Simular o backup do staging** (nada é gravado):

   ```bash
   mv .env .env.local.bak && cp .env.staging .env && python manage.py backup_banco; mv .env.local.bak .env
   ```

   Sucesso: origem mascarada do staging, destino
   `backups-erpway` fora do repo e `SIMULACAO`.

2. **Gravar e conferir o backup**:

   ```bash
   mv .env .env.local.bak && cp .env.staging .env && python manage.py backup_banco --aplicar; mv .env.local.bak .env
   ```

   Sucesso: caminho do `.dump`, `tamanho_bytes`, `sha256` e
   `entradas_no_dump` com `pg_restore --list OK`. Anote o nome
   do arquivo; a saída pode ser colada no chat.

3. **Criar o banco descartável**: no Supabase, projeto novo
   `erpway-restore-teste`, senha guardada só por você. Não
   rode bootstrap nem migration nele: ele precisa nascer vazio.

4. **Arquivo local do ensaio**: copie o `.env.staging` para
   `.env.restore-teste` (o Git ignora `.env.*`) e acrescente
   nele, com os valores do projeto descartável (Session
   pooler), somente estas variáveis:

   ```text
   ERP_RESTORE_DB_HOST=
   ERP_RESTORE_DB_PORT=5432
   ERP_RESTORE_DB_NAME=postgres
   ERP_RESTORE_DB_USER=
   ERP_RESTORE_DB_PASSWORD=
   ERP_RESTORE_DB_SSLMODE=require
   ERP_RESTORE_AMBIENTE=ensaio
   ```

   As `ERP_DB_*` continuam sendo as do staging: é contra elas
   que o comando prova que o destino é outro banco.

5. **Simular o restore** (conecta só para provar vazio):

   ```bash
   mv .env .env.local.bak && cp .env.restore-teste .env && python manage.py ensaio_restore "/e/backups-erpway/<arquivo>.dump"; mv .env.local.bak .env
   ```

   Sucesso: backup conferido, RPO, origem e destino mascarados
   diferentes, `Destino provado vazio` e `SIMULACAO`.

6. **Restaurar de verdade** no descartável:

   ```bash
   mv .env .env.local.bak && cp .env.restore-teste .env && python manage.py ensaio_restore "/e/backups-erpway/<arquivo>.dump" --aplicar; mv .env.local.bak .env
   ```

   Digite a frase exata quando pedir. Sucesso: pós-checagem
   `ja_aplicadas`, 17 de 17 `plataforma_*`, contagens de
   usuários/academias/alunos/instrutores/planos/pagamentos,
   RPO e RTO.

7. **Abrir o sistema no banco restaurado**: copie
   `.env.restore-teste` para `.env.restaurado` e, nele, troque
   `ERP_DB_HOST/NAME/USER/PASSWORD` pelos valores do projeto
   descartável e `SUPABASE_URL`/`SUPABASE_SECRET_KEY` pelos do
   mesmo projeto, para nada tocar o staging. Para entrar como
   dono, `ERP_2FA_ENCRYPTION_KEY` precisa ser a mesma do Render
   de staging (o 2FA restaurado foi cifrado com ela); copie do
   painel só para esse arquivo local, nunca para o chat.
   Depois:

   ```bash
   mv .env .env.local.bak && cp .env.restaurado .env && python manage.py preparar_migrations_fase1; mv .env.local.bak .env
   mv .env .env.local.bak && cp .env.restaurado .env && python manage.py runserver
   ```

   Confira `http://127.0.0.1:8000/healthz/`, login do dono em
   `/dono/login/` e uma tela de academia. Pare com Ctrl+C e
   restaure o `.env` principal: `mv .env.local.bak .env`.

8. **Encerrar**: apague o projeto `erpway-restore-teste` no
   Supabase, apague `.env.restore-teste` e `.env.restaurado` se
   não for repetir logo, e registre o resultado na tabela
   abaixo. Repita o ensaio a cada trimestre e antes de cobrar
   de academia real.

## Rotina e limites honestos

- Semanal, fora do provedor: `backup_banco --aplicar
  --retencao-semanas 8` apontando para o banco certo, com cópia
  do `.dump` fora desta máquina. Isso é rotina manual combinada,
  não agendamento automático.
- Backup diário/PITR do Supabase e agendamento entram quando o
  projeto de produção existir, no plano dele. Hoje não há
  backup agendado nem PITR provados; não prometer isso na venda.
- Segredos (`DJANGO_SECRET_KEY`, `ERP_2FA_ENCRYPTION_KEY`,
  credenciais de provedor) ficam fora do servidor, em
  gerenciador de senhas. Sem a chave 2FA, o 2FA do dono
  restaurado não abre.
- Código: GitHub é a cópia; release de produção marcada com tag
  anotada do commit deployado.

| Data | Dump de | RPO | RTO | Resultado |
|---|---|---|---|---|
| — | — | — | — | ainda não ensaiado no staging |
