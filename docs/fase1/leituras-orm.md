# Fase 1 — leituras ERP-only pelo ORM

Etapa seguinte à conexão validada: as leituras das tabelas que só o
ERP usa passam pelo ORM (alias `erp`, models espelho
`managed=False`), sem dual-write e sem trocar nenhuma escrita.

## O que migrou

| Leitura | Onde aparece |
|---|---|
| `planos` (lista e por id) | Dashboard admin/instrutor, plano atual do aluno e valor do Pix |
| `pagamentos` (todos, do aluno, recentes, por `mp_payment_id`) | KPIs/faturamento, perfil e página de pagamentos do aluno, relatório CSV, cancelar Pix, webhook e atualização de status |
| `notificacoes` (lista e contagem de não lidas) | Sino/polling das três telas, sempre só do destinatário |
| `aulas_experimentais` (agenda geral e do instrutor) | Dashboard admin e card do instrutor (só as aulas dele) |
| `auth_user` por username | Login e conferência de usuário existente no cadastro |

A camada é `aluno/leituras_orm.py`. Ela devolve listas/dicts no
mesmo formato que o PostgREST entregava (`aluno_id` volta como
`aluno`, `Decimal` como número, data/hora como texto ISO), então
nenhuma tela muda de comportamento por trocar a fonte.

Regras preservadas: papéis sem impersonação, mesmo valor em todas
as telas, status desconhecido nunca conta como ativo, pagamento
notifica só o admin (quem grava destinatários não mudou) e Pix
pelo valor do plano atual.

## Fallback

- Sem `ERP_DB_*` preenchidos, o alias `erp` não existe e cada
  leitura usa o caminho Supabase anterior, sem mudança visível.
- Com ORM configurado e erro na consulta, a falha é registrada só
  com a classe do erro e a leitura cai para o Supabase, que lê o
  mesmo banco: nunca dado velho em silêncio.
- Se ORM e Supabase falharem, vale a degradação que cada view já
  tinha (mensagem amigável/estado vazio), sem 500 novo.

## O que ainda não migrou

- Escritas: continuam onde estavam (Supabase para planos,
  pagamentos, notificações, agenda e `auth_user`; Mercado Pago
  para Pix; API Flask para aluno/instrutor/treino/exercício/
  avaliação). Nenhum dual-write foi criado.
- Tabelas compartilhadas com a API Flask (`aluno`, `instrutor`,
  `treino`, `exercicio`, `avaliacao_fisica`): leituras diretas de
  complemento e a API continuam como estão até a etapa própria.
- Sessão e autenticação do Django: `default` continua SQLite;
  `auth_user` é só lido pelo ORM, o hash migrado ainda é gravado
  pelo Supabase.

## Validar na sua máquina

```bash
cd /e/ErpWay-system
git checkout fase1
git pull
python manage.py validar_conexao_orm
python manage.py test aluno --settings=erpway.test_settings
python manage.py runserver
```

Com o `.env` preenchido como na etapa da conexão, conferir:
dashboard admin com faturamento e agenda, perfil do aluno com
plano/pagamentos e Pix no valor do plano, sino de notificações
nas três telas, agenda do instrutor só com as aulas dele e login
normal. Esperado: mesmos valores de antes da troca.

Não rode `makemigrations` nem `migrate`: os models espelho são
`managed=False` e nenhuma tabela muda nesta etapa.
