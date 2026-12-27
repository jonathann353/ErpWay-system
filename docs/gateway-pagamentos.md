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

## Conexão autorizada (OAuth)

Padrão de mercado: em **Financeiro**, a academia clica
**Conectar Mercado Pago**, autoriza a aplicação WayGym na conta
dela (state anti-CSRF ligado à sessão/academia + PKCE S256) e
volta pelo callback `/financeiro/mercadopago/callback/`, que
troca o código por access/refresh tokens da academia. Tokens
ficam cifrados, nunca aparecem na tela, e os métodos existentes
passam a cobrar na conta conectada. O access token vale 180
dias e é renovado automaticamente antes de vencer (refresh com
trava, porque o refresh token rotaciona). **Desconectar** apaga
os tokens do WayGym; como o Mercado Pago não documenta endpoint
público de revogação, a academia também remove a autorização na
conta dela. Colar a chave da conta continua como alternativa
avançada recolhida na tela.

Pré-requisitos da aplicação WayGym (uma vez, no painel do
Mercado Pago): aplicação do tipo marketplace, Redirect URL
estática igual a `MERCADO_PAGO_OAUTH_REDIRECT_URI` (ou
`ERP_BASE_URL` + `/financeiro/mercadopago/callback/`), permissão
de acesso offline ligada e PKCE habilitado. Variáveis só no
servidor: `MERCADO_PAGO_OAUTH_CLIENT_ID`,
`MERCADO_PAGO_OAUTH_CLIENT_SECRET`,
`MERCADO_PAGO_OAUTH_REDIRECT_URI`, `MERCADO_PAGO_OAUTH_PKCE`,
`MERCADO_PAGO_OAUTH_TEST_TOKEN`. Sem elas, o botão não aparece e
a tela diz que a conexão está em preparação. Se o Mercado Pago
exigir aprovação da aplicação para marketplace, a recusa dele
aparece com o motivo, sem fingir conexão. Ativação: migration
`0021` pelo ritual (`pronto_0021`), variáveis no ambiente e
prova com conta de teste antes de produção.

## Multi-gateway e banco direto

A academia escolhe o gateway dela em **Financeiro** para não
engessar nem perder cliente; o dinheiro sempre cai na conta da
academia:

- **Mercado Pago**: conexão autorizada OAuth (acima) ou chave;
  Pix, Pix Automático via PSP, cartão recorrente/parcelado,
  boleto híbrido, baixa manual.
- **Asaas**: chave da conta; Pix, boleto, cartão parcelado e
  fatura recorrente pela conta Asaas da academia.
- **PagBank**: token da conta; Pix e boleto pela API de Pedidos,
  cartão parcelado por checkout hospedado. Cartão recorrente não
  é oferecido nesta integração (API de Assinaturas é produto
  separado) e recusa com mensagem honesta.
- **Pagar.me**: chave secreta da conta; Pix, boleto, cartão
  parcelado e assinatura por link de pagamento (plano criado na
  conta da academia).
- **Stripe**: conexão autorizada Connect (plataforma WayGym,
  `STRIPE_CONNECT_CLIENT_ID` + `STRIPE_PLATFORM_SECRET_KEY` só no
  servidor); checkout hospedado com cartão recorrente/parcelado,
  Pix e boleto na conta Stripe da academia.
- **Banco direto**: sem intermediário. Pix pela chave da academia
  com BR Code copia-e-cola gerado pelo WayGym (valor e referência
  da cobrança) e baixa na conferência manual; Pix Automático e
  boleto pela API do banco/PSP dela quando houver credencial
  configurada em Financeiro.

Checkout do aluno é uma tela só no padrão de mercado: total,
lista de métodos com aprovação, cartão salvo mascarado quando
houver, novo cartão, Pix, boleto e **Confirmar pagamento**.
Webhook dos gateways em `/webhook/<gateway>/` só baixa com o
segredo configurado da academia e valor conferido; sem segredo,
recusa. Nada disso foi provado contra conta real ainda: provar
cada gateway com credencial de teste antes de vender.
