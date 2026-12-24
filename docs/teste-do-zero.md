# Teste do sistema completo do zero

Objetivo: provar o caminho de um cliente novo, sem dado legado
escondendo erro. Banco de teste zerado por completo, inclusive a
conta do dono da plataforma, mantendo só a estrutura das tabelas e
as migrations aplicadas.

## Antes de zerar

1. Backup do banco atual fora do banco, arquivo conferido
   (tamanho e hash anotados). Zerar não tem desfazer.
2. Simulação, que não apaga nada e mostra tabela por tabela:

   ```bash
   python manage.py zerar_banco_teste
   ```

   Conferir: banco mascarado é o de teste, tabelas desconhecidas
   listadas são mesmo para não tocar, total faz sentido.
3. Aplicar, só depois da simulação conferida:

   ```bash
   python manage.py zerar_banco_teste --aplicar --backup-conferido \
       --confirmo "ZERAR TUDO INCLUSIVE DONO"
   ```

   Sucesso esperado: todas as tabelas listadas com 0 registros,
   estrutura e migrations intactas. O comando recusa fora de
   ambiente de teste, sem backup declarado ou sem a frase exata.

## Tabelas legadas (opcional, passo separado)

`administrativo`, `agendamentos`, `bloqueios_horario`,
`agendamento_log` e `messages` não são lidas nem escritas pelo
código atual (prova por busca no repositório em 2026-12-24; a
`messages` legada não é o framework de mensagens do Django, que
guarda na sessão/cookie). A cadeia de views legadas que apareceu
nas simulações reais também não é usada por nenhum código:
`vw_agendamentos_mobile` e `vw_calendario_agendamentos` leem
`vw_agendamentos_completo`, que lê `agendamentos`. As três entram
na mesma exclusão, dependentes primeiro e todas antes das tabelas. Para excluir de vez, com o mesmo backup conferido:

```bash
python manage.py excluir_tabelas_legadas
python manage.py excluir_tabelas_legadas --aplicar --backup-conferido \
    --confirmo "EXCLUIR TABELAS LEGADAS"
```

A simulação mostra contagens, as views conhecidas e dependências
externas; aplicar recusa se algum objeto de fora da lista tiver
chave estrangeira ou view apontando para uma legada ou para uma
view conhecida, e roda numa transação única sem CASCADE,
excluindo as views dependentes antes da que leem e todas antes
das tabelas. View ou tabela já ausente é apenas listada.
Depois da exclusão, a simulação do `zerar_banco_teste`
lista as legadas como ausentes ignoradas, o que é o esperado.

## Roteiro, na ordem

Anotar cada erro com tela, papel e passo. Não pular passo: o erro
de um passo costuma aparecer no seguinte.

1. **Dono da plataforma.** `python manage.py criar_dono_plataforma`,
   username conferido em `ERP_PLATFORM_OWNER_USERNAMES` no `.env`,
   login em `/dono/login/`, 2FA ativado em `/dono/dois-fatores/`
   (códigos de recuperação guardados fora do computador).
   Sucesso: área do dono abre vazia, sem academia; dono não entra
   nas telas da academia e login da academia não abre `/dono/`.
2. **Academia.** Dono cadastra a academia com responsável e e-mail
   reais de teste, plano e módulos. Sucesso: academia nasce em
   trial de 14 dias, convite do responsável sai por e-mail.
3. **Convite e admin.** Responsável abre o convite, cria a conta e
   entra como admin só da própria academia. Sucesso: telas abrem
   com o nome da academia, vazias, sem dado de outra academia;
   `/register/` continua fechado (410).
4. **Plano, instrutor e aluno.** Admin cadastra plano, instrutor
   (com sobrenome) e aluno ligado a plano e instrutor. Campo
   obrigatório vazio fica vermelho; salvando certo o modal fecha
   com popup de sucesso e a lista atualiza.
5. **Convites de primeiro acesso.** Ao cadastrar instrutor e
   aluno com e-mail, o convite sai automaticamente e o popup diz
   enviado ou pendente com o motivo; na lista, o marcador mostra
   Convite enviado/pendente e o botão vira Reenviar convite.
   Cada um cria a própria conta pelo link. Sucesso: aluno vê só
   o dele, instrutor vê só os alunos dele, admin não entra no
   perfil de ninguém. Importação não dispara e-mail em massa:
   convites importados saem em ondas pelo botão da lista.
6. **Completar cadastro e conferência.** Aluno completa o cadastro
   no modal marcando a ciência de privacidade/termos; instrutor
   recebe a notificação, dá OK ou sinaliza divergência; admin
   recebe e valida. Sucesso: cada notificação chega só a quem age,
   card Nova vira Lida ao tocar e abre a tela do assunto.
7. **Treino, exercício e carga.** Instrutor cria treino e
   exercícios com carga em kg; aluno vê o treino com GIF e carga,
   marca exercício concluído e não consegue desmarcar. Sucesso:
   mesmo valor em tela do instrutor, do aluno e no PDF.
8. **Avaliação física.** Instrutor registra avaliação; aluno vê o
   resultado. Sucesso: IMC e valores iguais nas duas telas.
9. **Agenda.** Admin agenda aula experimental e atribui instrutor;
   instrutor vê na tela dele e recebe notificação.
10. **Pix.** Aluno gera Pix pelo valor do plano, cancela e gera de
    novo; pagamento aprovado notifica só o admin, nunca o
    instrutor. Sucesso: QR e valor sempre do plano atual, sem
    duplicar cobrança do mesmo mês.
11. **Notificações.** Repetir os eventos acima conferindo sino,
    contador, marcar uma lida tocando no card, marcar todas como
    lidas e o texto com quem fez, sobre quem e quando.
12. **Relatórios.** Admin emite CSV e PDF; instrutor e aluno
    baixam o que é deles. Sucesso: números batem com as telas,
    nome da academia no relatório, sem dado de outra academia.
13. **Importação.** Admin importa uma planilha pequena de teste
    (instrutor, plano, alunos), confere a prévia, confirma e
    reimporta a mesma planilha. Sucesso: prévia não grava,
    confirmação grava uma vez, reimportação não duplica.
14. **Trial vencido.** Dono volta a data do trial para o passado
    (ou aguarda vencer) e confere as três telas. Sucesso: somente
    leitura com aviso, escrita recusada no servidor; dono estende
    o trial ou ativa e a operação volta.
15. **LGPD.** Aluno exporta os próprios dados em `/meus-dados/` e
    pede exclusão; admin decide. Sucesso: exportação só com o que
    é dele, pedido decidido com registro, financeiro e auditoria
    preservados anonimizados.

## Fechamento

- Lista de erros encontrados, por passo, vira pacote de correção.
- Conferir `python manage.py preparar_migrations_fase1` em
  `ja_aplicadas` e a suíte completa verde antes de declarar o
  teste do zero fechado.
