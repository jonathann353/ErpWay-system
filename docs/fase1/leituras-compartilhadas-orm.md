# Leituras compartilhadas pelo ORM — Fase 1

Etapa seguinte às leituras e escritas ERP-only
(`leituras-orm.md` e `escritas-orm.md`). As leituras das tabelas
compartilhadas com a API Flask — `aluno`, `instrutor`, `treino`,
`exercicio` e `avaliacao_fisica` — passam pelo ORM (models espelho
`managed=False`, alias `erp`), no mesmo formato que as telas já
recebiam da API Flask ou do Supabase direto.

## O que migrou

Nova parte compartilhada em `aluno/leituras_orm.py`:

- `aluno`: lista do admin/gráficos/relatório CSV, aluno por código
  (perfil, plano atual, pagamentos, PDF), alunos do instrutor
  (só os vinculados a ele), alunos de um plano (notificação de
  edição de plano) e vínculo `ID_auth` no login.
- `instrutor`: lista do admin/perfil, linha por código e vínculo
  `ID_auth` no login, já com e-mail e status reais da tabela.
- `treino` + `exercicio`: treinos do aluno com exercícios no
  formato da antiga rota de detalhes (perfil e endpoint JSON),
  treinos do instrutor (contador, gráfico da semana e últimos),
  último treino por aluno, exercício por código e exercícios do
  treino (conclusão definitiva e sincronização de `treino.conclusao`).
- `avaliacao_fisica`: avaliações do aluno (perfil, listagem e PDF),
  avaliações do instrutor (contador, mês e últimas) e contagem por
  instrutor no admin, sem o teto de 1.000 linhas do select anterior.
- Guardas de escopo (`aluno_do_instrutor`, `treino_do_instrutor`) e
  leituras auxiliares de linha/mapa por ids também leem pelo ORM.

Normalização de formato: FKs voltam com o nome de coluna que as
telas já usavam (`Cod_instrutor`, `Cod_plano`, `ID_auth`,
`cod_aluno`, `cod_treino`), `Decimal` volta como número e
data/hora como texto ISO. Status continua interpretado num lugar
só: desconhecido/nulo é "Sem status" e nunca conta como ativo.
Aluno sem treino ou sem avaliação devolve lista vazia, não erro.

## Fallback

- Sem `ERP_DB_*` configurado: cada leitura usa exatamente o
  caminho anterior (API Flask ou Supabase direto), sem mudança
  visível.
- Com ORM configurado e erro na consulta: registra só a classe do
  erro e cai para o caminho anterior, que lê o mesmo banco —
  nunca dado velho em silêncio. Se os dois falharem, vale a
  degradação que cada tela já tinha (mensagem amigável/estado
  vazio, sem 500 novo).
- Com ORM configurado e funcionando, nenhuma leitura acorda a API
  Flask no Render: o cold start sai do caminho de abertura das
  três telas. O retry de leitura (`_api_get`) continua existindo
  só para o fallback.

## Rotas de leitura da API Flask sem uso no caminho principal

Continuam existindo na API e só são chamadas no fallback:

- `GET /listar/aluno`
- `GET /listar/instrutor`
- `GET /busca/aluno/<id>`
- `GET /detalhes/treino/aluno/<id>`
- `GET /alunos/do/instrutor/<id>`
- `GET /avaliacoes/do/aluno/<id>`

Removê-las da API é etapa posterior, quando o fallback for
aposentado junto com a API Flask (Fase 4).

## O que não mudou

- Escritas compartilhadas continuam onde estavam, sem dual-write:
  cadastro de aluno, criar treino/exercício, salvar avaliação e
  marcar exercício concluído seguem na API Flask; edição/exclusão
  de aluno e instrutor, cadastro de instrutor e sincronização de
  `treino.conclusao` seguem no Supabase direto, como já estavam.
- Papéis sem impersonação: admin gere da área dele, instrutor só
  vê os alunos dele, aluno só vê o dele; pagamento continua
  notificando só o admin; exercício concluído continua definitivo.
- Nenhuma migration: models espelho seguem `managed=False`.
  Não rodar `makemigrations` nem `migrate`.

## Validação local

```bash
cd /e/ErpWay-system
git checkout fase1
git pull
python manage.py validar_conexao_orm
python manage.py test aluno --settings=erpway.test_settings
python manage.py runserver
```

Com o `.env` já preenchido (`ERP_DB_*`), conferir:

1. **Primeiro acesso**: deixar a API Flask sem uso por alguns
   minutos e abrir a dashboard do admin — alunos, instrutores,
   faturamento e agenda já com dados, sem recarregar e sem esperar
   a API acordar.
2. **Admin**: contagens de ativos/inativos iguais às de antes
   (aluno sem status não entra em nenhuma), carga e avaliações por
   instrutor, relatório CSV e PDFs de aluno e instrutor.
3. **Instrutor**: só os alunos dele, status/foto/último treino,
   gráfico da semana, agenda só com as aulas dele.
4. **Aluno**: perfil com plano/pagamentos, treino do dia com
   exercícios e GIF, avaliações e gráfico, Pix no valor do plano
   (gerar sem pagar e cancelar pelo botão).
5. **Login** nas três contas (admin, instrutor e aluno) caindo na
   tela certa de cada papel.

Esperado: mesmos valores de antes da troca, abertura sem depender
do cold start da API Flask.
