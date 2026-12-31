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
  `card_token_id`, `back_url`); o Mercado Pago agenda, cobra e
  retenta; cancelamento `PUT /preapproval/{id}`; ciclos
  espelhados de `/authorized_payments/search` pelo comando
  diário. **Teste**: Assinaturas não emite credencial de teste
  — com `TEST-` o `/preapproval` responde `Resource not found`.
  Provar com duas contas de teste do mesmo país: credenciais
  de **produção da conta vendedora de teste** (Access Token e
  Public Key) em Financeiro e e-mail do aluno igual ao do
  comprador de teste, cartão de teste com titular `APRO`.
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

**Dia de vencimento**: a academia define o padrão no painel do
dono (aniversário da matrícula ou dia fixo do mês) e cada aluno
pode ter o seu dia, no campo **Dia de vencimento** junto do
plano no cadastro/edição do admin (vem pre-preenchido com o
padrão; vazio volta ao padrão). Dia próprio manda no cartão
recorrente, no Pix Automático e no boleto; dia igual a hoje
cobra hoje na nova autorização. Cartão já autorizado no
Mercado Pago não muda de data no provedor: o dia novo vale na
próxima autorização (cancelar e reativar cobra no novo dia).

Método só cobra com a flag ligada **e** a conta da academia
conectada (Pix Automático: PSP conectado). Sem isso, recusa
honesta. Valor sempre do plano do aluno, lido no servidor.
Webhook assinado confere valor/estado no provedor e baixa de
forma idempotente.

## Operação

- Comando diário (cron): `python manage.py cobrancas_recorrentes`
  envia a cobrança Pix Automático do ciclo (2–10 dias antes do
  vencimento), sincroniza estado/falhas das assinaturas e cobra
  o ciclo de cartão já vencido pelo cartão salvo.
- Botão do admin: **Financeiro → Cobrança automática → Disparar
  cobrança automática agora** roda o mesmo ciclo na hora, sem
  esperar o cron: Pix Automático envia a cobrança da janela; o
  cartão sincroniza os ciclos com o Mercado Pago e cobra na
  hora, pelo cartão salvo autorizado, o ciclo já vencido
  (Assinaturas não tem endpoint para gerar a cobrança do
  ciclo na hora), mesmo que o provedor já tenha agendado o
  ciclo e ele esteja espelhado como pendente. A assinatura é
  pausada durante essa cobrança e reativada em seguida; o
  ciclo agendado sai do histórico como cancelado e, se o
  provedor debitar mesmo assim, o duplicado é estornado
  automaticamente na sincronização. Ciclo já pago ou com
  cobrança manual em processamento nunca é cobrado de novo,
  e o disparo avisa o motivo em vez de voltar zero; sem
  ciclo vencido, avisa a próxima data. Assinatura pausada no
  provedor (pausa de um disparo anterior) entra no disparo e
  é reativada depois de cobrar. O ciclo pago espelha na
  tabela de pagamentos como aprovado, então o saldo aparece
  no KPI Faturamento aprovado do admin (pendente entra nas
  mensalidades em aberto; estornado sai da conta), sem somar
  duas vezes ao repetir sincronização ou webhook. Ciclo pago
  antes desse espelho reconcilia ao abrir a dashboard do
  admin ou disparar a cobrança, sem cobrar nem somar de novo.
  Para mudar
  o dia dos próximos ciclos, cancelar e reativar o cartão.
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
  servidor); checkout hospedado com cartão recorrente, Pix e
  boleto na conta Stripe da academia. Cartão parcelado não é
  oferecido: a Stripe não documenta installments para
  Brasil/BRL e o método recusa com mensagem honesta.
- **Banco direto**: sem intermediário. Pix pela chave da academia
  com BR Code copia-e-cola gerado pelo WayGym (valor e referência
  da cobrança) e baixa na conferência manual; Pix Automático e
  boleto pela API do banco/PSP dela quando houver credencial
  configurada em Financeiro.

