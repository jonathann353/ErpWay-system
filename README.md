# ERP Way Systems

Plataforma web de gestão para academias, desenvolvida por [Jonathan Nunes](https://github.com/jonathann353) para centralizar a operação do negócio em um único sistema: alunos, financeiro, acompanhamento físico e atendimento.

## Funcionalidades

- **Gestão de alunos** — cadastro e acompanhamento dos alunos da academia.
- **Controle financeiro** — organização das cobranças e da saúde financeira da operação, com integração de pagamentos via Mercado Pago.
- **Acompanhamento físico** — registro e evolução física dos alunos.
- **Dashboards** — visão consolidada dos indicadores da academia para apoiar decisões.
- **Chatbot de atendimento** — atendimento inicial automatizado, com apoio de Inteligência Artificial.
- **Relatórios em PDF** — geração de documentos e relatórios a partir dos dados do sistema.
- **Autenticação segura** — acesso controlado com JWT.

## Tecnologias

- **Backend:** Python e Django 5.2
- **Frontend:** HTML, CSS, JavaScript e Tailwind CSS
- **Banco de dados:** PostgreSQL, com Supabase
- **Autenticação:** JWT (PyJWT)
- **Integrações:** APIs REST, Mercado Pago e serviços de IA (Google Generative Language / LangChain)
- **Tempo real:** Django Channels e Redis
- **Relatórios:** ReportLab e WeasyPrint
- **Testes:** Pytest

## Como executar localmente

Pré-requisitos: Python 3.12+ e um banco PostgreSQL (ou projeto no Supabase).

```bash
# Clone o repositório
git clone https://github.com/jonathann353/ErpWay-system.git
cd ErpWay-system

# Crie e ative o ambiente virtual
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# Instale as dependências
pip install -r requirements.txt

# Configure as variáveis de ambiente em um arquivo .env
# (credenciais do banco/Supabase e chaves das integrações)

# Aplique as migrações e suba o servidor
python manage.py migrate
python manage.py runserver
```

A aplicação ficará disponível em `http://127.0.0.1:8000/`.

## Estrutura do projeto

```
ErpWay-system/
├── aluno/        # App principal: alunos, regras de negócio e telas
├── erpway/       # Configurações do projeto Django
├── templates/    # Templates HTML
├── static/       # Arquivos estáticos (CSS, JS e imagens)
├── manage.py
├── requirements.txt
└── Procfile      # Comando de execução em produção (Gunicorn)
```

## Autor

**Jonathan Nunes** — Analista de Sistemas, Porto Alegre/RS

- GitHub: [github.com/jonathann353](https://github.com/jonathann353)
- LinkedIn: [linkedin.com/in/jonathansilvanunes](https://www.linkedin.com/in/jonathansilvanunes)
