# ERP Way Systems

Plataforma web de gestão para academias, desenvolvida por
[Jonathan Nunes](https://github.com/jonathann353): alunos,
instrutores, planos, treinos e avaliações físicas, agenda de aulas
experimentais, financeiro com Pix, notificações entre páginas e
relatórios, com uma área para cada papel — dono da plataforma,
admin, instrutor e aluno — e cada papel vendo só o que é dele.
Um sistema só atende várias academias, com dados isolados por
academia e configuração e módulos por academia, sem fork por
cliente.

> Estado atual: multi-academia integrada à `main`, staging provado
> no Render (login, convite, Pix/webhook de teste, cobrança da
> assinatura, backup/restore, monitoramento e rollback).
> Produção pública e clientes pagantes ainda não: blueprint e
> roteiro prontos em `docs/operacao/producao.md`.

## O que funciona hoje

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
- **Dono da plataforma** — área separada, com login próprio e
  autenticação em dois fatores: cadastra cada academia, ativa
  módulos e convida por e-mail o responsável, que assume a
  administração da própria academia.
- **Convites** — primeiro acesso por e-mail para responsável,
  alunos e instrutores, com cadastro público fechado.
- **Implantação** — importador de planilha com prévia sem gravar,
  lote rastreável e reversível, e onboarding assistido com fila
  de conferência.
- **LGPD operacional** — privacidade, termos, consentimento
  registrado e exportação dos próprios dados.
- **Interface** — tema escuro grafite/preto com amarelo da marca,
  responsivo, menu lateral no desktop e barra inferior no
  celular, modais centralizados que fecham por X, clique fora,
  botão Fechar/Cancelar e Escape.

## Tecnologias

- **Backend:** Python e Django 5.2
- **Frontend:** templates Django, Tailwind CSS, CSS próprio e
  JavaScript
- **Banco de dados:** PostgreSQL no Supabase
- **Acesso a dados:** ORM do Django sobre o PostgreSQL, com
  fallback direto ao Supabase; a antiga API Flask separada foi
  aposentada no ERP, sem chamadas, URL ou chave no código
- **Pagamentos:** Mercado Pago (Pix)
- **Relatórios:** ReportLab e matplotlib
- **Servidor:** Gunicorn (ver `Procfile`)
- **Testes:** `unittest` do Django, com mocks — nenhum teste
  chama Supabase ou Mercado Pago de verdade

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
tabelas do sistema (ou rode apenas os testes, que usam mocks).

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
- `ERP_DB_HOST`, `ERP_DB_NAME`, `ERP_DB_USER`, `ERP_DB_PASSWORD`,
  `ERP_DB_CONN_MAX_AGE`
- `MERCADO_PAGO_ACCESS_TOKEN`, `MERCADO_PAGO_PUBLIC_KEY`,
  `MERCADO_PAGO_NOTIFICATION_URL`, `MERCADO_PAGO_WEBHOOK_SECRET`
- `DJANGO_ALLOW_TUNNEL` (somente desenvolvimento)

Nenhum valor real vai para o repositório.

## Testes

```bash
python manage.py test aluno --settings=erpway.test_settings
python manage.py check --settings=erpway.test_settings
```

São mais de 640 testes automatizados.

## Estrutura

```
ErpWay-system/
├── aluno/        # App principal: regras de negócio, telas e testes
├── erpway/       # Configurações do projeto Django
├── templates/    # Templates HTML das três áreas
├── static/       # CSS, JavaScript e imagens
├── docs/         # Documentos e SQLs do projeto
├── manage.py
├── requirements.in   # dependências diretas
├── requirements.txt  # lockfile (diretas + transitivas)
└── Procfile      # Comando de execução (Gunicorn)
```

## Estado e pendências honestas

A arquitetura multi-academia está integrada e validada no banco
de teste: isolamento entre academias, área do dono, convites,
trial vencido somente leitura, Pix idempotente com
reconciliação, importador e onboarding, views e serviços por
domínio e preparação de produção.

Ainda falta para vender como produto: deploy público com webhook
do Mercado Pago registrado, cobrança da assinatura do próprio
sistema, revisão jurídica dos textos de LGPD e a aposentadoria
operacional do serviço antigo da API Flask. Por isso o projeto
não é apresentado como produção nem como produto pronto para
venda.

## Autor

**Jonathan Nunes** — Analista de Sistemas, Porto Alegre/RS

- GitHub: [github.com/jonathann353](https://github.com/jonathann353)
- LinkedIn: [linkedin.com/in/jonathansilvanunes](https://www.linkedin.com/in/jonathansilvanunes)
