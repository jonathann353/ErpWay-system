# Fase 1 — B02: primeiro acesso de aluno e instrutor por convite

Correção do achado crítico B02 da auditoria profunda de
2026-12-23. O ataque era: alguém se registrava no cadastro
público com o e-mail de um aluno/instrutor futuro; quando o admin
cadastrava essa pessoa, o sistema vinculava automaticamente a
conta existente pelo e-mail (`ID_auth`) e o atacante entrava como
ela. E-mail digitado nunca prova posse da caixa de entrada.

## O que fecha

1. **Cadastro público não cria mais conta.** A rota `/register/`
   continua existindo só para explicar, em tela na identidade
   grafite/amarelo, que o acesso é por convite da academia. GET e
   POST não criam `auth_user` ativo nem conta órfã aproveitável.
   O link "Criar conta" do login vira "Acesso por convite".
2. **Nenhum vínculo automático por e-mail.** Cadastro e edição de
   aluno/instrutor, pelo ORM ou pelo fallback Supabase/API, nunca
   preenchem `ID_auth` a partir do e-mail — nem quando a conta
   existente é única e ainda não vinculada. `ID_auth` enviado no
   formulário também é ignorado: vínculo só nasce no aceite de
   convite.
3. **Caminho legítimo: convite de primeiro acesso.** Na área do
   admin, cada aluno/instrutor tem a ação **Convite** em modal
   (mesmo padrão das outras ações, sem impersonação). O admin
   confirma ou corrige o e-mail do cadastro e envia/reenvia.

## Convite de aluno/instrutor

- Token aleatório de uso único, válido por 7 dias; no banco fica
  só o hash (`plataforma_convite_primeiro_acesso.token_hash`). O
  token cru só existe no link do e-mail — nunca em tela, log ou
  auditoria.
- Reenviar revoga o pendente anterior na hora. Trocar o e-mail do
  cadastro, inativar ou excluir o registro também revoga o
  convite pendente.
- Envio por SMTP de ambiente, igual ao convite do responsável.
  Sem SMTP, sem a migration `0005` aplicada ou com recusa do
  servidor, o convite fica **envio pendente com o motivo** e o
  admin vê isso na mensagem — nunca "enviado" fingido. Motivos:
  `smtp_nao_configurado`, `migration_0005_pendente`,
  `falha_no_envio`.
- Aceite em `GET/POST /convite/primeiro-acesso/<token>/`: mostra
  nome e papel; a pessoa cria username e senha forte com
  confirmação. Conta comum (`is_superuser=False`,
  `is_staff=False`, nunca username da allowlist do dono), vínculo
  `ID_auth` somente no registro aluno/instrutor do convite,
  consumo do convite e auditoria gravam juntos ou nada grava. A
  linha do convite e a do registro são travadas: dois cliques não
  criam duas contas.
- Recusas com erro claro e sem conta parcial: link inválido,
  convite cancelado/expirado/já utilizado, registro inativo ou
  excluído, registro já vinculado, e-mail do cadastro trocado
  depois da emissão, username duplicado/reservado, **já existe
  conta com este e-mail** (conta existente nunca é vinculada pelo
  convite; a pessoa entra pelo login ou o admin revisa o caso),
  senha fraca ou divergente. Tentativas repetidas são limitadas
  por token + IP (429).
- Depois do aceite, a pessoa entra direto na área do papel dela
  (aluno no perfil, instrutor na dashboard dele). Convidado não
  entra em `/dono/` nem como outro papel.
- Admin só emite para registro ativo, com e-mail válido e ainda
  sem login. Erro no modal reabre o modal com o e-mail digitado
  preservado; sucesso fecha e volta para a lista com a mensagem.

Auditoria registra emissão, reenvio, revogação por troca de
e-mail/inativação, envio, falha de envio e aceite — sem token e
sem senha.

## Migration 0005 (gerada, não aplicada)

