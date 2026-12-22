# Fase 1 — exportar o DDL real do Supabase (roteiro)

Objetivo: gerar um arquivo **só com a estrutura** (schema) do banco
atual, sem nenhum dado e sem colar segredo em chat, para conferir o
inventário (`inventario-schema.md`) e só então criar os models.
Quem roda é Jonathan, na máquina dele, com a senha digitada só no
terminal dele.

## Antes

- Tenha o `pg_dump` instalado (vem com o PostgreSQL; confira com
  `pg_dump --version`). Se não tiver, instale as ferramentas de
  cliente do PostgreSQL ou use a alternativa pelo painel, abaixo.
- No painel do Supabase: **Project Settings → Database → Connection
  string → Session pooler**. Anote host, porta (5432), banco
  (`postgres`) e usuário (`postgres.<ref-do-projeto>`). A senha é a
  do banco, definida na criação do projeto; ela **não** vai para o
  chat nem para arquivo do repositório.
- Escolha uma pasta **fora dos repositórios**, a mesma do backup da
  Fase 0, por exemplo `E:\backup-erp\`.

## Comando (Git Bash ou PowerShell)

Troque os `<...>` pelos valores do painel. O `-W` faz o `pg_dump`
pedir a senha no terminal, sem ela aparecer no comando nem no
histórico:

```bash
pg_dump -h <host-do-session-pooler> -p 5432 -U postgres.<ref-do-projeto> -d postgres -W \
  --schema-only --schema=public --no-owner --no-privileges \
  -f /e/backup-erp/ddl-public-2026-12-22.sql
```

No PowerShell, o caminho do arquivo pode ser
`E:\backup-erp\ddl-public-2026-12-22.sql` e a quebra de linha é com
crase (`` ` ``) ou tudo numa linha só.

O que cada opção garante:

- `--schema-only`: só estrutura, **nenhuma linha de dado**.
- `--schema=public`: só o schema do sistema, sem os schemas internos
  do Supabase (`auth`, `storage` etc.).
- `--no-owner --no-privileges`: sem dono nem permissões, o arquivo
  fica limpo para versionar a conferência.

## Conferir antes de compartilhar

```bash
grep -c "CREATE TABLE" /e/backup-erp/ddl-public-2026-12-22.sql
grep -i "COPY \|INSERT INTO" /e/backup-erp/ddl-public-2026-12-22.sql
sha256sum /e/backup-erp/ddl-public-2026-12-22.sql
```

Esperado: a primeira contagem bate com o número de tabelas públicas
(10 do inventário, mais as que o código não referencia, se
existirem); a segunda busca **não encontra nada** (se encontrar,
pare: o arquivo tem dado e não deve ser compartilhado); o
`sha256sum` registra a impressão digital do arquivo conferido.

Abra o arquivo e confira visualmente que não há senha, chave nem
dado pessoal. DDL de estrutura não contém segredo, mas a conferência
é sua antes de enviar.

## Alternativa pelo painel

Sem `pg_dump`: no SQL Editor do Supabase dá para listar tabelas e
colunas com consultas a `information_schema`, mas isso não mostra
constraints, defaults e índices completos. Prefira o `pg_dump`; o
painel serve só para conferir host/usuário e, se preciso, redefinir
a senha do banco em **Project Settings → Database**.

## O que enviar de volta

- O arquivo `ddl-public-2026-12-22.sql` conferido (ou o caminho onde
  ele ficou, se preferir não anexar), e
- a saída dos três comandos de conferência acima (contagem, busca
  vazia e hash). Nada de senha, connection string ou log cru.

Com o DDL na mão, o pacote seguinte confere o inventário contra ele
e cria a conexão ORM e os models espelho, no mesmo ritmo: branch,
testes, você puxa e valida.
