# Gateway de pagamentos por academia

Regra: a mensalidade do aluno é cobrada na conta do gateway da
própria academia; o dinheiro cai na academia. A assinatura SaaS do
WayGym segue separada, na conta da Gestão Way. Nenhum número de
cartão é guardado no WayGym (tokenização no navegador, pela
biblioteca do Mercado Pago; só o token de uso único chega ao
servidor).

## Modalidades implementadas

Fluxo padrão de mercado: aluno escolhe o método em
**Formas de pagamento** (`/pagamento/<aluno>/metodos/`), autoriza
a recorrência uma vez, o provedor cobra no vencimento e retenta
em falha, falha avisa aluno e admin, cancelamento pelo aluno ou
pelo admin, cada ciclo vira cobrança com histórico/recibo e o
admin acompanha a inadimplência em **Financeiro**.

- **Pix manual**: QR na hora, como já funcionava.
- **Cartão recorrente**: assinatura Mercado Pago sem plano
  associado (`POST /preapproval`, `status: authorized`,
  `card_token_id`); o Mercado Pago agenda, cobra e retenta;
  cancelamento `PUT /preapproval/{id}`; ciclos espelhados de
  `/authorized_payments/search` pelo comando diário.
- **Cartão parcelado**: `POST /v1/payments` com token,
  `installments` de 1 a 12, idempotência determinística.
- **Boleto híbrido**: boleto (`bolbradesco`, endereço completo
  obrigatório) + QR Pix da mesma cobrança; pagando um, o webhook
  baixa e cancela o outro.
- **Pix Automático**: o Mercado Pago **não oferece** o método em
  Assinaturas (documentação oficial de métodos por país), então
  roda na API Pix padrão do Banco Central (`/rec` + `/cobr`,
  retentativa pós-vencimento) no PSP da própria academia,
  configurado em Financeiro (URL da API Pix, chave Pix e token
  cifrado). A autorização acontece no app do banco do aluno pelo
  QR da recorrência. Exige PSP/banco da academia habilitado a
  receber Pix Automático (CNPJ e homologação do PSP); recusa do
  PSP aparece com o motivo, sem fingir aprovação.
- **Baixa manual**: recepção registra recebimento fora do
  sistema, com autor e aviso.

Método só cobra com a flag ligada **e** a conta da academia
conectada (Pix Automático: PSP conectado). Sem isso, recusa
honesta. Valor sempre do plano do aluno, lido no servidor.
Webhook assinado confere valor/estado no provedor e baixa de
forma idempotente.

## Operação

- Comando diário (cron): `python manage.py cobrancas_recorrentes`
  envia a cobrança Pix Automático do ciclo (2–10 dias antes do
  vencimento) e sincroniza estado/falhas das assinaturas.
- Ativação: migrations `0019` e `0020` pelo ritual
  (`pronto_0019`/`pronto_0020`, backup conferido, frase digitada),
  deploy manual no staging, conectar conta de teste da academia
  (Access Token, Public Key, segredo de webhook) e provar cada
  método com credencial de teste antes de produção.
