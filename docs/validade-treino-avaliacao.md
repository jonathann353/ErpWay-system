# Validade de treino e avaliação física — estudo de caso

## Problema

Treino e avaliação nasciam sem prazo combinado: o aluno não sabia
quando o treino expira, o instrutor não tinha fila de renovação e
o admin não enxergava pendência nem evolução agregada. Notificar
"seu treino expira" sem validade gravada seria texto sem dado.

## Decisão

- **Treino**: a validade é `treino.data_final`, coluna que já
  existia no DDL real. O formulário passa a chamá-la de
  "Validade do treino" e ela vira obrigatória em treino novo,
  nunca antes da data de início.
- **Avaliação**: ganha `avaliacao_fisica.validade_ate` na
  migration `0011` (nullable), obrigatória em avaliação nova e
  sempre depois da data da avaliação. É a data até quando a
  avaliação vale antes da próxima.
- **Legado sem validade** é estado honesto `sem_validade`
  ("Sem validade definida", pendente definir), nunca vigente por
  omissão. Conta separado no KPI para a academia regularizar.
- **Estados** (uma regra em `aluno/dominios/core/validade.py`,
  todas as telas): `vigente`, `vencendo` (7 dias ou menos,
  incluindo hoje), `vencido`, `sem_validade`.
- **Histórico preservado**: treino/avaliação novos não apagam os
  anteriores; KPI e avisos consideram só o último de cada aluno,
  e a evolução compara a última avaliação com a anterior
  (alunos com histórico e variação média de peso).

## Quem vê o quê

- Aluno: validade e estado no card "Seu treino" e na última
  avaliação; notificação em segunda pessoa ("Seu treino expira
  em 3 dia(s) (data)", "Você recebeu uma nova avaliação física").
- Instrutor: validade obrigatória ao criar; KPI dos alunos dele
  (vencendo/vencidos/sem validade, histórico de evolução);
  notificação nomeando o aluno.
- Admin: KPI da academia (treinos e avaliações
  vencendo/vencidos/sem validade, alunos com histórico). Admin
  não recebe notificação de vencimento: quem age é aluno e
  instrutor.

## Avisos sem spam

A varredura roda no polling de notificações, com trava de
30 minutos por destinatário e dedupe por tipo + entidade +
data de validade: cada validade avisa uma vez vencendo e uma
vez vencida. Renovar a data gera aviso novo na próxima janela.
Só o último treino/avaliação de cada aluno avisa; histórico
antigo vencido não vira spam.

## Pré-migration 0011

Sem aplicar a `0011`, o sistema abre normal, não seleciona
`validade_ate` e recusa salvar avaliação com validade
preenchida com aviso — nada se perde em silêncio. Aplicar é o
ritual de sempre: backup conferido, pré-checagem
`pronto_0011`, autorização e
`python manage.py migrate aluno --database=erp`.
