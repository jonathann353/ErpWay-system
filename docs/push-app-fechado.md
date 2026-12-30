# Push com o app fechado (gratuito)

Codigo pronto: app pede permissao, registra o aparelho
(aluno/instrutor/admin) e tocar no aviso abre Avisos. O
servidor envia pelo FCM quando nasce notificacao; aviso do
admin (ex.: pagamento realizado) vai para os aparelhos da
administracao da academia, nunca para o instrutor. O push
do admin exige a migration `0024` aplicada pelo ritual.

## Passos gratuitos do Jonathan (paineis dele, nunca no chat)

1. Firebase Console: criar projeto gratuito, adicionar app
   Android com o pacote `br.com.gestaoway.waygym` e baixar o
   `google-services.json`.
2. GitHub do repo: Settings > Secrets and variables > Actions >
   New repository secret `GOOGLE_SERVICES_JSON`, colando o
   conteudo inteiro do arquivo.
3. Firebase: Project settings > Service accounts > Generate new
   private key. No Render, variavel
   `FIREBASE_SERVICE_ACCOUNT_JSON` com o conteudo inteiro.
4. Aplicar a migration `0022` pelo ritual, nos bancos local e
   de staging, e fazer Manual Deploy no Render.
5. Copiar `docs/apk-android-workflow.yml` para
   `.github/workflows/apk-android.yml`, push, esperar verde,
   baixar o APK pelo link estavel e instalar por cima.
6. Abrir o app, aceitar a permissao de notificacoes, fechar o
   app e gerar um aviso (ex.: treino novo): o aviso chega com o
   app fechado e o toque abre Avisos.

Sem os passos 1-4 o codigo degrada em silencio: aviso dentro
do app continua, push fechado nao chega. iPhone (APNs) exige
conta Apple Developer paga e fica para a fase de loja.
