# Roteiro de validação noturna — B02, isolamento, B04, B06+B07, importador

Um roteiro só, na ordem, para testar tudo de uma vez na
máquina local. **Não aplicar migrations neste roteiro**:
`0005`, `0006`, `0007` e `0008` estão geradas e não aplicadas; aplicar
é passo separado, com backup conferido, plano e autorização.
Sem aplicar, o esperado é o sistema avisar honestamente onde a
migration falta (convite de primeiro acesso, isolamento no
banco, ativação do 2FA e importador), sem quebrar as telas.

## 1. Atualizar e rodar os testes

Na pasta do repositório ERP, branch `fase1`:

```
git pull
python -m pip install -r requirements.txt
python manage.py test aluno.tests aluno.tests_aula_experimental aluno.tests_b01 aluno.tests_b02 aluno.tests_b04 aluno.tests_b06_b07 aluno.tests_convite aluno.tests_convite_automatico aluno.tests_deteccao_tabelas aluno.tests_dono aluno.tests_editar_instrutor aluno.tests_fase6 aluno.tests_foto_logo aluno.tests_importacao aluno.tests_inativacao_login_email aluno.tests_kpi_avaliacao aluno.tests_mobile_ciencia aluno.tests_modal_cadastro aluno.tests_nome_academia aluno.tests_notificacoes aluno.tests_orm_transitorio aluno.tests_pacote_instrutor aluno.tests_plano_instrutor_obrigatorios aluno.tests_pre_migration aluno.tests_regressao_nomes aluno.tests_servicos aluno.tests_sete_pontos_visuais aluno.tests_sobrenome_carga aluno.tests_tabelas_legadas aluno.tests_validade_notificacoes aluno.tests_vinculo_aluno_instrutor aluno.tests_vinculo_legado aluno.tests_zerar_banco --settings=erpway.test_settings
python manage.py check
python manage.py makemigrations --check --dry-run
```

Esperado: **289 testes OK**, check sem issues, nenhuma
migration nova detectada. (A lista explícita de módulos é a
suíte completa; `manage.py test aluno` sozinho encontra só
parte dos testes.)

## 2. Subir o servidor local e abrir as três telas

```
python manage.py runserver
```

- Admin, instrutor e aluno abrem como antes (correção de
  2026-12-23: antes das migrations as três telas deram 500 por
  leitura ORM pedindo `academia_id` e contexto paralelo
  reutilizado; agora a leitura pede só as colunas que existem,
  a escrita segue pelo caminho legado e cada busca paralela tem
  seu contexto), identidade
  grafite/amarelo, rodapé "© 2026 ERP Way. Todos os direitos
  reservados.".
- Aviso de migrations não aplicadas no runserver pode ser do
  SQLite local: **não rodar `migrate` sem `--database=erp`** —
  e neste roteiro, não rodar migrate nenhum.

## 3. B02 — acesso só por convite

- Abrir `/register/`: página "Acesso por convite" (410), sem
  criar conta.
- Como admin, tentar emitir convite de primeiro acesso de um
  aluno/instrutor: sem a `0005` aplicada, o aviso diz que
  aguarda a migration. Nada quebra.

## 4. B01+B03+B05 — isolamento (código)

- As telas da academia atual seguem normais. O isolamento no
  banco só entra com a `0006` aplicada e o backfill feito, no
  passo separado; hoje vale a prova dos testes automatizados.

## 5. B04 — trial, flags e limites

- Na área do dono, abrir uma academia: módulos Pix manual,
  aulas experimentais, notificações e relatórios têm switch;
  métodos futuros aparecem desabilitados, sem fingir que
  funcionam.
- Academia em trial vencido (se houver uma de teste): banner
  de somente leitura nas telas e escrita recusada no servidor;
  dono prorroga (+14 dias) ou converte para ativa e a operação
  volta.

## 6. B06 — Pix

- Como aluno, gerar Pix duas vezes seguidas (clique duplo):
  o segundo clique devolve o **mesmo** QR, sem criar outro.
- Cancelar o Pix pendente e gerar de novo: nasce um Pix novo.
- Não pagar de verdade neste roteiro; QR de teste basta.

