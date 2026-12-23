# Fase 1 — Área do dono da plataforma

Tela exclusiva do dono do sistema, na identidade grafite/amarelo e
no desenho da prévia aprovada: menu lateral no desktop, barra
inferior fixa no mobile (Início | Academias | Convites |
Auditoria, item ativo em pílula amarela, sem hambúrguer), modais
centralizados também no mobile e rodapé padrão do sistema.

O dono gerencia cada academia daqui, sem entrar na conta dela:
não há impersonação.

## Papel separado do admin da academia

Dono da plataforma é um papel próprio (`dono_plataforma`), fora dos
papéis de academia, com conta, login e rotas separados:

- Só entra username presente na allowlist
  `ERP_PLATFORM_OWNER_USERNAMES` do `.env` local (separados por
  vírgula). Sem allowlist configurada, ninguém entra (fail closed)
  e a tela de login avisa.
- `is_superuser`/`is_staff` não concedem o papel nem são
  necessários: admin de academia, mesmo superusuário, recebe 403
  em `/dono/` e nas ações; aluno e instrutor também.
- A conta do dono não entra pelo login da academia (`/`) nem
  acessa dashboard, perfil, pagamentos ou área do instrutor (403).
  Sessão de academia nunca abre `/dono/`; sessão do dono nunca
  abre a academia. Trocar de área é sair ou entrar pelo outro
  login, que faz flush da sessão anterior.
- Não há atalho para a área do dono nas telas da academia, e
  `/plataforma/` não existe mais (404 para todo mundo).
- Quem precisar dos dois papéis usa duas contas: uma de academia e
  outra, separada, de dono.
- Cadastro público não cria username da allowlist; a conta do dono
  nasce só pelo comando abaixo.

### Criar a conta do dono

Na máquina do dono, sem colar senha em chat:

```bash
python manage.py criar_dono_plataforma
```

O comando pede username, e-mail e senha por `getpass` (a senha não
aparece no terminal), valida a força, recusa username existente e
grava em `auth_user` com `is_superuser=False` e `is_staff=False`.
Depois, adicione o username a `ERP_PLATFORM_OWNER_USERNAMES` no
`.env` local, reinicie o servidor e acesse `/dono/login/`.

## Rotas

- `GET/POST /dono/login/` — login próprio do dono (mensagem única
  sem enumerar, trava de força bruta, conta ativa, allowlist).
- `POST /dono/sair/` — encerra a sessão do dono.

- `GET /dono/` — visão geral: KPIs (trial, ativas,
  suspensas/canceladas, convites pendentes), alertas automáticos
  (convite expirando em até 2 dias, trial vencendo em até 3 dias,
  academia suspensa), tabela de academias (3 linhas + Ver todas),
  busca e filtros por status/plano/módulo, convites pendentes,
  auditoria filtrável por academia e tipo de ação, e a seção
  Assinatura do sistema como próxima fase, sem valores.
- `POST /dono/academias/criar/` — cadastra em trial de
  14 dias, com configuração padrão, Pix manual ligado (demais
  métodos desligados) e convite do responsável criado. Depois de
  salvar, o modal fecha e a academia aparece na lista atualizada;
  o perfil só abre quando o dono clica para conferir ou editar.
- `POST /dono/academias/<id>/editar/` — salva dados e
  configuração. Slug é único; documento e telefone são gravados
  só com dígitos; e-mail é normalizado. Trocar responsável ou
  e-mail invalida o convite vigente e cria um novo. Tudo reflete
  em lista, KPIs, alertas, convites, checklist e auditoria.
- `POST /dono/academias/<id>/modulos/<modulo>/` — liga ou
  desliga um método de pagamento só naquela academia (Pix manual,
  Pix Automático, cartão recorrente, boleto híbrido, cartão
  parcelado, baixa manual), com auditoria.
- `POST /dono/academias/<id>/status/` — converter trial
  para ativa, suspender, reativar (volta ao status anterior;
  cancelada volta como trial de 14 dias) e cancelar. Suspender e
  cancelar exigem motivo, registrado na auditoria. Nada é apagado.
- `POST /dono/academias/<id>/convite/reenviar|cancelar/` —
  reemitir revoga o convite anterior e cria outro válido por
  7 dias; cancelar revoga o pendente. Só o hash do token fica no
  banco; o token cru nunca é gravado nem logado.
