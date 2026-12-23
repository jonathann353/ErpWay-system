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
python manage.py test aluno.tests aluno.tests_dono aluno.tests_convite aluno.tests_b01 aluno.tests_b02 aluno.tests_b04 aluno.tests_b06_b07 aluno.tests_importacao --settings=erpway.test_settings
python manage.py check
python manage.py makemigrations --check --dry-run
```

Esperado: **240 testes OK**, check sem issues, nenhuma
migration nova detectada. (A lista explícita de módulos é a
suíte completa; `manage.py test aluno` sozinho encontra só
parte dos testes.)

## 2. Subir o servidor local e abrir as três telas

```
python manage.py runserver
```

- Admin, instrutor e aluno abrem como antes, identidade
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
