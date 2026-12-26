# Fase 1 — Aplicar as migrations no PostgreSQL (roteiro seguro)

Roteiro para a etapa separada, com autorização própria, de aplicar
as migrations do app `aluno` no alias `erp`. Estado atual:
`aluno.0001` (baseline `managed=False`, sem DDL), `aluno.0002` (5
tabelas `plataforma_*`), `aluno.0003` (colunas da área do dono) e
`aluno.0004` (tabela `plataforma_vinculo_academia`, do convite do
responsável) **já aplicadas** no banco de teste; `aluno.0005`
(tabela `plataforma_convite_primeiro_acesso`, do convite de
aluno/instrutor do B02) gerada e **não aplicada** — ver a seção
da 0005 no fim.

## Por que a sequência antiga estava errada

A sequência anterior terminava em
`migrate --database=erp --fake-initial`. Simulação em PostgreSQL
efêmero (schema interno atual, sem tabelas `plataforma_*`) provou:

- Registros internos **completos** em `django_migrations`: funciona,
  mas o `--fake-initial` é desnecessário — só falta o app `aluno`.
- Registros internos **ausentes ou só com as iniciais**: o
  `--fake-initial` registra apenas as migrations *iniciais* cujas
  tabelas existem e **executa de verdade** as seguintes dos apps
  internos. Ele cria as tabelas `plataforma_*` e depois quebra em
  `contenttypes.0002`, que tenta remover a coluna
  `django_content_type.name`, já inexistente no schema atual.
  Resultado: aplicação pela metade.
- `migrate --plan` não avisa o que será fake: ele lista as
  operações como se fossem executar. Plano sozinho não prova
  segurança; quem classifica o cenário é a pré-checagem abaixo.
- `migrate` **sem** `--database=erp` (distraído, no SQLite local)
  não cria as tabelas da plataforma (o router bloqueia), mas marca
  `aluno.0002/0003` como aplicadas no `django_migrations` do SQLite.
  Nunca rode `migrate` sem `--database=erp` nesta etapa.

## Passo 0 — Pré-checagem somente leitura (não grava nada)

Na branch `fase1`, com o `.env` local preenchido:

```bash
python manage.py validar_conexao_orm
python manage.py preparar_migrations_fase1
python manage.py showmigrations --database=erp
python manage.py migrate --plan --database=erp
python manage.py sqlmigrate aluno 0001 --database=erp
python manage.py sqlmigrate aluno 0002 --database=erp
python manage.py sqlmigrate aluno 0003 --database=erp
```

Esperado:

- `validar_conexao_orm`: `Conexao ORM somente leitura OK: 10 tabelas
  vivas encontradas.`
- `preparar_migrations_fase1`: um destes cenários —
  `pronto_aluno`, `pronto_registrar_internas` ou `ja_aplicadas`.
  Se sair `parar`, **pare**: não rode `migrate` nenhum; guarde a
  saída (não contém segredo nem dado pessoal) e revise o cenário.
- `showmigrations`: no cenário `pronto_aluno`, só `aluno.0001/0002/
  0003` desmarcadas; no `pronto_registrar_internas`, tudo
  desmarcado.
- `migrate --plan`: no `pronto_aluno`, só as 3 do `aluno`.
  Qualquer `ALTER`/`DROP` em tabela existente no plano = parar.
- `sqlmigrate 0001`: só `(no-op)`. `0002`: só `CREATE TABLE`/
  `CREATE INDEX`/FK das 5 `plataforma_*`. `0003`: só `ADD COLUMN`
  em `plataforma_academia` e `plataforma_convite_academia`.

## Passo 1 — Backup completo novo, conferido

Sem backup conferido, sem `migrate`. No Git Bash, na pasta fora dos
repositórios, com host/usuário do Session pooler (os mesmos do
`.env` local; não cole valores no chat) e senha só pelo prompt:

```bash
cd /e/backups-erpway
PGDUMP="/c/Program Files/PostgreSQL/16/bin/pg_dump.exe"
PGRESTORE="/c/Program Files/PostgreSQL/16/bin/pg_restore.exe"
DB_HOST=<host do Session pooler, do .env local>
DB_USER=<usuario do Session pooler, do .env local>
export PGSSLMODE=require
"$PGDUMP" -h "$DB_HOST" -p 5432 -U "$DB_USER" -d postgres -W \
  -Fc --schema=public --no-owner --no-privileges \
  -f backup-antes-migrations-fase1.dump
ls -lh backup-antes-migrations-fase1.dump
"$PGRESTORE" --list backup-antes-migrations-fase1.dump | head -n 40
sha256sum backup-antes-migrations-fase1.dump
```

