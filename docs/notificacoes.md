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
| Treino, exercício | Aluno | Admin |
| Avaliação física registrada | Aluno e admin | Instrutor (ator) |
| Exercício/treino concluído | Instrutor | Admin |
| Aluno novo vinculado | Instrutor | — |
| Admin editou aluno | Aluno e instrutor(es) | — |
| Instrutor editou aluno | Aluno | Admin |
| Aluno editou o próprio contato | Instrutor dele | Admin |
| Plano editado | Alunos do plano | Instrutor |
| Aula experimental agendada | Instrutor | — |
| Presença/falta/cancelamento marcado pelo instrutor | Admin | — |
| Presença/falta/cancelamento marcado pelo admin | Instrutor responsável | — |
| Visitante convertido em aluno | Instrutor responsável | — |
| Pix gerado/cancelado/aprovado/status | Admin | Instrutor, aluno |
| Primeiro acesso aceito | Admin e, se aluno, instrutor | O próprio |
| Exclusão LGPD solicitada | Admin | — |
| Exclusão LGPD recusada | Titular | — |
| Treino/avaliação vencendo ou vencido | Aluno e instrutor dele | Admin (acompanha pelo KPI) |
| Aluno inativado/reativado | Instrutor dele (sistema) e aluno (e-mail); admin se não foi ele quem agiu | — |
| Instrutor inativado/reativado | Instrutor (e-mail); admin se não foi ele quem agiu | Alunos |

O card mostra título, mensagem, ação esperada, data/hora em
America/Sao_Paulo, nome e papel de quem fez e a origem. O texto
fala com quem recebe: para o próprio aluno é "O seu cadastro
foi validado", "Você recebeu uma nova avaliação física", "Seu
treino expira em 3 dia(s) (data)"; para admin/instrutor falando
de outra pessoa, o nome identifica de quem se trata. Marcador
**Nova** verde/**Lida** substitui o ponto; tocar no card marca
como lida e, quando há assunto, o botão **Abrir** leva à tela
dele — sem assunto, tocar só marca como lida. **Marcar todas
como lidas** marca só as do próprio destinatário na própria
academia. Avisos de vencimento deduplicam por validade (ver
`docs/validade-treino-avaliacao.md`).

Causa do defeito anterior: o sino lia o token CSRF de
`document.cookie`, mas o cookie é HttpOnly; o POST de marcar
lida caía em 403 silencioso. O token agora vai embutido no
HTML do painel. Eventos de onboarding/conferência também não
emitiam notificação nenhuma; agora emitem na transição de
estado, sem duplicar ao salvar de novo.

Inativação/reativação usa trilha única com e-mail para a pessoa
(motivo e caminho para regularizar), sem duplicar ao salvar com
o mesmo status; falha de e-mail aparece no popup do admin. A
mesma trilha vale para a futura inativação por inadimplência.
WhatsApp é melhoria futura atrás de flag e consentimento —
ver `docs/plano-melhorias-notificacoes.md`.
