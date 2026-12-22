# Cold start da API Flask no Render

## Sintoma

No primeiro acesso após um período de inatividade, a dashboard abria
sem alunos e instrutores e o log mostrava `ReadTimeout` de 12s em
`/listar/aluno` e `/listar/instrutor`. Recarregar a página mostrava os
dados, porque a primeira chamada já tinha acordado a API.

## Causa

A API Flask roda no plano gratuito do Render, que suspende o serviço
sem tráfego. A primeira requisição paga o tempo de acordar o
processo; se esse tempo passa do timeout de leitura do ERP, a tela
degrada para estado vazio mesmo com a API saudável.

## Correção aplicada

- `_api_get` faz uma segunda tentativa somente em leitura (GET
  idempotente) após timeout ou erro de conexão: espera curta de 2s e
  timeout de leitura maior na segunda tentativa. Teto total
  aproximado de 32s por chamada, e as buscas da tela rodam em
  paralelo, então o teto não soma por lista.
- Escrita nunca repete sozinha: POST/PUT continuam com uma tentativa
  só, para não duplicar cadastro, treino ou exercício.
- Timeout esperado vira uma linha de log resumida, sem traceback
  completo e sem dados pessoais. Erro inesperado mantém traceback.
- Se a API estiver fora de verdade, a tela continua abrindo com o
  estado vazio e a mensagem amigável que já existia, sem 500.

## Opções consideradas

| Opção | Efeito | Custo/risco |
|---|---|---|
| Retry em GET (aplicado) | Primeiro acesso espera a API acordar e mostra os dados | Primeira tela pode levar até ~32s no pior caso |
| Cache das listas | Tela abre rápido com dado recente | Dado pode ficar velho; invalidação vira outro problema |
| Warm-up/keep-alive periódico | API quase nunca dorme | Processo externo pingando para sempre; não criado sem decisão de operação |
| Plano pago no Render | Sem suspensão por inatividade | Custo mensal recorrente |
| Fase 1 ORM (definitivo) | ERP lê o banco direto e a API sai do caminho das telas | É o trabalho da Fase 1; até lá o retry cobre o sintoma |

## Validação

1. Deixar a API sem acesso por alguns minutos, até ela suspender.
2. Abrir a dashboard do admin uma única vez, sem recarregar.
3. Esperado: a página pode demorar mais que o normal, mas abre já
   com alunos e instrutores; no log, no máximo uma linha resumida de
   primeira tentativa por chamada, sem traceback de timeout.