Esperado: arquivo com tamanho maior que zero, `pg_restore --list`
listando tabelas e dados do schema `public` (incluindo `aluno`,
`auth_user` e `django_migrations`) e um hash SHA-256 anotado. Se o
dump falhar, vier vazio ou a lista não abrir, parar aqui. O backup
contém dados: fica fora dos repositórios e não é compartilhado.

Limite honesto: `--list` prova que o arquivo abre e tem conteúdo;
restauração de verdade só se prova restaurando num banco
descartável, o que é etapa própria antes de produção.

## Passo 2 — Aplicação (só com autorização separada)

Conforme o cenário da pré-checagem, depois do backup conferido:

Cenário `pronto_aluno` — um comando só:

```bash
python manage.py migrate aluno --database=erp
```

Esperado: `aluno.0001` (no-op), `aluno.0002` e `aluno.0003`
aplicadas, nesta ordem, sem tocar em tabela existente.

Cenário `pronto_registrar_internas` — registrar as internas
(`--fake` só grava em `django_migrations`, sem DDL) nesta ordem
provada em simulação, conferindo cada saída, e só depois o aluno:

```bash
python manage.py migrate contenttypes --database=erp --fake
python manage.py migrate auth --database=erp --fake
python manage.py migrate admin --database=erp --fake
python manage.py migrate sessions --database=erp --fake
python manage.py showmigrations --database=erp
python manage.py migrate aluno --database=erp
```

Esperado: cada interna termina em `FAKED`; no `showmigrations`,
só `aluno.0001/0002/0003` desmarcadas antes do último comando.

Critérios de parada durante a aplicação: qualquer erro, qualquer
`ALTER`/`DROP` inesperado em tabela existente, ou saída diferente
da esperada. Não repita o comando por cima de um erro sem revisar:
anote a última migration aplicada no `showmigrations` e o erro
exato (sem segredos) antes de decidir.

## Passo 3 — Validação pós-aplicação

```bash
python manage.py preparar_migrations_fase1
python manage.py showmigrations --database=erp
python manage.py validar_conexao_orm
python manage.py test aluno --settings=erpway.test_settings
python manage.py runserver
```

Esperado: pré-checagem em `ja_aplicadas`, tudo marcado no
`showmigrations`, testes verdes e o aviso de migrations não
aplicadas some do `runserver`. No navegador:

1. `/dono/login/` com a conta separada do dono; a área abre sem o
   aviso de tabelas não aplicadas.
2. Cadastrar uma academia de teste e confirmar que o modal fecha; editar um
   dado errado e conferir o reflexo na lista.
3. Trocar o e-mail do responsável (convite antigo invalida, novo
   fica pendente), ligar/desligar um módulo e mudar o status com
   motivo; conferir tudo na auditoria.
4. Admin da academia continua recebendo 403 em `/dono/`; as três
   telas da academia, notificações e Pix (gerar e cancelar sem
   pagar) seguem como antes.

## Rollback honesto

- Voltar o app `aluno` para `0001`
  (`python manage.py migrate aluno 0001 --database=erp`) desfaz
  `0003` e `0002`: **apaga as 5 tabelas `plataforma_*` e todos os
  dados nelas** (academias, convites, auditoria). Provado em
  simulação: reaplicar depois recria as tabelas vazias.
- `migrate aluno zero --database=erp` também remove o registro da
  baseline; as tabelas vivas legadas não são tocadas (a baseline é
  `managed=False`).
- Os registros `--fake` das internas não têm DDL para desfazer;
  removê-los é apagar linhas de `django_migrations`, o que só faz
  sentido restaurando o backup.
- Se algo der errado no meio ou dados novos importarem, o caminho
  seguro é restaurar o backup do Passo 1 num banco limpo e
  reapontar o `.env` — não prometa reversão fina de schema com
  dados dentro.


## Migration 0004 — vínculo do responsável (pendente)

Depois de 0001–0003 aplicadas, a pré-checagem
`preparar_migrations_fase1` classifica o cenário como
`pronto_0004`: tabelas base presentes e só a `0004` pendente.
Aplicar continua sendo etapa separada, com autorização própria:

