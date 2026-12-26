# Pacote 4 — Pix órfão (H04) e corridas (H05/H06)

Fecha os achados H04, H05 e H06 da auditoria de homologação de
25/12/2026. Sem migration nova: as travas usam a linha da
academia, a linha da conferência e a unicidade já existente de
`mp_payment_id`.

## H04 — intenção Pix não trava a mensalidade

Antes: intenção registrada sem QR (crash entre a intenção e o
provedor, QR criado com falha local, timeout) devolvia 409 para
sempre; timeout liberava a intenção sem provar que o Pix não
nasceu.

Agora:

- Intenção fresca (TTL de 120 s) é geração concorrente em
  andamento: 409, como antes.
- Intenção vencida é órfã e a próxima tentativa de gerar
  reconcilia com o provedor buscando pela
  `external_reference` determinística antes de qualquer decisão:
  - Pix pendente com QR é adotado e o mesmo QR volta ao aluno;
  - Pix aprovado é adotado como aprovado (com
    `data_pagamento`) e a mensalidade consta paga;
  - Pix terminal é adotado e a geração avança para a próxima
    referência;
  - ausência provada (busca respondeu lista vazia) libera a
    intenção e gera normalmente, com a mesma referência e a
    mesma chave de idempotência;
  - busca inconclusiva (erro, timeout, resposta ilegível) para
    com 502: não libera, não cria segundo QR.
- Timeout/rede na criação é ambíguo: busca pela referência; se
  o Pix nasceu, adota e devolve; sem prova, a intenção fica e a
  tentativa seguinte reconcilia após o TTL. Nunca libera no
  escuro.
- Só recusa explícita do provedor (HTTP 4xx, exceto 408/429)
  prova que o Pix não nasceu e libera a intenção na hora.
  Erro ambíguo (5xx/408/429/sem status) passa pela mesma busca.
- Valor divergente na reconciliação audita divergência e recusa
  com 409, sem aprovar nada.

O comando `reconciliar_pix` segue somente leitura para listar
pendências; a correção da intenção órfã é automática na
próxima tentativa do aluno, sem apagar linha no banco à mão.

## H05 — importação serializa por academia

- `importar` trava a linha da academia (`select_for_update`) e
  revalida dentro da transação, sobre o estado que a trava
  enxerga: duas importações da mesma academia serializam e a
  segunda revalida limite do plano e duplicidades já com a
  primeira gravada. Status/trial também são relidos da linha
  travada.
- Colisão com unique global (e-mail/documento de aluno, slug de
  plano) vira recusa clara em português, sem erro cru e sem
  revelar registro de outra academia; slug tenta o próximo
  sufixo. O lote inteiro continua transacional: nada parcial.
- Reimportar não grava dívida/vencimento de novo: item
  existente não recebe dados iniciais e a conferência soma
  dívida só de itens criados no lote.
- Desfazer lote trava o lote e confere movimentação dentro da
  transação; desfazer concorrente serializa.

Resíduo conhecido: criação manual de aluno confere o limite
fora desta trava; importação concorrente com cadastro manual no
limite exato ainda pode passar um aluno. Uniques por academia
no DDL seguem para a migration do banco novo (M01).

## H06 — onboarding com trava e máquina de estados

Toda transição trava a conferência e depois o registro, sempre
nesta ordem, e revalida o estado travado:

- OK do instrutor só de `completado`; repetir recusa.
- Sinalizar só de `pendente`/`completado`/`ok_instrutor`;
  `validado` não volta para sinalizado e sinalizado já está
  com o admin. Sinalizar limpa o OK anterior.
- Validar (admin e lote) revalida dentro da trava: sinalizar
  concorrente ou entra antes e a validação recusa com a causa,
  ou espera e enxerga o estado validado.
- Completar depois do OK ou da validação, com dado novo, reabre
  a fila (`completado`/`pendente`, OK e validação limpos):
  sensível pendente nunca fica invisível atrás de estado
  fechado. Reenviar sem mudança mantém o estado.
- Resolver/devolver só de `sinalizado`, dentro da trava.
- Adiar lembrete é update condicional, sem sobrescrever estado
  concorrente.
- Colisão de e-mail/CPF na gravação vira recusa clara, sem erro
  cru de integridade.

## Prova

`aluno/tests_pacote4_pix_corridas.py`: 19 testes de concorrência
simulada (intenção fresca/vencida, adoção, ausência provada,
busca inconclusiva, timeout com e sem Pix nascido, recusa
explícita, revalidação contra limite, colisão global,
reimportação sem dívida dupla, slug, transições inválidas,
reabertura da fila e lote pulando sinalizado).
