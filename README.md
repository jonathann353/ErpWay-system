# ERP Way Systems

Plataforma web de gestão para academias, desenvolvida por
[Jonathan Nunes](https://github.com/jonathann353): alunos,
instrutores, treinos e avaliações físicas, financeiro com Pix,
notificações entre páginas e relatórios em PDF, com uma área para
cada papel — admin, instrutor e aluno — e cada papel vendo só o que
é dele.

> Estado atual: projeto em evolução, ainda não é produto de
> produção. O banco atual é de teste, com dados fictícios; a
> modularização avançou até a Fase 4 (API Flask aposentada no
> ERP), depois da Fase 0 de rede de segurança já mergeada. Os
> desenhos das fases estão em [`docs/`](docs/).

## O que funciona hoje

- **Admin** — gestão de alunos e instrutores em modais na própria
  área (sem entrar no perfil da pessoa), planos, faturamento,
  agenda de aulas experimentais, relatório com CSV e PDFs.
- **Instrutor** — só os alunos dele: treinos, exercícios com GIF de
  referência do catálogo próprio, avaliações e gráficos reais.
- **Aluno** — treino do dia, exercício concluído definitivo,
  histórico, PDF do relatório e mensalidade via Pix (Mercado Pago),
  com valor calculado no servidor a partir do plano e webhook com
  assinatura validada.
- **Notificações** — sino nas três áreas mostrando o que mudou,
  quando e por quem, com reflexo imediato entre páginas. Pagamento
  realizado notifica só o admin.
- **Segurança** — login obrigatório, guardas de papel e de dono em
  todas as rotas, segredos só em variáveis de ambiente, CSRF, XSS
  escapado e senha com hash forte.

## Arquitetura

- **Backend:** Python e Django 5.2, com views e serviços por
  domínio em `aluno/dominios/` (core, contas, academia,
  treinos, pagamentos, plataforma); papel é permissão, não app.
- **Frontend:** templates Django, CSS próprio (tema grafite/preto
  com amarelo da marca, responsivo) e JavaScript.
- **Banco:** PostgreSQL no Supabase, acessado pelo ORM do
  Django (alias `erp`). Sem ORM configurado, o fallback é o
  cliente Supabase direto nas mesmas tabelas. A antiga API
  Flask foi aposentada no ERP na Fase 4: nenhuma chamada,
  URL ou chave restou no código (ver
  [`docs/fase4/aposentadoria-api-flask.md`](docs/fase4/aposentadoria-api-flask.md)).
- **Pagamentos:** Mercado Pago (Pix com QR, cancelamento de Pix
  pendente e webhook assinado). Outros métodos estão desenhados
  atrás de feature flags, ainda não implementados.
- **Relatórios:** ReportLab e matplotlib.
- **Testes:** `unittest` do Django, sempre com mocks — nenhum teste
  chama Supabase nem Mercado Pago de verdade.

Não há JWT, chatbot com IA, Channels/Redis nem Pytest neste
repositório; versões antigas deste README prometiam isso por engano.

## Como executar localmente

Pré-requisitos: Python 3.12+ e um projeto no Supabase com as
tabelas do sistema (ou os testes, que usam mocks).

```bash
git clone https://github.com/jonathann353/ErpWay-system.git
cd ErpWay-system
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env      # preencha os valores no seu .env
python manage.py runserver
```

A aplicação fica em `http://127.0.0.1:8000/`. As variáveis estão
documentadas em [`.env.example`](.env.example); nenhum segredo vai
para o repositório. Os SQLs manuais que o banco atual espera estão
em [`docs/sql/`](docs/sql/); a baseline de migrations da Fase 1
esta em `aluno/migrations/0001_baseline_fase1.py` (sem DDL, ver
[`docs/fase1/migrations-baseline.md`](docs/fase1/migrations-baseline.md));
o router e os models da plataforma (academia, configuracao, flags,
convite, auditoria) estao na migration `0002`
(ver [`docs/fase1/plataforma-router-models.md`](docs/fase1/plataforma-router-models.md));
a area do dono da plataforma (`/dono/`, papel separado do admin da
academia, login proprio e allowlist no ambiente) esta
implementada sobre esses models, com a migration `0003`
(ver [`docs/fase1/area-do-dono.md`](docs/fase1/area-do-dono.md)).
O convite de primeiro acesso do responsavel (e-mail SMTP por
ambiente, aceite em `/convite/<token>/` e vinculo admin-academia)
esta implementado com a migration `0004` aplicada no banco de
teste -- sem SMTP, o envio fica pendente com o motivo, nunca
fingido (ver
[`docs/fase1/convite-primeiro-acesso.md`](docs/fase1/convite-primeiro-acesso.md)).
O B02 fecha o cadastro publico e o vinculo automatico por e-mail:
aluno/instrutor nasce sem login e recebe convite de primeiro
acesso do admin, com a migration `0005` gerada e nao aplicada
(ver
[`docs/fase1/b02-primeiro-acesso-aluno-instrutor.md`](docs/fase1/b02-primeiro-acesso-aluno-instrutor.md)).
Aplicar migrations e etapa separada, com backup e autorizacao
propria (ver
[`docs/fase1/aplicar-migrations.md`](docs/fase1/aplicar-migrations.md)).

## Testes

```bash
python manage.py test aluno.tests aluno.tests_dono aluno.tests_convite aluno.tests_b01 aluno.tests_b02 aluno.tests_b04 aluno.tests_b06_b07 aluno.tests_importacao aluno.tests_servicos --settings=erpway.test_settings
python manage.py check --settings=erpway.test_settings
```

## Estrutura

```
ErpWay-system/
├── aluno/        # App principal: regras, telas, testes e fundação da plataforma
├── erpway/       # Configurações do projeto Django
├── templates/    # Templates HTML das três áreas
├── static/       # CSS e imagens
├── docs/         # SQLs manuais e documentos da Fase 1
├── manage.py
├── requirements.txt
└── Procfile      # Comando de execução (Gunicorn)
```

## Autor

**Jonathan Nunes** — Analista de Sistemas, Porto Alegre/RS

- GitHub: [github.com/jonathann353](https://github.com/jonathann353)
- LinkedIn: [linkedin.com/in/jonathansilvanunes](https://www.linkedin.com/in/jonathansilvanunes)
