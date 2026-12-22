# Fase 1 — DDL real x inventário e código

Fonte: exportação somente de schema feita em 2026-12-22 pelo Session
pooler (`pg_dump --schema-only --schema=public --no-owner
--no-privileges`), conferida por contagem e hash antes do anexo:
24 `CREATE TABLE`, nenhum `COPY`/`INSERT INTO`. O arquivo bruto não
entra no repositório; este documento registra só estrutura e decisões.

## Classificação das 24 tabelas

| Grupo | Tabelas | Leitura |
|---|---|---|
| Vivas de domínio (9) | `aluno`, `instrutor`, `treino`, `exercicio`, `avaliacao_fisica`, `planos`, `pagamentos`, `aulas_experimentais`, `notificacoes` | Models espelho `managed=False` em `aluno/models_espelho.py` |
| Viva de autenticação (1) | `auth_user` | Sem model espelho, para não conflitar com `django.contrib.auth`; ver divergência `possui_pagamento` abaixo |
| Internas do Django (9) | `auth_group`, `auth_group_permissions`, `auth_permission`, `auth_user_groups`, `auth_user_user_permissions`, `django_admin_log`, `django_content_type`, `django_migrations`, `django_session` | Estrutura padrão do Django migrada um dia no Supabase; `django_session` existe, mas a sessão atual roda no SQLite local |
| Legadas (5) | `administrativo`, `agendamento_log`, `agendamentos`, `bloqueios_horario`, `messages` | Sem uso no código atual. Agenda antiga teve as rotas removidas na Fase 0 e as tabelas preservadas de propósito. Nada é apagado nesta etapa |

Total: 9 + 1 + 9 + 5 = 24. O inventário acertou as 10 vivas; o DDL
acrescenta as 9 internas e confirma as 5 legadas.

## Divergências relevantes

### Tipos e PKs

- Quase tudo é `integer`, não `bigint`: PKs de `aluno`, `instrutor`,
  `treino`, `exercicio`, `avaliacao_fisica`, `planos` e `auth_user`
  são `integer` com sequence/identity. `bigint` só em
  `aulas_experimentais`, `pagamentos`, `notificacoes` e legadas.
- `treino.cod_treino` tem sequence própria: o banco já gera a PK. A
  geração no cliente pela API é desnecessária e arrisca colisão;
  aposentar junto com a rota na Fase 4.
- `aluno.Cod_instrutor` e `aluno.Cod_plano` são `smallint` apontando
  para PKs `integer`. Funciona, mas limita a 32.767 instrutores/planos
  e o Django deriva o tipo da FK pela PK referenciada. Corrigir no
  banco novo, não com ALTER apressado no atual.
- Dinheiro e medidas: `planos.valor_mensal`, `planos.matricula`,
  `pagamentos.valor` e `avaliacao_fisica.meta` são `numeric` sem
  precisão/escala; `peso` é `numeric(5,2)`, `altura` `numeric(4,2)`,
  `imc` `numeric(5,2)`. `exercicio.carga` é `real` (float), o único
  ponto flutuante do domínio.
- Timestamps mistos: `planos.criado_em/atualizado_em` são
  `timestamp without time zone`; `aulas_experimentais`,
  `notificacoes`, `pagamentos`, `treino` e `auth_user` usam
  `timestamp with time zone`. Com `USE_TZ=True`, ler `planos` pelo ORM
  vai gerar aviso de datetime naive até padronizar.

### Colunas

- `aluno.status` é `varchar` sem limite e sem check: texto livre.
  Confirma os formatos circulando (`'true'`, `'false'`, null). Já
  `instrutor.status` é `boolean` nullable. Padronizar no banco novo;
  até lá, a normalização das telas continua sendo a fonte da verdade.
- `aluno` tem `sobrenome` (varchar) e `observacoes` (text), que o
  inventário já suspeitava. A foto é só `foto varchar(500)`; não
  existem `foto_url` nem `url_foto` — são nomes de apresentação que o
  código monta. `instrutor` não tem coluna de foto: o `foto_url` da
  tela do instrutor nasce sempre vazio.
- `instrutor.funcao`, `num_confef` e `telefone` são `NOT NULL`;
  `data_admissao` e `email` são nullable. Não há `sobrenome`.
- `planos` tem mais do que o código usa: `slug` único `NOT NULL`,
  `duracao_meses NOT NULL`, `condicoes`, `criado_em` e
  `atualizado_em`. Cadastro de plano que não preencha `slug` e
  `duracao_meses` quebra no banco, não na tela.