1. Backup completo novo e conferido (Passo 1 acima), fora dos
   repositórios.
2. Plano somente leitura:
   `python manage.py migrate --plan --database=erp` — esperado só
   `aluno.0004_vinculo_academia`. Qualquer `ALTER`/`DROP` em
   tabela existente = parar.
3. `python manage.py sqlmigrate aluno 0004 --database=erp` —
   esperado só `CREATE TABLE plataforma_vinculo_academia` e
   índices.
4. Só então, com autorização separada:
   `python manage.py migrate aluno --database=erp`
   (nunca sem `--database=erp`).
5. Validar: pré-checagem em `ja_aplicadas`, testes verdes, área do
   dono sem o motivo `migration_0004_pendente` e, com SMTP
   configurado no `.env` local, convite de academia de teste
   chegando e aceite criando o admin vinculado.

Rollback da 0004 (`migrate aluno 0003 --database=erp`) apaga a
tabela de vínculos e os vínculos nela; com vínculos reais, o
caminho seguro é restaurar o backup.


## Migration 0005 — convite de aluno/instrutor (pendente)

Depois de 0001–0004 aplicadas, a pré-checagem
`preparar_migrations_fase1` classifica o cenário como
`pronto_0005`: 6 de 7 tabelas `plataforma_*` presentes e só a
`0005` pendente. Aplicar continua sendo etapa separada, com
autorização própria:

1. Backup completo novo e conferido (Passo 1 acima), fora dos
   repositórios.
2. Plano somente leitura:
   `python manage.py migrate --plan --database=erp` — esperado só
   `aluno.0005_convite_primeiro_acesso`. Qualquer `ALTER`/`DROP`
   em tabela existente = parar.
3. `python manage.py sqlmigrate aluno 0005 --database=erp` —
   esperado só `CREATE TABLE plataforma_convite_primeiro_acesso`
   e índices.
4. Só então, com autorização separada:
   `python manage.py migrate aluno --database=erp`
   (nunca sem `--database=erp`).
5. Validar: pré-checagem em `ja_aplicadas` (7 de 7 tabelas),
   testes verdes e, com SMTP configurado no `.env` local,
   convite de aluno de teste chegando e aceite vinculando só
   aquele registro.

Rollback da 0005 (`migrate aluno 0004 --database=erp`) apaga a
tabela de convites de primeiro acesso e os convites nela; com
convites reais pendentes, o caminho seguro é restaurar o backup.
Desenho completo em
[`b02-primeiro-acesso-aluno-instrutor.md`](b02-primeiro-acesso-aluno-instrutor.md).


## Migration 0006 — isolamento entre academias (pendente)

Depois da `0005` aplicada, a pré-checagem classifica
`pronto_0006`: nenhuma coluna `academia_id` no domínio e só a
`0006` pendente. Com `0005` e `0006` pendentes juntas, o
cenário é `pronto_0005` e o plano mostra as duas, nesta ordem.
Qualquer coluna de tenant parcial = `parar`, sem `migrate`.

1. Backup completo novo e conferido (Passo 1 acima), fora dos
   repositórios.
2. Plano somente leitura:
   `python manage.py migrate --plan --database=erp` — esperado
   só `aluno.0005`/`aluno.0006` pendentes. Qualquer outro
   `ALTER`/`DROP` = parar.
3. `python manage.py sqlmigrate aluno 0006 --database=erp` —
   esperado o `ADD COLUMN academia_id` + FK + índice do convite
   de primeiro acesso. O DDL do domínio (coluna nullable, FK
   `ON DELETE RESTRICT`, índice por tabela e unicidade parcial
   de `codigo_origem`) roda via `RunPython` PostgreSQL e está
   descrito em
   [`b01-b03-b05-isolamento.md`](b01-b03-b05-isolamento.md).
4. Só então, com autorização separada:
   `python manage.py migrate aluno --database=erp`
   (nunca sem `--database=erp`). Reiniciar o servidor depois:
   o ORM só passa a filtrar/carimbar tenant com a coluna
   presente.
5. Backfill do legado, primeiro dry-run (só contagens):
   `python manage.py backfill_academia_legado --academia-id <id>`
   e, conferidas as contagens e com autorização,
   o mesmo comando com `--aplicar`. Idempotente; rodar de novo
   atualiza 0.