`aluno/migrations/0005_convite_primeiro_acesso.py` cria só a
tabela `plataforma_convite_primeiro_acesso` e seus índices —
`sqlmigrate` sem `ALTER`/`DROP` em tabela existente. O router
manda o model só para o alias `erp`, como as demais tabelas da
plataforma. Modelo próprio, separado do convite do responsável,
porque aluno/instrutor ainda não têm `academia_id` no domínio
(isolamento é o pacote B01, seguinte): inventar uma academia para
o convite seria dado falso.

Enquanto a `0005` não for aplicada no banco real, o admin não
consegue emitir convite de aluno/instrutor e a tela diz o motivo;
cadastro público fechado e fim do vínculo por e-mail valem desde
já, sem migration. Aplicar é etapa separada, com backup
conferido, plano conferido e autorização própria:

```bash
python manage.py preparar_migrations_fase1
python manage.py migrate aluno --plan --database=erp
python manage.py sqlmigrate aluno 0005 --database=erp
# só depois de backup + plano + autorização:
python manage.py migrate aluno --database=erp
python manage.py preparar_migrations_fase1
```

Esperado antes: cenário `pronto_0005` (0001–0004 aplicadas, 6 de
7 tabelas `plataforma_*`). O plano mostra só
`aluno.0005_convite_primeiro_acesso` e o SQL só cria a tabela
nova e índices. Depois: `ja_aplicadas`, 7 de 7. Nunca rodar
`migrate` sem `--database=erp`. Rollback da `0005`
(`migrate aluno 0004 --database=erp`) apaga a tabela nova e os
convites nela; com convites pendentes reais, restaurar o backup
é o caminho.

## Contas órfãs e legadas

Nada é apagado nem vinculado automaticamente. Contas criadas pelo
cadastro público antigo continuam existindo, mas sem vínculo novo
por e-mail elas não entram como aluno/instrutor. Para revisar
depois, sem dado pessoal na saída:

```bash
python manage.py diagnostico_vinculos_legados
```

Somente leitura, só contagens: contas ativas sem vínculo,
alunos/instrutores ativos sem login, `ID_auth` apontando para
conta inexistente, `ID_auth` duplicado, vínculo com e-mail
divergente do cadastro e convites pendentes/expirados. A decisão
sobre cada conta suspeita é manual, com a pessoa conferindo.

## Limites honestos

- B01 continua aberto: domínio sem `academia_id`, admin vinculado
  ainda enxerga dados de todas as academias. B02 fecha o
  pré-sequestro; não vende multi-tenant isolado.
- Conta legada já vinculada pelo caminho antigo continua
  vinculada; o diagnóstico só conta, não desfaz.
- Quem já tem conta com o e-mail do cadastro não recebe vínculo
  pelo convite. Recuperação de senha e vínculo assistido de conta
  existente são desenho futuro, com verificação — nunca por
  e-mail digitado.
- Sem a `0005` aplicada, aluno/instrutor novo nasce sem login e o
  convite não emite; o restante do sistema segue igual.

## Validação local (sem aplicar a 0005)

```bash
git fetch origin
git checkout fase1
git pull
python manage.py test aluno --settings=erpway.test_settings
python manage.py check --settings=erpway.test_settings
python manage.py makemigrations --check --dry-run --settings=erpway.test_settings
python manage.py sqlmigrate aluno 0005 --settings=erpway.test_settings
python manage.py preparar_migrations_fase1
python manage.py runserver
```

Esperado: suíte verde, `No changes detected`, SQL da `0005` só
com `CREATE TABLE plataforma_convite_primeiro_acesso` e índices,
pré-checagem em `pronto_0005`. Com dados de teste: abrir
`/register/` mostra acesso por convite e não cria conta; cadastrar
aluno com e-mail de conta existente não vincula login; na ação
**Convite** do aluno/instrutor, sem a `0005` aplicada a mensagem
diz que aguarda a migration. **Não aplicar `migrate` nesta
etapa** sem backup, plano e autorização separados.