Checkout do aluno é uma tela só no padrão de mercado: total,
lista de métodos com aprovação, cartão salvo mascarado quando
houver, novo cartão, Pix, boleto e **Confirmar pagamento**.
Webhook dos gateways em `/webhook/<gateway>/` só baixa com a
assinatura do provedor conferida contra a credencial da própria
academia (nunca a global), gateway da rota igual ao configurado
e valor igual ao da cobrança: Asaas pelo header
`asaas-access-token` (authToken do webhook, 32–255 caracteres),
Pagar.me pelo Basic Auth do webhook (senha = segredo guardado),
PagBank pelo `x-authenticity-token` SHA-256 do token da conta
com o corpo, Stripe pela `Stripe-Signature` HMAC com o `whsec`
da academia (sessão concluída sem `payment_status=paid` não
baixa). Pix de gateway sem a conta dele conectada recusa: nunca
cai na credencial global do Mercado Pago.

## Provar cada gateway (grátis, sem segredo no chat)

Contrato e webhook assinado de todos estão provados por teste
(`aluno/tests_gateways_prova.py`), conferidos contra a
documentação oficial de cada provedor em 2026-12-31: Asaas
(cpfCnpj obrigatório no cliente, assinatura mensal com primeira
cobrança gerada 40 dias antes do vencimento, ciclo pelo
`payment.subscription`), PagBank (assinatura do webhook é
SHA-256 de token + "-" + corpo bruto, URL do boleto em
`charges[].links` por media, checkout notifica pagamento em
`payment_notification_urls`), Pagar.me (link de recorrência com
`cart_settings.recurrences`, link de teste em
`sdx-api.pagar.me`, Pix exige telefone e boleto registrado
exige endereço do cliente, ciclo por `invoice.paid`) e Stripe
(`allowed_payment_method_types` na API 2026-09-30.endive,
ciclo por `invoice.paid`, sem parcelado Brasil/BRL). Conta
real/sandbox prova na
tela: Financeiro → escolher gateway → colar a chave da conta
→ Salvar financeiro → **Testar
conexão** (leitura de identidade/saldo, não cobra nada; com
alteração não salva, o botão avisa para salvar primeiro). O
campo Ambiente não existe no admin (decisão de 2026-12-31:
admin é sempre produção na operação real, teste é papel do
dono) e quem decide é o servidor pelo `ERP_AMBIENTE` da
implantação: produção → produção; staging/desenvolvimento
→ teste (sandbox), então a prova sandbox segue no staging
com a chave de teste. A
URL do webhook de cada gateway fica em Financeiro, acima das
formas de pagamento aceitas, com botão Copiar para colar no
painel do provedor. Depois
gerar Pix/boleto de teste como aluno, pagar no sandbox do
provedor e conferir a baixa pelo webhook:

- **Mercado Pago**: conta de teste/OAuth; webhook `/webhook/`.
- **Asaas**: conta sandbox (sandbox.asaas.com), chave
  `$aact_hmlg_...`, webhook `/webhook/asaas/` com authToken
  igual ao segredo guardado; eventos PAYMENT_CONFIRMED e
  PAYMENT_RECEIVED. Recorrente é assinatura mensal Asaas.
- **PagBank**: token de teste no portal de desenvolvedores
  (portaldev.pagbank.com.br, aba Tokens), webhook
  `/webhook/pagbank/` (notification_urls e
  payment_notification_urls já vão no pedido/checkout).
- **Pagar.me**: chave secreta de teste `sk_test_...`, webhook
  `/webhook/pagarme/` com Basic Auth (senha = segredo
  guardado), eventos order.paid, charge.paid, invoice.paid e
  subscription.created.
- **Stripe**: Connect em modo teste, webhook
  `/webhook/stripe/` com o `whsec_...` do endpoint guardado
  como segredo, no escopo de contas conectadas (Connected
  accounts); eventos checkout.session.completed,
  checkout.session.async_payment_succeeded e invoice.paid.
- **Banco direto**: já provado com chave real reconhecida pelo
  banco; baixa na conferência manual.

Em produção (`ERP_AMBIENTE=producao`) a mesma tela usa a
chave de produção da academia, sem campo para trocar.

Pix Automático não é campo de gateway (Mercado Pago, Asaas
e os demais não oferecem URL/token de PSP): os campos PSP e
o interruptor saíram do Financeiro do admin em 2026-12-31.
O motor segue no servidor para quando houver superfície do
dono/PSP da academia.