6. Validar: pré-checagem em `ja_aplicadas`, testes verdes,
   admin vinculado vendo só a própria academia e registro
   legado invisível para ele.

Rollback da 0006 (`migrate aluno 0005 --database=erp`) remove
colunas, FKs e índices de tenant — e com eles o isolamento e
os `academia_id` já preenchidos. Com academias reais, o
caminho seguro é restaurar o backup.

## Migrations 0007 e 0008 — 2FA e importador (pendentes)

Depois da `0006`, a pré-checagem classifica `pronto_0007`
(dois fatores do dono, B07) e, aplicada ela, `pronto_0008`
(importador/onboarding: `plataforma_lote_importacao`,
`plataforma_item_importacao` e
`plataforma_conferencia_cadastro`). Com várias pendentes
juntas, o cenário nomeia a primeira e o plano mostra todas,
nesta ordem. Tabela nova existindo sem registro, ou registro
sem tabela, é `parar`.

Mesmo ritual: backup novo conferido, `migrate --plan
--database=erp` e `sqlmigrate` conferidos (só `CREATE TABLE`/
índices das tabelas novas), autorização separada e
`python manage.py migrate aluno --database=erp`. Sem aplicar,
o 2FA do dono e o importador avisam que aguardam a migration
e nada é gravado.


## Migration 0010 — sobrenome do instrutor (pendente)

Aluno já tinha `sobrenome` no DDL real; instrutor ganha a
coluna `sobrenome text` (nullable) na `0010`. Depois da `0009`
aplicada, a pré-checagem classifica `pronto_0010`. Mesmo
ritual: backup novo conferido, plano conferido, autorização
separada e `python manage.py migrate aluno --database=erp`,
reiniciando o servidor depois. Sem aplicar, o sistema abre
normal, não seleciona a coluna e recusa sobrenome de
instrutor preenchido com aviso — nada se perde em silêncio.

## Migration 0011 — validade da avaliação (pendente)

Avaliação física ganha a coluna `validade_ate date` (nullable)
na `0011`; treino já tinha `data_final` como validade. Depois
da `0010` aplicada, a pré-checagem classifica `pronto_0011`.
Mesmo ritual: backup novo conferido, plano conferido,
autorização separada e
`python manage.py migrate aluno --database=erp`, reiniciando o
servidor depois. Sem aplicar, o sistema abre normal, não
seleciona a coluna e recusa salvar avaliação com validade
preenchida com aviso — nada se perde em silêncio.

## Migration 0012 — funil da aula experimental (pendente)

`aulas_experimentais` ganha `cod_aluno_convertido`,
`presenca_registrada_em`, `presenca_registrada_por` e
`convertida_em` (nullable) na `0012`. Depois da `0011`
aplicada, a pré-checagem classifica `pronto_0012`; quem ainda
está na `0010` vê `pronto_0011` e o mesmo
`migrate aluno --database=erp` aplica `0011` e `0012` em
sequência. Mesmo ritual: backup novo conferido, plano
conferido, autorização separada e reiniciar o servidor
depois. Sem aplicar, presença/falta já funciona pela coluna
`status` existente e converter visitante em aluno é recusado
com aviso — nenhum aluno nasce sem vínculo com a aula.

## Migration 0013 — foto de perfil e logo da academia (pendente)

Cria a tabela `plataforma_imagem` (foto de aluno, instrutor e
admin/responsável + logo da academia), com a imagem otimizada
gravada no banco — sem depender de disco efêmero. Tabela
separada de propósito: nenhuma consulta existente passa a
selecionar os bytes, listas só leem metadados e os bytes só
saem pela rota autenticada por papel/academia (o dono só vê o
logo; convite válido só vê o logo da academia do convite).
Depois da `0012` aplicada, a pré-checagem classifica
`pronto_0013`; quem está numa versão anterior vê o cenário da
primeira pendente e o mesmo
`python manage.py migrate aluno --database=erp` aplica tudo em
sequência. Mesmo ritual: backup novo conferido, plano e
`sqlmigrate aluno 0013` conferidos, autorização separada e
reiniciar o servidor depois (a disponibilidade da tabela é
detectada por processo). Sem aplicar, o sistema abre normal:
foto legada/iniciais e inicial da academia continuam, e
enviar/remover foto ou logo é recusado com aviso — nada é
gravado. Rollback depois de já haver foto/logo enviado apaga
as imagens junto com a tabela; com dados reais, o caminho
seguro é backup/restauração, não `migrate` para trás.

