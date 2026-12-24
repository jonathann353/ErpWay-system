# Fase 1 — conexão ORM (alias `erp`)

A conexão PostgreSQL entra como alias separado `erp`, ao lado do
SQLite local (`default`). Sem as variáveis preenchidas, o alias não
existe e o sistema continua exatamente como antes: telas pelo
Supabase/API Flask, sessões no SQLite, testes com mocks. As
leituras ERP-only já usam o alias via `aluno/leituras_orm.py`
(ver `leituras-orm.md`), com fallback Supabase sem configuração.

## Preencher o `.env` local

No `.env` da sua máquina (nunca no repositório), usando os dados do
**Session pooler** do Supabase (Connect → Direct → Session pooler) e a
senha do banco que você resetou:

```env
ERP_DB_HOST=<host do Session pooler>
ERP_DB_PORT=5432
ERP_DB_NAME=postgres
ERP_DB_USER=<usuario do Session pooler>
ERP_DB_PASSWORD=<senha do banco>
ERP_DB_SSLMODE=require
ERP_DB_CONNECT_TIMEOUT=10
ERP_DB_CONN_MAX_AGE=60
```

`ERP_DB_CONN_MAX_AGE=60` reutiliza a conexão por até 60 segundos
(com health check e keepalive). Zero reabria TLS a cada consulta e
estourava o pooler em rajada. Leituras transitórias têm retry curto;
falha de conexão na revalidação vira tolerância de leitura com
snapshot recente ou 503, nunca 403/logout. Escrita não usa tolerância.

Instale a dependência nova e valide:

```bash
pip install -r requirements.txt
python manage.py validar_conexao_orm
python manage.py test aluno --settings=erpway.test_settings
python manage.py runserver
```

Esperado na validação: `Conexao ORM somente leitura OK: 10 tabelas
vivas encontradas.` O comando abre transação somente leitura, faz
`SELECT 1` e conta as tabelas vivas em `information_schema`; não
mostra host, usuário, senha nem dado de aluno. Se falhar, ele diz só
a classe do erro e o que conferir no `.env`.

Os testes usam `erpway.test_settings`, que remove o alias `erp` mesmo
com o `.env` preenchido: suíte nunca conecta no banco real.

## Limites desta etapa

- Não rode `migrate` por causa dos models espelho: eles são
  `managed=False` e as tabelas já existem. A baseline
  `0001_baseline_fase1` só registra o estado, sem DDL; o primeiro
  `migrate` de verdade segue `migrations-baseline.md`, em etapa
  própria e com backup antes.
- O alias não muda sessão nem autenticação: `default` continua
  SQLite até a etapa que migrar isso com validação própria.
- Senha do banco só no `.env` local e no gerenciador de senhas. Se
  ela vazar em log ou print, resetar no Supabase e atualizar o `.env`.
