# Fase 1 — inventário de schema a partir do código

Base: ERP `main` em `c0fc1a0` e API Flask `main` em `4d69a8f`, lidos em
2026-12-22. **Isto não é o DDL real.** É o que o código referencia:
tabelas, colunas, quem lê e quem escreve. Tipo marcado `[I]` é
inferido do uso; `[F]` é fato de arquivo versionado. Nenhum banco
real foi acessado para montar este inventário. O próximo passo é a
exportação do DDL real (ver `exportar-ddl-real.md`) e a conferência
deste inventário contra ele, divergência por divergência.

## Quem lê e quem escreve

| Tabela | ERP (Django, direto no Supabase) | API Flask | Observação |
|---|---|---|---|
| `aluno` | lê, atualiza, exclui/inativa | lê, insere | Ambos escrevem. A API não devolve todos os campos em todas as rotas; o ERP completa direto da tabela |
| `instrutor` | lê, insere, atualiza, exclui/inativa | lê | Escrita só no ERP |
| `treino` | lê, atualiza `conclusao` | lê, insere | Ambos escrevem, em colunas diferentes |
| `exercicio` | lê | lê, insere, atualiza | Escrita só via API |
| `avaliacao_fisica` | lê | lê, insere | Escrita só via API |
| `planos` | lê, insere, atualiza | — | Só ERP. O Pix lê `valor_mensal` daqui |
| `pagamentos` | lê, insere, atualiza | — | Só ERP. Correlação com o Mercado Pago por `mp_payment_id` |
| `auth_user` | lê, insere, atualiza hash | — | Só ERP. Login e cadastro atuais |
| `aulas_experimentais` | lê, insere | — | Só ERP |
| `notificacoes` | lê, insere, atualiza `lida` | — | Só ERP. DDL versionado em `docs/sql/notificacoes.sql` `[F]` |

Resumo: 10 tabelas vivas referenciadas; 5 só-ERP, 0 só-API e 5
compartilhadas (`aluno`, `instrutor`, `treino`, `exercicio`,
`avaliacao_fisica`). É nas compartilhadas que o contrato por campos
mais machuca hoje.

Fora do inventário, até prova do DDL: `django_session` e `messages`
(citadas em registros antigos, sem uso no código atual), a agenda
antiga da API (`agendamentos`/`bloqueios_horario`, rotas removidas na
Fase 0, tabelas preservadas) e o SQL antigo da API em
`tables_database/`, que diverge do banco real e não serve de fonte.
O SQLite local do Django guarda sessões; os models `Aula` e
`ProdutoAdmin` em `aluno/models.py` não têm migration nem uso nas
telas e não são fonte da verdade de nada.

## Colunas referenciadas e tipos inferidos

### `aluno`
`cod_aluno` bigint `[I]` (PK inferida), `nome` text, `sobrenome`
text, `documento` text (CPF/CNPJ só dígitos; uma rota da API devolve
como `cpf`), `email` text, `telefone` text, `Cod_instrutor` bigint
`[I]` (caixa mista), `Cod_plano` bigint `[I]`, `status` boolean/texto
(já circularam booleano, `'true'`/`'false'`, `'Ativo'`/`'Inativo'`,
1/0 e null), `data_nascimento` date `[I]`, `sexo` text, `foto` text
`[I]` (o código também tenta `foto_url`/`url_foto`; qual é a coluna
real, só o DDL diz), `ID_auth` bigint `[I]` (vínculo com
`auth_user.id`; nenhuma escrita no código, vínculo manual hoje).

### `instrutor`
`cod_instrutor` bigint `[I]` (PK inferida), `nome` text,
`num_confef` text, `telefone` text, `email` text, `funcao` text,
`status` boolean/texto, `ID_auth` bigint `[I]`, foto como em `aluno`
`[I]`.

### `treino`
`cod_treino` bigint `[I]` (PK gerada no cliente pela API, com sorteio
quando não vem — risco de colisão), `tipo_treino` text, `cod_aluno`
bigint, `cod_instrutor` bigint, `objetivo` text, `observacoes` text,
`data_inicio` date `[I]`, `data_final` date `[I]`, `dia_semana`
text, `conclusao` boolean (null tratado como falso),
`criado_em` timestamptz not null default now() `[F: docs/sql/treino-criado-em.sql]`.

