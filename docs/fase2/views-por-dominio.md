# Fase 2 — views e serviços por domínio

Refatoração sem mudar comportamento: mesmas URLs, nomes de
rota, templates, textos, status HTTP, permissões, tenant,
trial somente leitura, flags e fluxos. A suíte completa
(240 testes) e o inventário de 54 rotas foram conferidos
antes e depois, idênticos.

## Decisão de estrutura

Apps Django novos exigiriam mover models ou criar app_label
novo, com migration de estado e risco sobre as tabelas
reais. Nesta fase, portanto, os domínios são **pacotes
dentro do app `aluno`** (`aluno/dominios/`), sem tocar em
models, migrations, tabelas ou `app_label`. Mover models
para apps por domínio é passo próprio, documentado abaixo.

Papel é permissão, não app: admin, instrutor e aluno são
visões dentro do domínio `academia`, com as guardas em
`core`. A mesma regra de negócio mora num lugar só; nenhum
domínio duplica regra por papel.

## Mapa domínio → arquivos

| Domínio | Arquivos | O que mora |
|---|---|---|
| `core` | `base.py`, `tenant.py`, `middleware.py`, `contexto_academia.py`, `decorators.py`, `leituras_orm.py`, `escritas_orm.py` | clientes externos (Supabase, Mercado Pago, API Flask), guardas de papel/tenant, notificações, trial/flags na requisição, camada ORM com fallback |
| `contas` | `views.py`, `convites_views.py`, `autenticacao.py`, `convites.py` | login/logout da academia, cadastro fechado, emissão e aceite de convite, papéis e vínculos |
| `academia` | `views_admin.py`, `views_aluno.py`, `views_instrutor.py`, `relatorios.py`, `importacao.py`, `importacao_views.py`, `onboarding.py` | dashboard e gestão em modais, perfil do aluno, dashboard do instrutor, relatórios CSV/PDF, importador e fila de conferência |
| `treinos` | `views.py` | treino, exercício, avaliação e catálogo de GIFs |
| `pagamentos` | `views.py`, `pix.py`, `mercadopago_diag.py` | Pix manual idempotente, webhook, faturamento, plano atual |
| `plataforma` | `views_dono.py`, `academias.py`, `base_dono.py`, `plataforma.py`, `forms_plataforma.py`, `dois_fatores.py` | área do dono, gestão das academias, trial/módulos, 2FA |

Models (`models.py`, `models_espelho.py`,
`models_plataforma.py`), migrations e comandos de gestão
continuam onde estavam.

## Compatibilidade

Os caminhos antigos viraram shims de reexportação, sem
regra dentro: `aluno/views.py`, `aluno/views_dono.py`,
`aluno/views_convite.py`, `aluno/views_importacao.py` e os
módulos de serviço (`aluno/tenant.py`, `aluno/convites.py`,
`aluno/pix.py` etc.). Código novo importa de
`aluno.dominios.<dominio>`. Quem faz patch em teste aponta
para o módulo onde a função mora (ex.: `dominios.core.base`
para `supabase`/`sdk`/`_notificar`).

O nome do logger acompanha o módulo novo
(`aluno.dominios.core.leituras_orm`); o logger pai `aluno`
em `settings.LOGGING` continua capturando todos.

## Tamanhos (linhas)

| Antes | Depois |
|---|---|
| `aluno/views.py` 3.934 | maior arquivo de views: `dominios/pagamentos/views.py` 846 |
| `aluno/views_dono.py` 1.251 | `dominios/plataforma/views_dono.py` 492, `academias.py` 466, `base_dono.py` 463 |
| `aluno/importacao.py` 1.055 | `dominios/academia/importacao.py` 1.055 (serviço, sem divisão nesta fase) |

## Onde entra código novo

- Tela ou regra de aluno/instrutor/plano/agenda:
  `dominios/academia/`.
- Treino, exercício, avaliação, catálogo:
  `dominios/treinos/`.
- Cobrança, Pix, webhook, método de pagamento novo:
  `dominios/pagamentos/` (atrás da flag do módulo).
- Login, convite, papel, vínculo: `dominios/contas/`.
- Dono da plataforma, trial, módulo, plano SaaS:
  `dominios/plataforma/`.
- Só vai para `core` o que dois ou mais domínios usam de
  verdade (guarda, tenant, notificação, ORM).

## O que ficou para depois

- **Fase 3 — camada de serviço e views finas:** extrair a
  regra de negócio das views para serviços por domínio,
  deixando a view só com request/response. É lá que
  `importacao.py` (1.055 linhas) e `escritas_orm.py`
  (901) se dividem.
- **Apps Django por domínio com models:** exige migration
  de estado (`SeparateDatabaseAndState`) e conferência
  contra o banco real; só depois das migrations
  `0005`–`0008` aplicadas e do backfill, em passo próprio
  com backup e plano.
- Aposentar fallback Supabase/API Flask continua sendo a
  Fase 4 do plano de modularização.
