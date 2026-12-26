# Pacote 5 — LGPD completa (H07)

Fecha o achado H07 da auditoria de homologação de 25/12/2026.
Sem migration nova: prazo e retenção derivam de datas já
gravadas e de configuração por ambiente.

**Limite honesto:** isto é mecanismo operacional, não parecer
jurídico. Textos, controlador/operador, canal do encarregado,
prazo de resposta e prazos de retenção precisam de revisão
jurídica antes da venda. O sistema não promete conformidade
absoluta.

## Exportação do titular

- Todos os filhos filtram `academia_id`: plano, pagamentos,
  treinos, exercícios, avaliações, aula experimental
  convertida, notificações, conferência, convites, itens de
  importação, auditoria, consentimentos e solicitações.
  Filho cross-tenant com o mesmo código não vaza.
- Conta, cadastro, foto (só metadados, nunca bytes) e prazo
  de cada solicitação entram no export JSON/CSV.
- Instrutor exporta o vínculo com alunos sem nome/contato
  deles e aulas experimentais sem nome/contato do visitante:
  dado de outra pessoa não sai no export dele.
- Convite sai sem `token_hash`; hash de credencial não é dado
  útil para o titular.
- CSV neutraliza célula começando com `=`, `+`, `-`, `@`,
  tab ou CR (formula injection). Formato fora de JSON/CSV é
  recusado com 403.
- Admin exporta só a academia dele, agora incluindo treinos,
  avaliações, aulas, notificações, conferências, convites sem
  hash, lotes, auditoria, consentimentos, solicitações e
  metadados de foto/logo. Dono da plataforma continua fora.

## Exclusão/anonimização

Pedido não apaga nada: fica pendente para o admin da academia,
sem duplicar pedido pendente, com prazo operacional derivado
de `ERP_LGPD_PRAZO_SOLICITACAO_DIAS` (padrão 15 dias), visível
para titular e admin, com marca de vencido. Auditoria do
pedido e da decisão guarda prazo e se decidiu vencido.

Aprovada, numa transação só, a varredura anonimiza:

- cadastro (exatamente 1 linha, senão desfaz), conta
  desativada com senha inutilizável, vínculos desativados e
  sessões no banco removidas;
- pagamentos (e-mail/QR), avaliações, treinos, exercícios e
  aula experimental convertida; texto livre de aulas e planos
  da academia perde nome/e-mail/telefone/documento dele;
- notificações dele removidas e nome dele limpo das dos
  outros; conferência sem dado pendente nem autoria dele;
- convites com nome/e-mail limpos e `token_hash` trocado por
  hash inválido, para link antigo nunca voltar a valer;
- consentimento e solicitação com prova retida (versão, data,
  origem, estado) e `ator_rotulo`/motivo sem identificador;
- auditoria com ação/data/entidade retidas e nome/detalhes
  limpos; lote/item de importação sem nome de arquivo, autor
  nem dado inicial identificável;
- foto de perfil removida e conferida; logo da academia, que
  não é dado dele, permanece. Financeiro permanece sem nome.

Rowcounts esperados são conferidos (cadastro, conta, foto) e
uma verificação final procura identificador conhecido em
notificações, aulas, consentimento, solicitação, convites e
auditoria. Qualquer falha desfaz a transação inteira: pedido
continua pendente e nada fica anonimizado pela metade. As
contagens da varredura vão para a auditoria da conclusão, sem
dado pessoal.

## Ciência e versão

- Última decisão da versão atual governa: revogação registrada
  não é ressuscitada por aceite antigo; aceitar de novo cria
  registro novo; repetir a mesma decisão não duplica, com
  trava na conta serializando salvamentos simultâneos.
- Versão nova em `ERP_PRIVACIDADE_VERSAO` pede ciência outra
  vez; ciência já dada na versão atual volta marcada e
  desabilitada, como antes.
- Ciência de privacidade/termos não é consentimento de
  marketing e não vira comunicação promocional.

## Retenção

`python manage.py retencao_dados` continua dry-run por padrão,
só contagens. Com `--aplicar`, numa transação:

- apaga convites terminais (aceito/expirado/revogado) e
  notificações lidas além do prazo;
- limpa dado pendente/divergência de conferência validada,
  motivo/decisão/solicitante de solicitação decidida antiga e
  nome de arquivo/autor/conferência/dado inicial de importação
  antiga;
- conta solicitações pendentes vencidas;
- nunca apaga auditoria, consentimento ou solicitação: prova
  retida para a revisão jurídica decidir.

Prazos por ambiente: `ERP_RETENCAO_CONVITES_DIAS` (365),
`ERP_RETENCAO_NOTIFICACOES_DIAS` (180),
`ERP_RETENCAO_AUDITORIA_DIAS` (1825),
`ERP_RETENCAO_SOLICITACOES_DIAS` (1825) e
`ERP_RETENCAO_IMPORTACOES_DIAS` (1825).

## Prova

`aluno/tests_pacote5_lgpd.py`: 10 testes — filho cross-tenant
em pagamento/treino/exercício/avaliação/aula, instrutor sem
dado de aluno/visitante, CSV/formato, export sem hash,
anonimização sem resíduo com logo preservada e sessão
removida, rollback quando a foto não sai, instrutor
anonimizado, revogação/versão, prazo vencido na tela e
retenção limpando sem apagar prova.
