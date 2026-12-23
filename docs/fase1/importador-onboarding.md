# Importador assistido e onboarding

Implantação da primeira academia, venha ela de outro sistema
ou do papel, sem inserção direta no banco e sem migração de
senha.

## Fluxo do importador (admin da academia)

1. Baixar o modelo CSV em **Importação** (menu do admin) ou
   preparar um XLSX com abas `instrutores`, `planos` e
   `alunos`. No CSV, a coluna `tipo` diz o que cada linha é.
2. Enviar a planilha: a **prévia** valida tudo sem gravar —
   erros por linha/campo (duplicado por CPF, e-mail, telefone
   ou `codigo_origem`, plano/instrutor ausente, valor/data
   inválidos, limite do plano) e pendências do cadastro
   mínimo do papel (nome, telefone, plano, valor, vencimento,
   status), que entram e completam depois.
3. Confirmar: a mesma validação roda de novo e a gravação é
   **transacional em lote rastreável** (academia, ator, data,
   hash do arquivo, contagens). Cada registro nasce com
   `codigo_origem`, `lote_importacao_id` e `academia_id`.
   Reimportar a mesma planilha é idempotente: quem já existe
   pelo `codigo_origem` não duplica nem é sobrescrito.
4. Conferência da virada no lote: alunos ativos, soma das
   mensalidades, vencimentos dos próximos 7 dias e dívidas
   abertas declaradas. Financeiro entra como situação inicial
   (próximo vencimento e dívida conhecida), sem histórico
   inventado.
5. **Desfazer lote** só enquanto os registros criados não
   tiverem movimentação própria (pagamento, treino, avaliação,
   login criado, conferência movimentada). Com movimentação,
   recusa explicando; correção passa a ser registro a
   registro, com auditoria.

Limites: arquivo até 2 MB e 5.000 linhas; o arquivo é
descartado após o processamento (fica só o hash). Trial
vencido somente leitura e limite de alunos do plano valem na
importação. Sessão legada sem academia não importa, e o dono
da plataforma não importa por impersonação.

Acesso de aluno/instrutor importado nasce pelo convite de
primeiro acesso (B02), nunca por senha migrada nem vínculo
automático por e-mail. Aluno sem e-mail nasce com e-mail
placeholder `@pendente.erpway.local`, marcado como pendência,
até completar o cadastro.

## Onboarding e fila de conferência

- No primeiro acesso, aluno e instrutor completam o próprio
  cadastro em **Meu cadastro**, sem travar o uso: essencial
  primeiro, pular o resto com lembrete.
- Dado sensível novo (CPF, telefone, e-mail) não sobrescreve
  o confirmado: fica pendente na conferência até o admin
  validar, com autor e data.
- Fila: `pendente → completado → OK do instrutor → validado`.
  O instrutor dá OK ou sinaliza divergência só nos alunos
  dele, pelo card/fila **Conferência** (plano e treino, o que
  ele conhece). O admin valida em lote os completos com OK e
  sem divergência, e trata sinalizados um a um: resolver
  devolve para o OK do instrutor, devolver volta ao aluno.
  Admin não valida sinalizado sem resolver/devolver.

## Migration 0008

`0008_importacao_onboarding` cria `plataforma_lote_importacao`,
`plataforma_item_importacao` e
`plataforma_conferencia_cadastro`. Gerada e **não aplicada**:
sem ela, as telas avisam que aguardam a migration e nada é
gravado. Aplicar é o passo separado de sempre — backup
conferido, plano, autorização e
`python manage.py migrate aluno --database=erp`, na sequência
`0005 → 0006 → 0007 → 0008` que a pré-checagem
`preparar_migrations_fase1` reconhece (`pronto_0008`).