- `POST /dono/academias/<id>/implantacao/<item>/` — itens
  manuais do checklist (dados conferidos, configuração revisada).
  Os demais itens derivam de dados reais: módulos definidos,
  convite enviado e responsável aceitou.
- `POST /dono/academias.csv` — exporta as academias dos
  filtros atuais (ponto e vírgula, UTF-8 com BOM) e audita a
  exportação.

O perfil da academia é um modal largo com seis abas: Dados e
edição, Implantação e uso, Configuração, Módulos, Responsável e
convite e Status. Módulos e status valem na hora; dados e
configuração, ao salvar. Em qualquer ação bem-sucedida o modal
fecha e a lista, os KPIs e a auditoria já vêm atualizados, com a
mensagem de sucesso visível. Erro de validação reabre somente o
modal/aba correspondente, preservando os valores digitados.

## Migration 0003 (aplicada no banco de teste)

A prévia exige campos que a migration 0002 não tinha, então
`aluno/migrations/0003_area_do_dono.py` adiciona:

- `plataforma_academia.nome_responsavel` — nome do responsável
  pelo contrato, editável depois do cadastro;
- `plataforma_academia.status_anterior` — para reativar voltar
  ao status anterior à suspensão;
- `plataforma_academia.trial_termina_em` — fim do trial de
  14 dias, base dos alertas;
- `plataforma_academia.implantacao_dados_conferidos` e
  `implantacao_config_revisada` — itens manuais do checklist;
- `plataforma_convite_academia.enviado_em` — quando o e-mail do
  convite sair de verdade; nulo mostra "envio pendente".

O `sqlmigrate` da 0003 só adiciona colunas nessas duas tabelas.

## Sem tabelas, a tela degrada

Se as migrations 0002/0003 não estiverem aplicadas no alias
`erp` (ou o alias não estiver configurado), `/dono/` abre — só
depois do login do dono —
com aviso honesto de que as tabelas ainda não foram aplicadas,
sem dado de demonstração, sem erro 500 e sem gravar nada. É o
estado esperado ao puxar esta branch antes da etapa de migrate.

## Limites honestos desta etapa

- **Convite e primeiro acesso implementados** (ver
  `convite-primeiro-acesso.md`): emissão no cadastro/troca de
  responsável/reenvio, envio SMTP por ambiente e tela de aceite
  `/convite/<token>/` que cria a conta admin vinculada à academia.
  Enquanto a migration `0004` (vínculo) não for aplicada ou o SMTP
  não estiver configurado, o envio fica pendente com o motivo na
  tela — nunca fingido. Nenhum e-mail real é enviado em teste.
- **2FA da conta do dono** ainda não existe; entra antes da
  primeira venda, junto com o endurecimento do login.
- **Assinatura do sistema** é próxima fase: plano SaaS fica
  registrado, mas não há preço, cobrança nem histórico ainda.
- **Uso e limites** (alunos/instrutores por academia) aparecem
  quando as tabelas de domínio tiverem `academia_id`; nenhum
  número é estimado.
- Métodos de pagamento além do Pix manual são flags: ligar a
  flag não implementa o método, que entra por etapas validadas.

## Validação local (sem migrate)

```bash
git fetch origin
git checkout fase1
git pull
python manage.py test aluno --settings=erpway.test_settings
python manage.py check --settings=erpway.test_settings
python manage.py makemigrations --check --dry-run --settings=erpway.test_settings
python manage.py runserver
```

Criar a conta separada com `python manage.py
criar_dono_plataforma`, preencher `ERP_PLATFORM_OWNER_USERNAMES`
no `.env` local com o username criado, reiniciar e acessar
`/dono/login/`. Antes do migrate, o esperado é o aviso de tabelas
não aplicadas, KPIs zerados e nenhuma gravação. Conferir também
que a conta admin da academia recebe 403 em `/dono/` e que a
conta do dono não entra pelo login `/`. **Não rodar `migrate`
nesta etapa.**

## Aplicação futura das migrations

Etapa separada, com autorizacao propria, pelo roteiro provado em
`aplicar-migrations.md`: pre-checagem somente leitura
(`preparar_migrations_fase1`), backup completo conferido, comando
exato conforme o cenario e validacao cadastrando/editando uma
academia de teste, trocando o e-mail do responsavel, ligando e
desligando um modulo e mudando o status com motivo. Nao usar
`--fake-initial` para tudo: provado inseguro com registros
internos ausentes/parciais.
