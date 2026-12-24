# Plano de melhorias: avisos de status e WhatsApp

## Regra atual (implementada)

Inativar ou reativar aluno/instrutor é uma transição de estado
com trilha única (`_avisar_transicao_status`):

- **Aluno inativado/reativado**: instrutor dele recebe
  notificação no sistema; aluno recebe e-mail com motivo e
  caminho para regularizar (falar com a administração ou com o
  instrutor). Se quem agiu não foi o admin (instrutor ou, no
  futuro, o sistema por inadimplência), o admin também recebe
  notificação no sistema.
- **Instrutor inativado/reativado**: instrutor recebe e-mail
  com motivo e caminho; admin recebe notificação no sistema
  quando não foi ele quem agiu.
- Excluir com vínculo (vira inativação) e excluir de verdade
  (encerramento) usam a mesma trilha.
- Salvar de novo com o mesmo status não duplica aviso.
- Falha de e-mail (SMTP ausente/recusa/sem e-mail válido) não
  desfaz o status nem some em silêncio: o popup do admin diz
  que o status mudou e que o aviso ficou pendente, com o
  motivo.
- O motivo pode ser informado no modal de edição
  ("Motivo da inativação/reativação"); sem motivo, o e-mail
  fala em alteração administrativa.

## Inadimplência futura

Quando a cobrança automática existir e o sistema inativar por
inadimplência, ela deve chamar a mesma trilha com
`origem='inadimplencia'` e o motivo financeiro: instrutor e
admin notificados no sistema, aluno avisado por e-mail com o
caminho de regularização. Nenhuma cobrança/inativação
automática foi inventada nesta etapa.

## Login sem enumeração

Toda recusa de login da academia responde o mesmo texto
("Usuário ou senha inválidos."), limpa a sessão e conta na
trava de força bruta: usuário inexistente, senha errada, conta
inativa, dono da plataforma no login errado, academia
suspensa/cancelada, admin revogado, aluno/instrutor inativo,
sem vínculo ou com vínculo duplicado. O motivo detalhado vai
para a pessoa pelo canal certo (e-mail de inativação, contato
com a academia), nunca pela tela de login.

## WhatsApp (melhoria futura, não implementado)

- Canal atrás de **feature flag por academia** e do plano
  SaaS, desligado por padrão.
- Só com **consentimento** registrado do titular (telefone
  confirmado, opt-in e opt-out), respeitando a LGPD.
- **Templates** aprovados no provedor para cada evento
  (inativação, reativação, vencimento, convite), sem texto
  livre fora da janela de conversa.
- **Custos** por mensagem do provedor repassados/precificados
  como módulo adicional; e-mail continua o canal padrão e o
  fallback quando o WhatsApp falhar ou não houver consentimento.
- Mesma trilha de transição: o WhatsApp entra como canal
  adicional do aviso, nunca como regra paralela.
