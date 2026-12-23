# Fase 1 — Router e models da plataforma (migration 0002, sem aplicar)

Este pacote cria, **só no código**, as primeiras tabelas novas do
produto multi-tenant e o roteamento que garante que elas nasçam no
PostgreSQL (alias `erp`), nunca no SQLite local. **Nenhum `migrate`
foi aplicado** e nenhuma tela usa estes models ainda: telas, papéis,
Pix, notificações e o fallback Supabase/API Flask seguem exatamente
como estavam.

## O que entrou

- `erpway/database_router.py` (`PlataformaRouter`, ligado em
  `DATABASE_ROUTERS`):
  - leitura/escrita dos models da plataforma vão para o alias `erp`
    quando ele está configurado (`ERP_DB_*` preenchidos);
  - sem o alias, o router não inventa destino, mas
    `allow_migrate` continua recusando essas tabelas no `default`:
    um `migrate` distraído não cria tabela de produto no SQLite;
  - os demais apps não são bloqueados no `erp`, para o primeiro
    registro das migrations internas do Django cujas tabelas já
    existem ser possível (roteiro em `aplicar-migrations.md`);
  - models espelho e `auth_user` não mudam: espelhos já usam
    `.using("erp")` nas camadas de leitura/escrita.
  - Nos testes (`erpway.test_settings`) o router sai de cena e as
    tabelas nascem no SQLite efêmero; o comportamento do router é
    provado por testes unitários próprios.
- `aluno/models_plataforma.py`, com a migration
  `aluno/migrations/0002_plataforma_router_models.py` gerada e
  **não aplicada**. O `sqlmigrate` dela só emite `CREATE TABLE`/
  `CREATE INDEX` das 5 tabelas novas — nenhum `ALTER`/`DROP` em
  tabela existente:
  - `plataforma_academia`: a academia cliente (tenant), com ciclo
    de vida trial/ativa/suspensa/cancelada, responsável pelo
    contrato e nome do plano do SaaS (preço/cobrança são etapa
    comercial posterior, fora deste pacote);
  - `plataforma_configuracao_academia`: políticas por academia
    (vencimento no aniversário ou dia fixo com constraint no banco,
    assinatura principal+adicionais ou única, cobrança consolidada
    ou separada, cadastro por convite, matrícula, tolerância e
    bloqueio) — variação é configuração, nunca fork;
  - `plataforma_modulo_academia`: feature flags por academia.
    Sem linha, vale o padrão de `aluno/plataforma.py`: Pix manual,
    aulas experimentais, notificações e relatórios ligados; Pix
    Automático, cartão recorrente, boleto híbrido, cartão parcelado,
    baixa manual e régua de cobrança desligados até validação e
    ativação pelo dono da plataforma no perfil da academia, sem
    interromper as outras;
  - `plataforma_convite_academia`: convite de primeiro acesso com
    papel (owner/admin/recepção/instrutor/aluno), prazo e uso
    único. Só o hash do token fica no banco; o token cru vai apenas
    no link do e-mail. Convite pendente é único por
    academia+e-mail+papel. É o caminho do responsável pelo contrato
    e, depois, de instrutor/aluno — substituindo o cadastro público
    que hoje cria conta órfã;
  - `plataforma_auditoria`: trilha de quem fez o quê, em qual
    academia e quando, incluindo ações do dono da plataforma e
    suporte como exceção auditada — nunca impersonação silenciosa.
    Registro de auditoria não se edita nem se apaga pela aplicação.
- Isolamento: configuração, módulos, convites e auditoria carregam
  `academia_id` e expõem `objects.da_academia(academia_id)` (sem
  academia, consulta vazia). Configuração/flag de uma academia não
  vaza para a outra — provado por teste com duas academias.
- Padrões continuam vindo de `aluno/plataforma.py`:
  `Academia.configuracao_efetiva()`, `modulos_efetivos()` e
  `modulo_ativo(nome)` aplicam as sobreposições da academia sobre
  os padrões da plataforma.

## Limites honestos

- Sem tela nova: área do dono da plataforma, cadastro de academia,
  ativação de módulos e envio do e-mail de convite são o próximo
  pacote, sobre estes models.
- As tabelas atuais de domínio ainda não têm `academia_id`; o
  isolamento delas entra em pacote próprio, com backfill pensado
  para o banco novo. Hoje o isolamento provado é o das tabelas da
  plataforma e a regra pura de `aluno/plataforma.py`.
- `auth_user.possui_pagamento` e as 5 tabelas legadas seguem fora
  das migrations, preservadas.
- Auditoria é imutável pela aplicação (save/delete recusados);
  quem tem acesso direto ao banco continua podendo mexer — por isso
  o acesso ao PostgreSQL segue restrito e auditado fora daqui.

## O que NÃO rodar ainda

- **Não rode `migrate`** — nem no `default`, nem com
  `--database=erp`. O aviso de migrations não aplicadas no
  `runserver` (agora 0001 + 0002) é esperado e não afeta as telas.

## Aplicação futura (etapa própria, com validação do Jonathan)

A aplicacao segue o roteiro provado em `aplicar-migrations.md`:
pre-checagem somente leitura (`preparar_migrations_fase1`), backup
completo conferido e o comando exato conforme o cenario
(`migrate aluno --database=erp`, registrando as internas com
`--fake` antes apenas quando nao ha registro nenhum). A sequencia
antiga com `--fake-initial` para tudo foi provada insegura com
registros internos ausentes/parciais e nao deve ser usada.

Rollback antes da aplicação é só reverter o commit. Depois de
aplicada, desfazer a `0002` apaga as tabelas novas (ainda vazias no
início) — por isso a aplicação é etapa separada, com backup.
