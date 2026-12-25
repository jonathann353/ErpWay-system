# Aula experimental: presença, falta e conversão

Funil único, o mesmo status no card, no modal, no KPI e na
notificação: **agendada → compareceu / faltou / cancelada →
convertida em aluno**.

## Quem faz o quê

- **Admin** agenda, marca presença/falta/cancelamento e
  converte o visitante em aluno.
- **Instrutor responsável** marca presença/falta/cancelamento
  só nas aulas dele, a partir da própria agenda.
- Quem marca avisa o outro lado: instrutor marca, admin é
  notificado; admin marca, instrutor é notificado. Conversão
  notifica o instrutor.
- Repetir o mesmo estado não duplica notificação nem
  auditoria. Corrigir presença↔falta é permitido e fica na
  auditoria (`aula_presenca_corrigida`). Convertida é
  terminal: presença não muda mais.

## Conversão

Modal pré-preenchido com nome, e-mail, telefone e objetivo
da aula; plano de interesse e instrutor da aula já vêm
selecionados, mas plano e instrutor continuam obrigatórios
(mesma regra do cadastro manual). Ao salvar: cadastro
criado, convite de primeiro acesso automático, aula
vinculada ao aluno (`cod_aluno_convertido`, migration
`0012`) e objetivo guardado nas observações do aluno.

Dedupe na academia por e-mail, telefone ou documento: já
existindo aluno, nada duplica — a aula vincula ao cadastro
existente e o popup diz isso.

## KPI

Admin vê o funil da academia e o instrutor o dele:
compareceram (compareceu + convertida), faltas, convertidas,
agendadas, taxa de presença sobre aulas resolvidas e taxa
de conversão sobre quem compareceu. Sem denominador, a tela
mostra "—", nunca 0% inventado.

## Pré-migration 0012

Sem aplicar a `0012`, presença/falta funciona pela coluna
`status` existente; converter é recusado com aviso honesto.
Aplicar é passo separado: backup conferido,
`preparar_migrations_fase1` esperando `pronto_0012` (ou
`pronto_0011`, que aplica as duas em sequência), autorização
e `migrate aluno --database=erp`, reiniciando depois.
