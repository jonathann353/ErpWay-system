# ERP Way Systems

Plataforma web de gestão para academias, desenvolvida por
[Jonathan Nunes](https://github.com/jonathann353): alunos,
instrutores, planos, treinos e avaliações físicas, agenda de aulas
experimentais, financeiro com Pix, notificações entre páginas e
relatórios, com uma área para cada papel — admin, instrutor e
aluno — e cada papel vendo só o que é dele.

> Estado atual: projeto em evolução, ainda não é produto de
> produção. Esta é a branch `main`, que opera uma academia. A
> evolução para várias academias está na branch `fase1`, em
> validação, descrita no fim deste README.

## O que funciona hoje na `main`

- **Admin** — gestão de alunos e instrutores em modais na própria
  área, sem entrar no perfil da pessoa como se fosse ela
  (sem impersonação): planos, faturamento, agenda de aulas
  experimentais, relatório com CSV e PDFs.
- **Instrutor** — só os alunos dele: treinos, exercícios com GIF
  de referência do catálogo próprio do projeto, avaliações
  físicas e gráficos.
- **Aluno** — treino do dia com GIF do exercício, exercício
  marcado como concluído de forma definitiva, histórico,
  relatório em PDF e mensalidade via Pix (Mercado Pago), com
  valor calculado no servidor a partir do plano vigente,
  cancelamento de Pix pendente e webhook com assinatura validada.
- **Notificações** — sino nas três áreas mostrando o que mudou,
  quando e por quem, com reflexo imediato entre páginas.
  Pagamento realizado notifica só o admin, nunca o instrutor.
- **Interface** — tema escuro grafite/preto com amarelo da marca,
  responsivo, menu lateral no desktop e barra inferior no
  celular, modais centralizados que fecham por X, clique fora,
  botão Fechar/Cancelar e Escape.

## Tecnologias

- **Backend:** Python e Django 5.2
- **Frontend:** templates Django, Tailwind CSS, CSS próprio e
  JavaScript
- **Banco de dados:** PostgreSQL no Supabase
- **API separada:** na `main`, parte dos dados de aluno, instrutor
  e treino passa por uma API Flask separada, autenticada por
  chave compartilhada (`X-API-Key`) configurada por variável de
  ambiente
- **Pagamentos:** Mercado Pago (Pix)
- **Relatórios:** ReportLab e matplotlib
- **Servidor:** Gunicorn (ver `Procfile`)
- **Testes:** `unittest` do Django, com mocks — nenhum teste
  chama Supabase, Mercado Pago ou a API Flask de verdade

Não há JWT, chatbot com IA, Channels/Redis nem Pytest neste
repositório; versões antigas deste README prometiam isso por
engano.

## Segurança

- Login obrigatório e guardas de papel e de dono nas rotas:
  aluno só acessa o que é dele, instrutor só os alunos dele e
  admin gere alunos e instrutores pela própria área, sem
  impersonação.
- Segredos somente em variáveis de ambiente, nunca no código.
- CSRF ativo, saída escapada contra XSS e senha com hash forte.
- Valor do Pix calculado no servidor pelo plano do aluno e
  webhook do Mercado Pago com assinatura HMAC-SHA256 validada.
- `DEBUG` e `ALLOWED_HOSTS` por ambiente.

## Como executar localmente

Pré-requisitos: Python 3.12+, um projeto no Supabase com as
tabelas do sistema e a API Flask separada acessível (ou rode
apenas os testes, que usam mocks).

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
documentadas em [`.env.example`](.env.example), só com nomes e
valores de exemplo:

- `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`
- `SUPABASE_URL`, `SUPABASE_SECRET_KEY`
- `API_FLASK_KEY` (chave compartilhada com a API Flask)
- `MERCADO_PAGO_ACCESS_TOKEN`, `MERCADO_PAGO_PUBLIC_KEY`,
  `MERCADO_PAGO_NOTIFICATION_URL`, `MERCADO_PAGO_WEBHOOK_SECRET`
- `DJANGO_ALLOW_TUNNEL` (somente desenvolvimento)

Nenhum valor real vai para o repositório.

## Testes

```bash
python manage.py test --settings=erpway.test_settings
python manage.py check --settings=erpway.test_settings
```

## Estrutura

```
ErpWay-system/
├── aluno/        # App principal: regras de negócio, telas e testes
├── erpway/       # Configurações do projeto Django
├── templates/    # Templates HTML das três áreas
├── static/       # CSS, JavaScript e imagens
├── docs/         # Documentos e SQLs do projeto
├── manage.py
├── requirements.txt
└── Procfile      # Comando de execução (Gunicorn)
```

## Evolução em validação: branch `fase1`

A branch `fase1` prepara o sistema para atender várias
academias como produto, ainda sem merge nesta `main` e sem
deploy. Já implementado em código, com 273 testes automatizados:

- Banco único pelo ORM do Django e aposentadoria da API Flask
  no ERP, sem chamadas, URL ou chave restantes no código.
- Área do dono da plataforma, separada do admin de cada
  academia, com login próprio, cadastro de academias, módulos
  por academia e autenticação em dois fatores.
- Convite e primeiro acesso por e-mail para o responsável da
  academia, alunos e instrutores, com cadastro público fechado.
- Isolamento de dados entre academias, trial vencido somente
  leitura, Pix idempotente com reconciliação, importador de
  planilha com prévia e onboarding assistido.
- Views e serviços organizados por domínio, preparação de
  produção e LGPD operacional (privacidade, termos, consentimento
  e exportação dos próprios dados).

Pendências honestas: a validação local completa e a aplicação
das migrations novas no banco de teste, com backup e backfill,
ainda não foram feitas. Por isso a `fase1` não é apresentada
como produção nem como produto pronto para venda.

## Autor

**Jonathan Nunes** — Analista de Sistemas, Porto Alegre/RS

- GitHub: [github.com/jonathann353](https://github.com/jonathann353)
- LinkedIn: [linkedin.com/in/jonathansilvanunes](https://www.linkedin.com/in/jonathansilvanunes)