## 7. B07 — produção e 2FA

- Login do dono segue como antes (sem 2FA, entra e vê o
  convite para ativar quando a tabela existir).
- Abrir **Dois fatores** na área do dono: sem a `0007`
  aplicada, a tela avisa que a tabela ainda não foi aplicada.
  Ativação de verdade só depois do passo de migrations, com
  `ERP_2FA_ENCRYPTION_KEY` definida no `.env`.
- Local em HTTP continua funcionando com `DJANGO_DEBUG=True`.

## 8. Reconciliação Pix (somente leitura)

```
python manage.py reconciliar_pix
```

Esperado: contagens e ids mascarados, "nada foi gravado".
Sem o alias `erp` configurado, ele avisa e não lê nada.

## 9. Importador e onboarding

- Como admin vinculado, abrir **Importação** no menu: sem a
  `0008` aplicada, a tela avisa que aguarda a migration e não
  grava nada. Baixar o modelo CSV funciona.
- Como aluno/instrutor, **Meu cadastro** abre ou avisa da
  migration, sem travar o uso; instrutor vê **Conferência**
  no menu.
- Importação de verdade (prévia, confirmar, desfazer, fila
  aluno → OK instrutor → validar admin) só depois do passo
  de migrations, com planilha de teste.

## Depois do roteiro

Reportar o que passou e o que quebrou, com print ou a linha
exata do erro (nunca log cru nem segredo). O passo seguinte,
separado e com autorização, é aplicar `0005` → `0006` →
`0007` → `0008` com backup conferido e plano, fazer o
backfill do isolamento, ativar o 2FA do dono e testar a
importação com planilha de teste.

## 10. Fase 2 — views por domínio (sem mudar comportamento)

A Fase 2 só reorganiza o código em `aluno/dominios/`
(core, contas, academia, treinos, pagamentos, plataforma).
Nada muda na tela: mesmas rotas, textos e fluxos dos itens
acima. Na validação, basta confirmar que as três telas, o
login do dono e o Pix de teste se comportam como antes;
qualquer diferença é regressão e deve ser reportada com a
tela e a linha exata do erro.

## 11. Fase 3 — camada de serviço e views finas

A Fase 3 só move a regra das views para serviços por
domínio (`docs/fase3/camada-de-servico.md`). Nada muda na
tela: mesmas rotas, textos, status e fluxos dos itens
acima. Na validação, repetir o essencial de cada área e
confirmar o comportamento de antes:

- Login da academia e login do dono (inclusive senha
  errada: mesma mensagem única; dono não entra pela
  academia nem admin pela área do dono).
- Dashboard admin: cadastrar/editar aluno e instrutor em
  modal, plano, aula experimental, excluir/inativar.
- Perfil do aluno: treino do dia, GIF, marcar exercício
  feito (não desmarca), avaliação e pagamentos.
- Dashboard do instrutor: só os alunos dele; criar treino
  e exercícios; salvar avaliação.
- Pix de teste: gerar, clique duplo devolve o mesmo QR,
  cancelar e gerar de novo. Não pagar de verdade.
- Convites: emitir/reenviar aluno/instrutor e aceite pelo
  link; responsável aceita e entra como admin.
- Dono: cadastrar/editar academia, módulo, status
  (prorrogar trial/converter), convite, implantação, CSV.
- Relatórios CSV/PDF e importação: sem as migrations
  aplicadas, os avisos honestos de antes.
- Trial vencido: telas em somente leitura e escrita
  recusada, como no item 5.

Qualquer diferença é regressão da refatoração: reportar a
tela e a linha exata do erro (nunca log cru nem segredo).

## 12. Fase 4 — API Flask aposentada no ERP

A Fase 4 remove do ERP o cliente da API Flask, a URL do
Render, o retry de cold start e a `API_FLASK_KEY`
(`docs/fase4/aposentadoria-api-flask.md`). Com o ORM
configurado nada muda na tela; sem ORM, o fallback é o
Supabase direto, como no resto do sistema. Na validação:

- Repetir o essencial do item 11 (logins, dashboard,
  perfil/GIF/exercício, instrutor, Pix de teste, convites,
  dono, relatórios/importação, trial somente leitura).
