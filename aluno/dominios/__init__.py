"""Dominios do ERP Way (Fase 2 da modularizacao).

Um sistema so, organizado por dominio do negocio -- papel e
permissao, nao app. Models e migrations continuam no app
``aluno`` nesta fase; aqui vivem views e helpers por dominio:

- ``core``: base compartilhada, guardas de papel/tenant,
  notificacoes e clientes externos.
- ``contas``: login, sessao e convites de primeiro acesso.
- ``academia``: alunos, instrutores, planos, agenda,
  importacao/onboarding e relatorios.
- ``treinos``: treino, exercicio, avaliacao e catalogo.
- ``pagamentos``: Pix, webhook e faturamento.
- ``plataforma``: area do dono, trial, modulos e 2FA.
"""
