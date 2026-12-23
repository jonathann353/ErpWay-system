# B04 — Trial que expira, flags que governam e limite do plano

Decisão de Jonathan (2026-12-23): **trial vencido é somente
leitura, sem operar**. Sem migration nova: o estado deriva da
data e das flags já existentes. Cobrança da assinatura SaaS
continua fora de escopo.

## Trial vencido: só leitura

Academia em `trial` com `trial_termina_em` no passado entra em
somente leitura automaticamente, por data, sem job: a sessão é
revalidada a cada requisição (B03) e o middleware recusa toda
escrita de domínio (POST/PUT/PATCH/DELETE) de admin, instrutor
e aluno daquela academia, com mensagem clara:

> Período de teste encerrado: a academia está somente leitura.
> Você pode consultar os dados, mas não cadastrar, editar,
> cobrar ou operar até a assinatura ser ativada.

- Leitura liberada: telas dos três papéis e relatórios.
- Escrita recusada no servidor: cadastro/edição/exclusão,
  planos, agenda, treino/exercício (inclusive marcar
  concluído), avaliação, convites de aluno/instrutor, gerar e
  cancelar Pix. A trava é o backend; o banner "Período de
  teste encerrado — somente leitura" com a data aparece nas
  três telas e os botões principais do aluno desabilitam.
- Exceções: sair, marcar notificações como lidas, aceitar
  convite, área do dono e o **webhook do Mercado Pago**, que
  continua reconciliando pagamento já gerado (quem pagou não é
  punido pelo fim do trial).
- Dono resolve na área dele, com confirmação e auditoria:
  **Converter para ativa** ou **Prorrogar trial** (+14 dias a
  partir de hoje ou do fim atual, o que for maior). A operação
  volta na requisição seguinte.
- Suspensa/cancelada mantém o bloqueio total anterior,
  distinto de somente leitura. Legado sem academia não muda.

## Flags que governam

Implementados e respeitados no servidor:

- `pix_manual`: desligado bloqueia gerar Pix (403 com motivo)
  e a tela do aluno mostra o aviso em vez do botão. Cancelar
  Pix já gerado continua possível.
- `aulas_experimentais`: desligado bloqueia agendar aula
  experimental.
- `notificacoes`: desligado, nenhum aviso novo é criado.
- `relatorios_pdf`: desligado bloqueia CSV e PDFs.

Métodos de pagamento futuros (`pix_automatico`,
`cartao_recorrente`, `boleto_hibrido`, `cartao_parcelado`,
`baixa_manual`) **não estão implementados**: o switch fica
desabilitado na área do dono e ligar pela API é recusado com
aviso honesto, sem gravar a flag. Eles entram em fase
seguinte, atrás das mesmas flags.

Configurações por academia (vencimento, assinaturas,
cobrança, matrícula, tolerância, bloqueio): só
`cadastro_somente_convite` tem efeito real hoje (B02). As
demais aguardam os módulos de cobrança/assinatura e não
fingem governar nada.

## Limite do plano SaaS

Limites configuráveis em `aluno/plataforma.py` (tabela
proposta, ainda não confirmada; não é cobrança):

- Essencial: até 100 alunos ativos
- Profissional: até 300
- Premium: até 700

Ao atingir o limite, cadastrar aluno ativo ou ativar aluno
inativo é recusado com mensagem de upgrade/inativar. Ninguém
existente é apagado ou inativado automaticamente. Cadastro
inativo continua permitido. Trial usa o limite do plano
escolhido. Plano desconhecido/sem plano não bloqueia
(legado). A área do dono mostra uso/limite reais do domínio
da academia; antes da migration 0006/backfill, mostra "uso
ainda não conferível" em vez de estimar.

## Alertas do dono

Trial vencido sai do KPI de trial ativo e ganha contagem
própria ("vencido(s) somente leitura"), alerta na lista de
atenção e status "Trial vencido (somente leitura)" na tabela
e no perfil da academia.

## Testes

206 testes (194 antes + 12 novos em `aluno/tests_b04.py`):
leitura com banner e escrita recusada nos três papéis,
webhook reconciliando, outra academia ativa intacta,
suspensa bloqueada, KPI/alerta/uso, prorrogar e converter
reabrindo, módulo não implementado recusado, Pix
desligado/ligado, limite bloqueando cadastro e ativação sem
tocar existentes. `check` limpo, `makemigrations --check`
sem mudanças (nenhuma migration nova).

## Roteiro noturno (B02 + isolamento + B04, sem migrate)

Na máquina, na pasta do ERP, branch `fase1` atualizada:

1. Suba o servidor como de costume. **Não** rode migrate:
   0005/0006 continuam não aplicadas.
2. B02: abra `/register/` — página "Acesso por convite", sem
   formulário. Cadastre aluno com e-mail de conta existente:
   nasce sem login vinculado.
3. Isolamento: com o admin vinculado, confira que só aparecem
   os dados da academia dele; dado legado sem academia não
   aparece.
4. B04: na área do dono, deixe uma academia de teste em trial
   com data vencida (ou aguarde vencer): admin/instrutor/
   aluno veem o banner e leem tudo, mas salvar/cadastrar/
   pagar é recusado com a mensagem. Prorrogue o trial no
   modal de Status e confira que volta a operar; converta
   para ativa e confira de novo.
5. Desligue o Pix manual da academia no dono: aluno não gera
   Pix e vê o motivo. Religue: volta ao normal.
6. Confira no dono: KPI de trial vencido, uso/limite do plano
   e switch de método futuro desabilitado.

Aplicar 0005/0006, reiniciar e backfill do legado seguem como
passo separado, com backup, plano e autorização.
