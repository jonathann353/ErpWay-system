# B01 + B03 + B05 — Isolamento entre academias, revogação e fallback

Pacote da Fase 1 que fecha os achados B01 (admin vinculado via
dados de todas as academias), B03 (troca de responsável não
revogava o admin anterior) e B05 (fallback Supabase/API podia
contornar o isolamento). Migration `0006` gerada e **não
aplicada**; aplicar é etapa separada, com backup conferido,
plano e autorização própria (ver `aplicar-migrations.md`).

## Desenho do isolamento (B01)

- Toda tabela viva do domínio ganha `academia_id` nullable:
  `aluno`, `instrutor`, `planos`, `pagamentos`, `notificacoes`,
  `aulas_experimentais`, `treino`, `exercicio`,
  `avaliacao_fisica` — e o convite de primeiro acesso ganha FK
  `academia`. Nullable é transição: `NOT NULL` só numa migration
  posterior, depois do backfill conferido.
- `aluno`, `instrutor` e `planos` ganham também
  `codigo_origem`/`lote_importacao_id` nullable, com unicidade
  parcial `(academia_id, codigo_origem)` onde o código existe —
  base da importação futura, sem importador ainda.
- O tenant da requisição nasce **só no servidor**
  (`aluno/tenant.py`, contexto por requisição): admin pelo
  `VinculoAcademia` ativo da sessão; aluno/instrutor pelo
  `academia_id` do registro vinculado no login; dono da
  plataforma nunca entra em dado de academia. Formulário e URL
  nunca definem tenant; `academia_id` vindo de formulário é
  descartado na escrita.
- Toda leitura/escrita do domínio filtra ou carimba o tenant:
  listas, KPIs e gráficos da dashboard, CSV/PDF, id direto
  (403/404 sem vazar existência), edição/exclusão, planos, Pix
  (criar/cancelar/status), webhook no tenant do pagamento,
  notificações, agenda de aulas experimentais,
  treino/exercício/avaliação e convites. Criação carimba o
  tenant da sessão; relação cruzada (aluno de A com instrutor
  ou plano de B, treino/exercício/avaliação cruzados) é
  recusada antes de gravar.
- Buscas paralelas da dashboard propagam o contexto de tenant
  para as threads; sem isso a busca leria sem escopo.

## Legado sem academia (transição)

- Registro com `academia_id` nulo é **invisível** para admin,
  aluno ou instrutor vinculados (fail closed).
- Sessão legada sem academia (admin antigo, aluno/instrutor de
  registro ainda sem `academia_id`) opera só no escopo nulo:
  enxerga o legado e **nunca** dado de academia vinculada. É o
  que mantém a academia atual funcionando antes do backfill,
  sem abrir a porta para a segunda academia.
- Admin sem vínculo ativo para a academia da sessão perde a
  sessão na hora, com mensagem clara (ver B03).
- Backfill: `python manage.py backfill_academia_legado
  --academia-id <id>` é dry-run por padrão (só contagens, sem
  dado pessoal, nada gravado). Aplicar exige `--aplicar`,
  nomeando a academia destino; atualiza só registros nulos,
  transacional e idempotente (rodar de novo atualiza 0).
  Backup conferido antes, e só depois de `0005`/`0006`
  aplicadas. Convites de primeiro acesso sem academia entram
  no mesmo backfill.

## Revogação e revalidação (B03)

- Trocar responsável ou e-mail do responsável na área do dono
  revoga os vínculos de admin anteriores (com auditoria) ao
  emitir o novo convite.
- Revogação manual na área do dono: aba "Responsável e
  convite", botão "Revogar admin", modal padrão com
  confirmação; auditada.
- A cada requisição de academia, o middleware revalida: conta
  ativa (`is_active`), academia operante (suspensa/cancelada
  bloqueia admin, instrutor e aluno), vínculo de admin ativo
  e, com ORM configurado, registro de aluno/instrutor ainda
  vinculado, ativo e na mesma academia. Sessão revogada cai
  na hora; conta desativada volta ao login.

## Fallback sem contornar tenant (B05)

- ORM é o caminho normal. Fallback Supabase/API só entra sem
  ORM ou em erro de leitura, e o resultado passa por pós-filtro
  de tenant: linha de outra academia — ou sem `academia_id`
  quando a sessão é vinculada — é descartada. Selects parciais
  do fallback incluem `academia_id` para o pós-filtro poder
  provar o tenant.
