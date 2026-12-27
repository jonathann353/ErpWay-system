# Gateway de pagamentos por academia

Regra: a mensalidade do aluno é cobrada na conta do gateway da
própria academia; o dinheiro cai na academia. A assinatura SaaS do
WayGym segue separada, na conta da Gestão Way. Nenhum número de
cartão é guardado no WayGym (tokenização fica no gateway).

## O que funciona hoje

- Admin da academia configura em **Financeiro** (`/financeiro/`):
  gateway Mercado Pago, ambiente teste/produção, Access Token e
  segredo de webhook cifrados no banco (nunca voltam para a tela),
  Public Key e as formas de pagamento aceitas.
- Pix manual do aluno usa a conta da academia quando configurada;
  sem configuração (ou antes da migration 0019), usa a credencial
  global do ambiente, rotulada como legado na tela.
- Webhook aceita a assinatura do segredo global ou do segredo da
  academia e confirma o estado no provedor; baixa idempotente
  como antes.

## Fase seguinte (flags, recusa honesta)

Pix Automático, cartão recorrente, boleto híbrido, cartão
parcelado e baixa manual aparecem como "em breve": marcar a flag
não cobra nada até a integração ser aprovada e provada em staging.
Método desligado ou não implementado recusa com mensagem clara.

## Ativação

Migration `0019_gateway_academia` pelo ritual
(`pronto_0019`, backup conferido, frase digitada), depois deploy
manual no staging e conexão da conta de teste da academia.
