# Escritas ERP-only pelo ORM (Fase 1)

Etapa seguinte às leituras (`docs/fase1/leituras-orm.md`): as
escritas das tabelas que só o ERP escreve passam pelo ORM no alias
`erp`, via `aluno/escritas_orm.py`. Sem dual-write: cada escrita vai
para um caminho só. As escritas das tabelas compartilhadas com a
API Flask (`aluno`, `instrutor`, `treino`, `exercicio`,
`avaliacao_fisica`) migraram depois: ver
`escritas-compartilhadas-orm.md`.

## O que migrou

- `planos`: criar e editar no admin. O DDL real exige `slug` único
  e `duracao_meses`, que o formulário não pede: na criação o slug
  nasce do nome (com sufixo `-2`, `-3` se já existir, no caminho
  ORM) e a duração é mensal (1). Sem esses campos o insert atual
  seria recusado pelo banco, então eles também vão no fallback.
- `pagamentos`: registro do Pix gerado, atualização de status
  (webhook, admin, sincronização ao cancelar) e cancelamento local.
- `notificacoes`: gravação para os destinatários e marcar como
  lidas, sempre só as do próprio destinatário (admin é
  destinatário único com código nulo).
- `aulas_experimentais`: agendamento pelo admin.
- `auth_user`: cadastro e gravação do hash forte migrado no login.
  A coluna extra `possui_pagamento` não é escrita; vale o default
  do banco.

## Fallback sem duplicar

- Sem `ERP_DB_*` configurado: caminho Supabase atual, sem mudança
  visível.
- Com ORM configurado: a conexão é conferida antes de qualquer
  escrita (`ensure_connection`). Se não abre, nada foi tentado e o
  fallback Supabase grava no mesmo banco.
- Inserção que falha depois de começar **não** repete no Supabase:
  o resultado é ambíguo e repetir duplicaria Pix, notificação,
  agenda, plano ou usuário. A exceção sobe para o tratamento que a
  view já tinha (mensagem amigável, log sem dado pessoal).
- Atualizações idempotentes (status do pagamento, notificação
  lida, edição de plano, hash de senha) podem cair para o Supabase
  após falha: repetir leva ao mesmo estado final.
- O registro do Pix é idempotente pela chave única
  `mp_payment_id` (`get_or_create`): repetição após falha ambígua
  ou corrida com o webhook devolve o registro existente, sem
  sobrescrever status nem QR. Aprovado nunca volta a pendente por
  esta via.

## Pix e pagamento

- Valor continua vindo do plano vigente do aluno no servidor;
  nada do POST entra no cálculo.
- `data_pagamento` nasce nula no registro pendente: pendente não
  prova pagamento (o default `now()` do DDL é a divergência
  conhecida da comparação). Quem aprova (webhook/admin) carimba
  `data_pagamento`; os demais status não apagam carimbo existente.
- Cancelar continua só o próprio Pix pendente; aprovado não
  cancela; se o Mercado Pago já aprovou, o registro local
  sincroniza para o estado real sem fingir cancelado.
- Pagamento continua notificando só o admin, nunca o instrutor.
- Webhook repetido com o mesmo status não notifica de novo: a
  notificação só sai quando o status muda.

## Validação local segura

Com o `.env` já preenchido (sem compartilhar valores no chat):

```bash
git checkout fase1
git pull
python manage.py validar_conexao_orm
python manage.py test aluno --settings=erpway.test_settings
python manage.py runserver
```

Conferir, sem pagar Pix real:

1. Admin: editar um plano de teste e ver o valor refletir na tela
   do aluno; criar um plano de teste e conferir que ele aparece
   na lista (slug/duração são internos).
2. Admin: agendar aula experimental de teste para um instrutor e
   conferir na agenda do admin e só na tela daquele instrutor.
3. Sino: abrir as três telas, marcar notificações como lidas e
   conferir a contagem zerar só para aquele papel.
4. Aluno: gerar Pix (sem pagar), conferir valor igual ao plano,
   cancelar pelo botão e conferir status cancelado no
   faturamento do admin. Não precisa pagar para validar.
5. Login normal nas três telas; cadastro de usuário de teste só
   se quiser, lembrando que o vínculo aluno/instrutor só é
   automático no cadastro pelo admin com conta já existente
   (ver `escritas-compartilhadas-orm.md`).

Não rodar `makemigrations` nem `migrate`: os models espelho são
`managed = False` e nenhuma tabela muda nesta etapa.

## O que ainda não migrou

- Escritas e leituras compartilhadas: migraram nas etapas
  seguintes (`leituras-compartilhadas-orm.md` e
  `escritas-compartilhadas-orm.md`); a API Flask fica só fallback.
- Sessão/autenticação do Django (o alias `default` continua
  SQLite local; `auth_user` é lido/escrito pelo alias `erp`).
- Convite/primeiro acesso, isolamento entre academias e trilha de
  auditoria: etapas seguintes da Fase 1.