- Escrita em fallback carimba `academia_id` do tenant e as
  views conferem o registro no escopo antes de escrever
  (editar/excluir/plano/agenda/cadastro com relação cruzada
  param com 403 ou mensagem, sem gravar).
- A API Flask não conhece tenant: o que ela devolve sem
  `academia_id` não serve operação de academia vinculada
  (fecha, sem vazar e sem duplicar escrita). No escopo legado
  ela continua servindo como antes.
- Exercício concluído continua definitivo em todo caminho:
  nenhum fallback desmarca; caminho que não prova o tenant não
  executa a escrita.
- O que morreu: fallback como atalho sem escopo. O que restou:
  fallback de leitura/escrita do mesmo banco, sempre
  pós-filtrado/carimbado, e a API Flask só para o escopo
  legado. Aposentar o fallback de vez é etapa posterior, com
  o ORM provado em produção.

## Migration 0006 (gerada, não aplicada)

- `SeparateDatabaseAndState`: o estado declara os campos nos
  models espelho `managed=False`; o banco recebe DDL revisado.
- Convite de primeiro acesso: `ADD COLUMN academia_id` + FK +
  índice (DDL padrão do Django).
- Domínio (SQL PostgreSQL revisado, só no alias `erp`): por
  tabela, `academia_id bigint` nullable, FK para
  `plataforma_academia(id)` com `ON DELETE RESTRICT` e índice;
  em `aluno`/`instrutor`/`planos`, `codigo_origem varchar(80)`,
  `lote_importacao_id bigint` e índice único parcial
  `(academia_id, codigo_origem) WHERE codigo_origem IS NOT
  NULL`. Reverso remove índices, FKs e colunas.
- `sqlmigrate aluno 0006` mostra a parte do convite; o DDL do
  domínio roda via `RunPython` (PostgreSQL) e está descrito
  acima e no arquivo da migration. Antes de aplicar, a
  pré-checagem classifica `pronto_0006` (0005 aplicada, nenhuma
  coluna de tenant) e para com `parar` em qualquer estado
  parcial.
- Antes da `0006` aplicada, o ORM detecta a ausência da coluna
  e não filtra/carimba no banco: o isolamento no banco só
  ativa depois de aplicar `0005` + `0006`, reiniciar o servidor
  e rodar o backfill. Código publicado sozinho **não** isola o
  banco real.

## Limites honestos

- Nada foi provado contra o banco real: testes usam SQLite
  efêmero e Supabase/API falsos, com duas academias completas.
- `academia_id` nullable até o backfill + migration posterior
  de `NOT NULL`; até lá, o escopo legado existe por desenho.
- Contas legadas já vinculadas continuam vinculadas; o
  diagnóstico de vínculos do B02 segue valendo.
- Trial/flags (B04), Pix duplicado (B06) e produção/2FA (B07)
  continuam abertos, na ordem combinada.

## Roteiro único de validação noturna (sem aplicar migration)

Na pasta do ERP, branch `fase1`:

```bash
git pull
python manage.py test aluno.tests aluno.tests_b01 aluno.tests_b02 aluno.tests_convite aluno.tests_dono --settings=erpway.test_settings
python manage.py check
python manage.py makemigrations aluno --check --dry-run
python manage.py sqlmigrate aluno 0005
python manage.py sqlmigrate aluno 0006
python manage.py preparar_migrations_fase1
python manage.py runserver
```

Esperado: 194 testes verdes, `No changes detected`,
`sqlmigrate` só com o DDL descrito, pré-checagem em
`pronto_0005` (0005 e 0006 pendentes, nesta ordem) e o aviso de
migrations não aplicadas no `runserver` podendo citar o SQLite
local — o banco `erp` é a referência. **Não aplicar `0005` nem
`0006` nesta validação**: aplicação é passo separado, com
backup conferido fora dos repositórios, plano, autorização
explícita e `migrate aluno --database=erp` (nunca sem
`--database=erp`), seguido de reinício e backfill dry-run.

No navegador, sem aplicar nada:

1. `/register/` segue "Acesso por convite"; login das três
   telas e do dono como antes.
2. Dashboard do admin abre com os dados atuais (escopo legado)
   e KPIs coerentes.
3. Área do dono: aba "Responsável e convite" mostra o botão
   "Revogar admin" com modal de confirmação (não confirmar em
   academia real de teste sem querer revogar de verdade).
4. Botão Convite em aluno/instrutor segue avisando que aguarda
   a migration `0005`, sem enviar e-mail.
