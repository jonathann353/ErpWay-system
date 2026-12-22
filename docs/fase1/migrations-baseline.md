# Fase 1 — Migrations baseline (sem aplicar nada no banco)

A branch `fase1` ganhou a primeira migration do app `aluno`:
`aluno/migrations/0001_baseline_fase1.py`. Ela registra no código o
estado atual dos models, para as próximas tabelas (academia,
convite, auditoria, flags) nascerem como migrations normais a partir
de uma base conhecida. **Nada foi aplicado no banco**: nenhum
`migrate` rodou contra o Supabase, e esta etapa não pede nenhum.

## O que a baseline contém

- 11 `CreateModel`, todos com `managed=False`: os 9 models espelho
  das tabelas vivas (`aluno`, `instrutor`, `treino`, `exercicio`,
  `avaliacao_fisica`, `planos`, `pagamentos`, `aulas_experimentais`,
  `notificacoes`) e os 2 models legados sem uso nas telas e sem
  tabela no DDL real (`Aula`, `ProdutoAdmin`, que ganharam
  `managed=False` neste pacote para a baseline não inventar as
  tabelas `aluno_aula`/`aluno_produtoadmin`).
- Como tudo é `managed=False`, o SQL da baseline é vazio. Prova
  reproduzível, sem conectar em banco nenhum:

  ```bash
  python manage.py sqlmigrate aluno 0001 --settings=erpway.test_settings
  # BEGIN; ... (no-op) x11 ... COMMIT;
  ```

  Nenhum `CREATE TABLE`, `ALTER TABLE`, `DROP` ou `CREATE INDEX`.
  Há teste automatizado disso (`MigrationsBaselineTests`), junto de
  `makemigrations --check --dry-run` sem mudanças pendentes.
- Limite conhecido do autodetector do Django: em models
  `managed=False`, ele omite FKs, constraints e índices do estado da
  migration. A fonte da verdade dessas relações continua sendo
  `aluno/models_espelho.py` (fiel ao DDL de
  `comparacao-ddl-real.md`). Virar um espelho para `managed=True`
  um dia **não** é só trocar a flag: exige revisão com
  `SeparateDatabaseAndState`, porque o autodetector tentaria
  adicionar colunas que já existem. Isso é decisão do banco novo,
  não desta baseline.
- `auth_user` continua fora: é o model do `django.contrib.auth`, e
  a coluna extra `possui_pagamento` segue registrada na comparação
  do DDL, sem migration própria por enquanto.
- As 5 tabelas legadas (`administrativo`, `agendamento_log`,
  `agendamentos`, `bloqueios_horario`, `messages`) continuam fora
  dos models e preservadas no banco. Nada é apagado nesta etapa.

## O que NÃO rodar ainda

- **Não rode `migrate`** (nem no `default`, nem com
  `--database=erp`) só por causa desta baseline. As telas não
  precisam: leituras e escritas já passam pelo ORM nos models
  espelho, e a sessão continua no SQLite local.
- Não gere migration nova mexendo nos models espelho sem revisão:
  qualquer alteração neles precisa ser conferida contra o DDL real
  antes de virar migration.

## Estratégia para o primeiro `migrate` de verdade (etapa futura)

Quando a primeira tabela nova nascer (migration `0002` em diante,
models `managed=True`), a aplicação no PostgreSQL segue esta ordem,
em etapa própria e com validação do Jonathan:

1. **Backup antes**: `pg_dump` completo (schema + dados) para fora
   dos repositórios, com hash conferido — mesmo cuidado do roteiro
   de `exportar-ddl-real.md`. Sem backup conferido, sem `migrate`.
2. Conferir o plano sem aplicar:
   `python manage.py migrate --plan --database=erp`.
3. Aplicar com `--fake-initial`:
   `python manage.py migrate --database=erp --fake-initial`.
   As tabelas internas do Django (`auth_*`, `django_*`) já existem
   no Supabase, então as migrations iniciais delas são apenas
   registradas como aplicadas, sem recriar nada. A baseline do
   `aluno` é no-op em DDL de qualquer forma; o único efeito é o
   registro em `django_migrations`.
4. Pré-requisito a decidir nessa etapa: **database router**. Hoje
   não há router; `migrate` sem `--database` aplicaria no SQLite
   local. Antes da `0002`, definir como as tabelas novas são
   roteadas para o alias `erp` (ou unificar o `default`), para
   nenhuma tabela de produto nascer no banco errado.

Rollback desta etapa é só reverter o commit: como nada foi aplicado
em banco nenhum, não há schema para desfazer.

## Validação local (sem migrate)

```bash
git checkout fase1
git pull
python manage.py validar_conexao_orm
python manage.py test aluno --settings=erpway.test_settings
python manage.py check --settings=erpway.test_settings
python manage.py makemigrations --check --dry-run --settings=erpway.test_settings
python manage.py sqlmigrate aluno 0001 --settings=erpway.test_settings
python manage.py runserver
```

Esperado: testes verdes, `No changes detected`, SQL da baseline só
com `(no-op)` e as três telas exatamente como antes. Não rodar
`migrate`.
