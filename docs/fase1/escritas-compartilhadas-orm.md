# Escritas compartilhadas pelo ORM — Fase 1

Etapa seguinte às leituras compartilhadas
(`leituras-compartilhadas-orm.md`). As escritas das tabelas
compartilhadas com a API Flask — `aluno`, `instrutor`, `treino`,
`exercicio` e `avaliacao_fisica` — passam pelo ORM (models espelho
`managed=False`, alias `erp`), via `aluno/escritas_orm.py`. Com isso,
com o ORM configurado e funcionando, nenhuma leitura nem escrita do
caminho normal acorda a API Flask no Render: ela fica só como
fallback, para ser aposentada na Fase 4.

## O que migrou

- `aluno`: cadastro pelo admin, edição (admin, instrutor só nos
  alunos dele, aluno só nos dados de contato dele) e
  excluir-ou-inativar. Status grava no formato único da coluna
  varchar (`'true'`/`'false'`), o mesmo que as telas já interpretam;
  desconhecido continua "Sem status", nunca ativo. Campo vazio de
  edição não apaga dado.
- `instrutor`: cadastro e edição pelo admin e
  excluir-ou-inativar. `num_confef`/`telefone`/`funcao` são
  `NOT NULL` no DDL mas opcionais no formulário: vazio grava texto
  vazio, nunca `None` recusado pelo banco.
- `treino`: criação pelo instrutor com a PK gerada pela sequence
  do banco (o sorteio no cliente que a rota antiga exigia fica só
  no fallback), `criado_em` carimbado na criação e sincronização
  de `conclusao` no escopo do aluno.
- `exercicio`: criação em lote (um insert só) e marcar concluído.
  Conclusão continua definitiva — a escrita só liga `concluido`,
  nunca desliga — e agora o filtro é pelo aluno dono do treino:
  conhecer o código de um exercício alheio não permite marcá-lo.
- `avaliacao_fisica`: salvar avaliação do aluno do próprio
  instrutor, com `meta` vazia como `None` (coluna numeric) e
  peso/altura barrados se não forem maiores que zero, antes da
  escrita (o trigger de IMC divide pela altura).
- Excluir aluno/instrutor: exclui de verdade só sem vínculo; com
  treinos, pagamentos ou avaliações ligados, inativa e avisa, sem
  apagar histórico — o mesmo comportamento de antes.

## Vínculo `ID_auth`

- Cadastro de aluno/instrutor pelo admin vincula a conta
  (`auth_user`) quando ela já existe e o vínculo é inequívoco:
  e-mail igual (sem diferenciar maiúsculas), conta ativa comum
  (não admin/staff) e ainda não ligada a nenhum aluno/instrutor.
  `ID_auth` explícito, quando informado por um fluxo interno,
  também é gravado.
- Conta nunca é inventada e cadastro público **não** vincula só
  pelo e-mail digitado: sem verificação de e-mail/convite, isso
  permitiria registrar o e-mail de outra pessoa e tomar o cadastro
  dela. Por isso o cadastro público continua podendo gerar conta
  órfã (autentica, mas não está vinculada como aluno/instrutor) até
  o fluxo de convite/primeiro acesso da Fase 1. Registros antigos
  sem vínculo também continuam manuais até lá.

## Fallback sem duplicar

- Sem `ERP_DB_*` configurado: cada escrita usa exatamente o
  caminho anterior (API Flask ou Supabase direto), sem mudança
  visível além da normalização de status/campos vazios acima.
- Com ORM configurado: a conexão é conferida antes de qualquer
  escrita. Se não abre, nada foi tentado e o fallback grava no
  mesmo banco.
- Inserção que falha depois de começar (aluno, instrutor, treino,
  lote de exercícios, avaliação) **não** repete no fallback: o
  resultado é ambíguo e repetir duplicaria registro. A exceção
  sobe para a mensagem amigável que a view já tinha.
- Atualizações idempotentes (edição, marcar concluído,
  sincronização de conclusão, excluir-ou-inativar) podem cair para
  o caminho anterior após falha: repetir leva ao mesmo estado.
- A lista de exercícios é validada inteira antes de gravar
  qualquer item, para item inválido não deixar metade no treino
  nem no caminho ORM nem no fallback.

## Uso restante da API Flask e do Supabase direto

Só como fallback, quando o ORM não está configurado ou a conexão
não abre antes da escrita:

- API Flask: `POST /inserir/aluno`, `POST /criar/treino/aluno`,
  `POST /criar/exercicio/treino`,
  `POST /avaliacao/do/instrutor/<id>` e
  `PUT /atualizar/exercicio/<id>`, além das rotas GET de leitura
  listadas em `leituras-compartilhadas-orm.md`.
- Supabase direto: edição/exclusão de aluno e instrutor, cadastro
  de instrutor e sincronização de `treino.conclusao`, além dos
  fallbacks das tabelas ERP-only (`escritas-orm.md`).

Remover rotas e o cliente Supabase é a Fase 4, quando o fallback
for aposentado junto com a API.

## O que não mudou

- Papéis sem impersonação: admin gere da área dele, instrutor só
  os alunos dele, aluno só o dele; pagamento continua notificando
  só o admin; notificações de cada escrita mantêm os mesmos
  destinatários de antes.
- Nenhuma migration: models espelho seguem `managed=False`.
  Não rodar `makemigrations` nem `migrate`.
- Convite/primeiro acesso, isolamento entre academias, trilha de
  auditoria e sessão/autenticação do Django no banco principal:
  etapas seguintes da Fase 1.

## Validação local segura

```bash
cd /e/ErpWay-system
git checkout fase1
git pull
python manage.py validar_conexao_orm
python manage.py test aluno --settings=erpway.test_settings
python manage.py runserver
```

Com o `.env` já preenchido (`ERP_DB_*`), usando dados de teste:

1. **Admin**: cadastrar aluno de teste vinculado a um instrutor e
   a um plano; conferir na lista, no sino do instrutor e no perfil
   do aluno (plano/valor iguais). Editar nome/plano/instrutor e
   conferir o reflexo nas outras telas. Cadastrar instrutor de
   teste (pode deixar Confef/telefone vazios) e editar.
2. **Admin**: excluir um aluno de teste sem vínculos (some da
   lista) e tentar excluir um com treino/pagamento (deve inativar
   e avisar, sem apagar histórico).
3. **Instrutor**: criar treino para um aluno dele e adicionar
   exercícios; conferir no perfil do aluno com GIF. Salvar
   avaliação e conferir no perfil/gráfico do aluno.
4. **Aluno**: marcar um exercício como concluído (não deve deixar
   desmarcar), conferir o sino do instrutor/admin e, ao concluir
   todos, o treino como concluído. Gerar Pix sem pagar, conferir
   o valor do plano e cancelar pelo botão.
5. **Login** nas três contas caindo na tela certa de cada papel.
   Se cadastrar aluno/instrutor com o e-mail de uma conta já
   existente e ainda não vinculada, o login dessa conta deve cair
   direto na tela dela.

Esperado: mesmos valores e mensagens de antes, abertura e
escritas sem depender da API Flask acordar.