- Cadastrar aluno, criar treino e exercícios, marcar
  exercício feito e salvar avaliação: mesmos resultados
  de antes, sem esperar a API acordar.
- Apagar `API_FLASK_KEY` do `.env` local: o sistema sobe e
  opera igual; a variável não é mais lida.
- Não desligar nada no Render ainda: desligar o serviço,
  revogar a chave e arquivar o repositório da API são
  passos futuros, depois desta validação.

## 13. Fase 6 — produção preparada e LGPD (sem deploy)

Nada foi publicado nem aplicado no banco: a migration `0009`
(consentimento/solicitação) entra no mesmo passo separado das
`0005`–`0008` (backup novo conferido, pré-checagem, plano,
autorização, `migrate aluno --database=erp`). Detalhes em
`docs/fase6/producao-e-lgpd.md` e checklist em
`docs/fase6/checklist-pre-deploy.md`. Na validação local:

- Abrir `/privacidade/` e `/termos/` deslogado, no desktop e
  no celular: identidade grafite/amarelo, texto do ERP Way,
  links no login e nos rodapés. Conferência visual que o
  ambiente efêmero não pôde fotografar.
- Abrir `/healthz/`: JSON curto com `status ok`, sem dado
  pessoal.
- Aceitar um convite de teste sem marcar a ciência de
  privacidade/termos: recusa sem criar conta. Marcando, aceita
  — ou avisa que aguarda a migration `0009`, se ela ainda não
  tiver sido aplicada. Mesmo comportamento ao salvar no
  "Meu cadastro"; "Pular por agora" segue livre.
- Como aluno/instrutor, menu "Meus dados": exportar JSON e CSV
  (só os próprios dados) e solicitar exclusão (fica pendente,
  nada some). Como admin, menu "Privacidade": exportar a
  academia e decidir a solicitação — aprovar anonimiza e o
  pagamento continua no histórico sem o nome; recusar guarda o
  motivo. Dono da plataforma não entra em "Meus dados".
- Rodar `python manage.py retencao_dados` (dry-run, só
  contagens) e `python manage.py verificar_backup <arquivo>`
  no backup mais recente: nenhum dos dois grava nem apaga.
- Repetir o essencial do item 11: logins, três telas, Pix de
  teste, convites, dono e trial somente leitura. Qualquer
  diferença é regressão: reportar tela e linha exata do erro,
  nunca log cru nem segredo.

## 14. Pos-migrations e backfill: vincular contas legadas

Depois de aplicar `0005`-`0009` (backup conferido, plano e
autorizacao, `migrate aluno --database=erp`) e rodar o
backfill para a academia, os dados ja sao da academia, mas a
conta admin antiga ainda nao tem vinculo e ve a tela vazia
(escopo legado nulo). Aluno/instrutor entra pelo `ID_auth` que
ja existia; a busca do login roda sem o escopo da sessao
anterior, e `ID_auth` duplicado e recusado com mensagem.

Vincular o admin e assistido e nomeado, nunca por e-mail
(B02 continua fechado). Primeiro o dry-run, so relatorio:

```
python manage.py vincular_contas_legadas --academia-id 1 --admin-username <username-do-admin>
```

O relatorio reconhece aluno/instrutor com `ID_auth` unico na
academia, sinaliza e-mail divergente e recusa duplicado/sem
conta listando so papel+codigo. Conferido, aplicar:

```
python manage.py vincular_contas_legadas --academia-id 1 --admin-username <username-do-admin> --aplicar
```

Grava em transacao, com auditoria; rodar de novo nao muda
nada. Depois sair e entrar de novo: o admin ve os dados da
academia, aluno/instrutor entram nos seus registros e outra
academia continua isolada. Se a conta nomeada tambem for
aluno/instrutor por `ID_auth`, o comando recusa ate repetir
com `--confirmo-que-e-admin`.

2FA do dono: gerar a chave localmente, sem mostrar o valor,
acrescentar `ERP_2FA_ENCRYPTION_KEY=<valor-gerado>` ao `.env`
local (nunca no chat nem no repositorio) e reiniciar o
servidor antes de ativar em `/dono/dois-fatores/`.