### `exercicio`
`cod_exercicio` bigint `[I]`, `cod_treino` bigint, `exercicio` text
(nome), `serie` int `[I]`, `repeticao` int `[I]`, `intervalo` text,
`carga` numeric `[I]` (a API converte para float), `concluido`
boolean. A rota de atualização da API aceita `nome_exercicio`,
`repeticoes` e `observacao`, nomes que não batem com as colunas
lidas — divergência a confirmar no DDL.

### `avaliacao_fisica`
`id` bigint `[I]` (o ERP seleciona `id` para contar), `cod_aluno`
bigint, `cod_instrutor` bigint, `data_avaliacao` date `[I]`, `peso`
numeric `[I]`, `altura` numeric `[I]`, `imc` numeric `[I]` (vem
calculado do cliente), `meta` text, `observacoes` text.

### `planos`
`id` bigint `[I]` (PK com nome `id`, diferente do padrão `cod_*`),
`nome` text, `valor_mensal` numeric `[I]` (trafega como float no
código), `matricula` numeric `[I]`.

### `pagamentos`
`aluno` bigint (a coluna chama-se `aluno`, não `cod_aluno`), `email`
text, `valor` numeric `[I]`, `status` text (valores do Mercado Pago
em inglês convivendo com comparações em português), `mp_payment_id`
text (unicidade desconhecida), `qr_code` text, `qr_code_base64`
text, `criado_em` timestamptz `[I]` (usado em ordenação nas telas).

### `auth_user`
`id` bigint `[I]`, `username` text (unicidade conferida no cliente,
constraint desconhecida), `email` text, `password` varchar(255)
(hash forte, com migração transparente do SHA-256 antigo),
`is_superuser` boolean, `is_staff` boolean, `is_active` boolean,
`first_name` text, `last_name` text, `date_joined` timestamp `[I]`
(gravado sem timezone pelo cadastro atual). Os nomes são os do
`django.contrib.auth` `[I]`; se a tabela é a do Django migrada um
dia ou criada à mão, só o DDL diz.

### `aulas_experimentais`
`nome`, `email`, `telefone`, `tipo` text; `cod_plano_interesse` e
`cod_instrutor` bigint `[I]`; `data_aula` date `[I]`, `hora_aula`
time `[I]`, `objetivo`, `observacoes`, `status` text (`'agendada'`).
PK não referenciada no código.

### `notificacoes` `[F]`
DDL completo e confiável em `docs/sql/notificacoes.sql`: `id` bigint
identity PK, `destinatario_papel` text com check
(admin/instrutor/aluno), `destinatario_codigo` bigint, `tipo`,
`titulo`, `mensagem` text, `ator_papel`, `ator_codigo`, `ator_nome`,
`entidade`, `entidade_codigo`, `lida` boolean default false,
`lida_em` timestamptz, `criado_em` timestamptz default now(), dois
índices e RLS ativo. Sem FKs: vínculo é por convenção papel+código.

## Inconsistências que a Fase 1 precisa resolver

- Caixa mista de nomes (`Cod_instrutor`, `Cod_plano`, `ID_auth` ×
  `cod_aluno`) obriga `db_column` exato no ORM.
- `status` de aluno/instrutor com vários formatos e null; desconhecido
  nunca conta como ativo (regra já aplicada nas telas).
- `pagamentos.status` em dois idiomas; padronizar com contagem
  antes/depois.
- Dinheiro trafegando como float; no banco novo, `numeric` e
  `Decimal` no código.
- PK de `treino` gerada no cliente; no banco novo, identity do banco.
- `ID_auth` sem escrita no código: cadastro por convite faz o vínculo
  nascer junto, com FK e unique.

## O que só o DDL real responde

Tipos exatos, nulidade, defaults, constraints (FK, unique, check),
como cada PK é gerada, tabelas/colunas não referenciadas no código,
políticas RLS reais e índices existentes. Sem isso, nenhum model é
criado neste pacote — de propósito.
