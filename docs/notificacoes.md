# Notificações: quem recebe o quê

Regra: recebe quem precisa agir ou ter ciência. O ator nunca
recebe a própria, tenant e papel isolam, e pagamento notifica
só o admin, nunca o instrutor.

| Evento | Recebe | Não recebe |
|---|---|---|
| Aluno completou cadastro | Instrutor dele | Admin (entra depois do OK) |
| Instrutor deu OK | Admin | Aluno, instrutor |
| Instrutor sinalizou divergência | Admin e aluno | — |
| Admin resolveu divergência | Instrutor | Aluno |
| Admin devolveu cadastro | Aluno e instrutor | — |
| Admin validou cadastro | Titular e, se aluno, instrutor | — |
| Instrutor completou cadastro | Admin | — |
| Instrutor/admin avisou pendência | Aluno/instrutor pendente | Admin/instrutor |
| Treino, exercício, avaliação | Aluno | Admin |
| Exercício/treino concluído | Instrutor | Admin |
| Aluno novo vinculado | Instrutor | — |
| Admin editou aluno | Aluno e instrutor(es) | — |
| Instrutor editou aluno | Aluno | Admin |
| Aluno editou o próprio contato | Instrutor dele | Admin |
| Plano editado | Alunos do plano | Instrutor |
| Aula experimental agendada | Instrutor | — |
| Pix gerado/cancelado/aprovado/status | Admin | Instrutor, aluno |
| Primeiro acesso aceito | Admin e, se aluno, instrutor | O próprio |
| Exclusão LGPD solicitada | Admin | — |
| Exclusão LGPD recusada | Titular | — |

O card mostra título, mensagem com quem/sobre quem, ação
esperada, data/hora em America/Sao_Paulo, nome e papel de quem
fez e a origem. Marcador **Nova**/**Lida** substitui o ponto;
tocar em qualquer parte do card marca como lida e abre a tela
do assunto. **Marcar todas como lidas** marca só as do próprio
destinatário na própria academia.

Causa do defeito anterior: o sino lia o token CSRF de
`document.cookie`, mas o cookie é HttpOnly; o POST de marcar
lida caía em 403 silencioso. O token agora vai embutido no
HTML do painel. Eventos de onboarding/conferência também não
emitiam notificação nenhuma; agora emitem na transição de
estado, sem duplicar ao salvar de novo.
