# Fase 4 — aposentadoria da API Flask

A Fase 4 tira o ERP da dependência da API Flask
(`jonathann353/API_Flask_Academia`, `main` em `4d69a8f` na
data desta fase) sem mudar comportamento com o ORM
configurado: mesmas rotas, textos, status, papéis, tenant,
trial somente-leitura e flags.

## Inventário: o que o ERP chamava na API

Onze rotas existiam na API; todas tinham cobertura ORM no
ERP desde a Fase 1 (leituras e escritas compartilhadas) e
só restavam como fallback sem ORM configurado ou em erro de
leitura/escrita ORM:

| Rota da API | Uso que restava no ERP | Cobertura ORM |
| --- | --- | --- |
| `GET /listar/aluno` | fallback de dashboard, gráficos, relatório CSV, limite de alunos | `leituras_orm.alunos` |
| `GET /listar/instrutor` | fallback de dashboard, relatório, perfil | `leituras_orm.instrutores` |
| `GET /busca/aluno/<id>` | fallback do perfil do aluno | `leituras_orm.aluno_por_id` |
| `GET /alunos/do/instrutor/<id>` | fallback da dashboard do instrutor | `leituras_orm.alunos_do_instrutor` |
| `GET /detalhes/treino/aluno/<id>` | fallback de perfil e lista de treinos | `leituras_orm.treinos_do_aluno_com_exercicios` |
| `GET /avaliacoes/do/aluno/<id>` | fallback de perfil e avaliações | `leituras_orm.avaliacoes_do_aluno` |
| `POST /inserir/aluno` | fallback do cadastro de aluno | `escritas_orm.criar_aluno` |
| `POST /criar/treino/aluno` | fallback da criação de treino | `escritas_orm.criar_treino` |
| `POST /criar/exercicio/treino` | fallback da criação de exercícios | `escritas_orm.criar_exercicios` |
| `PUT /atualizar/exercicio/<id>` | fallback de marcar exercício concluído | `escritas_orm.marcar_exercicio_concluido` |
| `POST /avaliacao/do/instrutor/<id>` | fallback de salvar avaliação | `escritas_orm.salvar_avaliacao` |

## O que saiu do ERP

- Cliente HTTP da API (`api = requests.Session()`), o GET com
  retry de cold start (`_api_get`/`_api_dados`/`_api_aluno`/
  `_api_treinos_aluno`), a URL do serviço no Render e os
  timeouts exclusivos dela.
- A variável `API_FLASK_KEY` de `settings`, `.env.example` e
  `test_settings`. O ERP não conhece mais a chave
  compartilhada.
- Os testes de cold start, substituídos por testes da
  aposentadoria: nenhuma chamada sai do ERP, o fallback
  restante é o Supabase direto e escrita sem ORM não repete
  sozinha.

O fallback dessas operações passou a ser o mesmo que o
resto do sistema já usava: leitura/escrita direta no
Supabase (PostgREST), nas mesmas tabelas, com o pós-filtro
de tenant do B05 e o carimbo de `academia_id` do B01. Sem
ORM configurado, ou com o ORM fora antes da escrita, o
comportamento degradado é o de antes — tela abre com aviso
ou erro amigável, nunca dado velho — e inserção ambígua
continua sem repetir, para não duplicar.

Diferenças honestas do fallback novo em relação ao antigo:

- A API devolvia subconjuntos de colunas; o fallback novo lê
  a linha inteira, como o ORM. As telas já completavam os
  campos que faltavam direto da tabela.
- A API não conhecia tenant: para academia vinculada, o
  fallback antigo era fechado pelo pós-filtro (lista vazia).
  O fallback novo lê `academia_id` e o pós-filtro devolve só
  as linhas da própria academia.
- Criar treino no fallback não sorteia mais a PK no cliente:
  quem gera é a sequence da tabela, como no ORM.

## Fallback Supabase direto: fica, por enquanto

A avaliação desta fase foi manter o cliente Supabase. Ele
ainda é o caminho sem `ERP_DB_*` configurado (ambiente
local sem ORM, testes com mocks) e o fallback quando a
conexão ORM não abre antes da escrita. Removê-lo agora
mudaria o comportamento de quem roda sem ORM e exigiria
reescrever a suíte que prova tenant, trial, flags e Pix
sobre o Supabase falso. Ele sai num passo próprio, quando
o ORM for o único caminho suportado — aí saem também
`SUPABASE_URL`/`SUPABASE_SECRET_KEY` do ERP e a dependência
`supabase` do `requirements.txt`. O banco continua sendo o
PostgreSQL do Supabase; o que sai é o cliente PostgREST.

## Prova de zero chamadas

```bash
grep -rn 'api-flask-academia\|API_FLASK\|X-API-Key\|_api_get\|_api_dados' \
  --include='*.py' aluno erpway
# (sem saída)
```

Menções históricas à API Flask permanecem só na
documentação das fases anteriores (`docs/fase1/`,
`docs/fase2/`, `docs/fase3/`), que registra como o sistema
era. Nenhum código chama, conhece a URL ou guarda a chave.

## Passos futuros (nenhum executado nesta fase)

Depois da validação local e das migrations `0005`–`0008`
aplicadas com backfill, nesta ordem:

1. Confirmar nos logs do Render que a API não recebe mais
   chamadas do ERP.
2. Desligar/suspender o serviço da API no Render.
3. Revogar a `API_FLASK_KEY` (apagar a variável no Render e
   nos `.env` locais) e revogar/rotacionar a chave antiga
   que esteve no histórico do repositório da API, se ainda
   for válida.
4. Arquivar o repositório `API_Flask_Academia` no GitHub
   (somente leitura), mantendo o histórico para consulta.

Nada disso foi feito na Fase 4: nenhum push no repositório
da API (push na `main` poderia disparar deploy automático),
nenhum deploy, nenhum serviço desligado.