- `avaliacao_fisica.meta` é `numeric`, não texto: meta em palavras
  não cabe. `imc` é recalculado pelo trigger (abaixo), então o valor
  enviado pelo cliente é sobrescrito.
- `exercicio` não tem `nome_exercicio`, `repeticoes` nem
  `observacao`: as colunas são `exercicio`, `repeticao` e nenhuma de
  observação. A rota de atualização da API que aceita aqueles nomes
  escreve em colunas inexistentes. `concluido` é boolean nullable com
  default `false` (null continua possível) e `cod_treino` é nullable.
- `pagamentos`: a coluna do aluno chama-se `aluno` (FK para
  `aluno.cod_aluno`), `mp_payment_id` é único, `status` tem default
  `'pending'` e `data_pagamento` tem default `now()` — ou seja, Pix
  pendente já nasce com data de pagamento preenchida. Não usar essa
  coluna como prova de pagamento; quem manda é `status`.
- `aulas_experimentais.cod_instrutor` e `cod_plano_interesse` são
  `bigint` sem FK: instrutor/plano apagado não é barrado pelo banco.
- `auth_user` é a tabela padrão do Django (username varchar(150)
  único, `date_joined` com timezone) mais uma coluna extra:
  `possui_pagamento boolean DEFAULT false`, sem uso conhecido no
  código. Decidir na migração da autenticação: adotar, migrar ou
  descartar no banco novo.
- `notificacoes` bate exatamente com `docs/sql/notificacoes.sql`,
  incluindo check de papel e os dois índices.

### Constraints, FKs e índices

- `aluno.ID_auth` **não tem FK**; `instrutor.ID_auth` tem FK para
  `auth_user`. O vínculo do aluno é convenção manual, sem garantia do
  banco e sem unique nos dois lados: o mesmo `auth_user` pode estar
  ligado a vários alunos/instrutores. O cadastro por convite precisa
  nascer com FK + unique nos dois.
- `aluno.documento` tem três constraints unique redundantes
  (`aluno_cpf_key`, `aluno_documento_unique`,
  `aluno_unique_documento`) e `email` é único. Limpar a redundância
  no banco novo.
- FKs de domínio: `aluno -> instrutor/plano` sem ação de delete;
  `treino -> aluno/instrutor` com `RESTRICT`;
  `exercicio -> treino` sem ação e nullable;
  `avaliacao_fisica -> aluno CASCADE`, `-> instrutor SET NULL`;
  `pagamentos -> aluno` sem ação. Excluir aluno/instrutor continua
  sendo inativação na prática, o que combina com o produto.
- `instrutor` tem unique composto `(num_confef, nome, telefone)`.
- Índices de domínio só em `notificacoes` (2) e
  `treino(cod_instrutor, criado_em DESC)` (1). Colunas de FK como
  `exercicio.cod_treino`, `pagamentos.aluno` e `aluno.Cod_instrutor`
  não têm índice; criar no banco novo conforme as consultas do ORM.
- Legadas: `administrativo` não tem PK e guarda `password
  varchar(64)`; `messages` referencia aluno/instrutor como `text`;
  `agendamentos` tem unique `(cod_instrutor, data, hora)`. Ficam
  preservadas e fora dos models espelho.

### RLS, políticas e trigger

- RLS está ativado nas 24 tabelas e o DDL não traz nenhuma política
  (`CREATE POLICY` = 0). Sem política, papéis comuns da API
  (anon/authenticated) não leem nem escrevem; quem acessa hoje é a
  chave secret do servidor, que ignora RLS. A conexão ORM direta como
  usuário do banco também ignora RLS por ser dona das tabelas — por
  isso o isolamento entre academias precisa ser garantido no código
  (Fase 1/5), não delegado ao RLS atual.
- A exportação usou `--no-privileges`: grants não foram avaliados.
- Um único trigger: `trg_calcular_imc`, antes de insert/update em
  `avaliacao_fisica`, recalcula `imc = round(peso / altura^2, 2)`
  quando peso e altura não são nulos. Não há check de `altura > 0`:
  altura zero quebra a escrita com divisão por zero. Validar na
  entrada e adicionar check no banco novo.

## O que este pacote faz com isso

- Models espelho `managed=False` das 9 tabelas vivas de domínio,
  fiéis a colunas, nulidade, defaults, uniques, FKs, check e índices
  acima. `varchar` sem limite vira `TextField` e `numeric` sem
  precisão vira `DecimalField` amplo, que é como o Django representa
  esses tipos sem inventar limite.
- Nenhuma migration, nenhuma troca de leitura/escrita, nenhum ALTER
  no banco real. As correções de schema ficam para o banco novo e
  para as etapas seguintes, com contagem antes/depois.