## Migration 0014 — sessões no PostgreSQL (pendente)

Cria `django_session` no alias `erp` (se ainda não existir) para
a sessão sobreviver a restart e ser compartilhada entre workers,
sem SQLite efêmero (C01 da auditoria de homologação). Depois da
`0013` aplicada, a pré-checagem classifica `pronto_0014`; mesmo
ritual: backup novo conferido, plano e `sqlmigrate aluno 0014`
conferidos, autorização separada e
`python manage.py migrate aluno --database=erp`. Sem aplicar, o
login não quebra: a sessão degrada para cookie assinado com
aviso em log, e o banco assume sozinho assim que a tabela
existir. Ao aplicar, sessões antigas do SQLite não migram:
todo mundo faz login de novo uma vez.

## Migration 0015 — anti-reuso do TOTP do dono (pendente)

Coluna `ultimo_passo_totp` em `plataforma_dois_fatores_dono`.
Com a `0014` aplicada, a pré-checagem classifica `pronto_0015`;
com a `0014` ainda pendente, `pronto_0014` aplica as duas no
mesmo `migrate aluno --database=erp`, depois do ritual de
sempre (backup conferido, plano, autorização do comando
exato). Antes dela o anti-reuso do TOTP degrada para o cache
compartilhado e nenhuma tela quebra.

## Ritual automatizado (um comando)

A sequência manual acima virou um comando só, com as mesmas
travas. Simulação é o padrão — lê o cenário, mostra o plano,
onde o backup nasceria e a frase de confirmação, sem gravar
backup e sem aplicar nada:

```bash
python manage.py ritual_migrations
```

Conferida a simulação, o ritual de verdade:

```bash
python manage.py ritual_migrations --aplicar
```

Ele faz, nesta ordem, parando na primeira falha sem aplicar
nada: pré-checagem (`preparar_migrations_fase1`), plano das
pendentes (trecho final exato da sequência, casando com o
cenário), backup `pg_dump -Fc` do alias `erp` para pasta fora
do repositório (padrão `backups-erpway` ao lado do repo;
`--backup-dir` ou `ERP_BACKUP_DIR` mudam, pasta dentro do repo
é recusada), conferência do backup (tamanho, SHA-256 e
`pg_restore --list` com `django_migrations` e `auth_user`),
confirmação digitada exata (ex.: `APLICAR MIGRATIONS 0014 0015
0016`), `migrate aluno --database=erp` e pós-checagem com a
mesma classificação, exigindo `ja_aplicadas`. Host, usuário,
banco e porta vêm de `ERP_DB_*`; a senha vai só no ambiente do
processo do `pg_dump`, nunca em argumento ou tela.

Cenário `parar` e `pronto_registrar_internas` (registro
`--fake` das internas) não entram na automação: param com o
motivo e seguem o roteiro manual acima. `ja_aplicadas` encerra
sem backup e sem migrate. Se o `migrate` falhar no meio, o
comando não repete por cima: confira
`showmigrations --database=erp` e o backup conferido antes de
decidir.

Windows, igual nos dois terminais (o comando é Python):

- Git Bash: `python manage.py ritual_migrations --aplicar`
- PowerShell: `python manage.py ritual_migrations --aplicar`

`pg_dump`/`pg_restore` são procurados no PATH, em
`ERP_PG_DUMP`/`ERP_PG_RESTORE` (caminho completo no `.env`
local) e em `Program Files\PostgreSQL\*\bin`. Sem ferramenta
ou sem backup conferido, nada é aplicado.

## Migration 0016 — dispositivo confiável e integridade (pendente)

Cria `plataforma_dispositivo_confiavel` e as constraints de
integridade multi-tenant (uniques por academia, checks e FKs
compostas, nascendo `NOT VALID`). Com `0014`/`0015` pendentes,
o cenário `pronto_0014` aplica as três no mesmo ritual:
simulação, backup conferido, frase
`APLICAR MIGRATIONS 0014 0015 0016` e pós-checagem em
`ja_aplicadas` (15 de 15 tabelas `plataforma_*`). Depois,
reiniciar o servidor e fazer login de novo (sessões antigas
não migram para o PostgreSQL).
