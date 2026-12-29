# WayGym — app do aluno e do instrutor (React Native + Expo)

App do aluno e do instrutor do WayGym (mesmo app, abas por papel
no login), com experiência nativa (não é a página web
encolhida): barra inferior flutuante com indicador animado e deslize
para trocar de aba, início com anel de progresso e KPIs, treino
imersivo exercício a exercício (GIF grande, deslize, timer de descanso
com vibração e conclusão definitiva), catálogo em grade com folha de
detalhe, evolução com gráfico de linha e faixa de IMC, pagamento em
cartão do plano com Pix, avisos com filtro e faixa de aviso novo.
Consome a API `/api/app/v1/` do ERP (Django). Identidade
grafite/preto + amarelo WayGym.

## Testar no seu celular com Expo Go (roteiro)

1. **No celular:** instale o app **Expo Go** (Play Store / App Store).
2. Descubra o **IP da sua máquina** na rede Wi-Fi:
   - Windows: `ipconfig` → "Endereço IPv4" do adaptador Wi-Fi
     (ex.: `192.168.1.9`; ignore adaptadores virtuais/desconectados)
   - Linux/macOS: `hostname -I` ou `ipconfig getifaddr en0`
3. No `.env` da **raiz do ERP** (não o de `app/`), libere esse IP no
   Django **mantendo** os endereços locais que já funcionam — definir a
   variável substitui o padrão inteiro:
   ```
   DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost,192.168.1.9
   ```
   trocando `192.168.1.9` pelo IP da sua máquina. Sem isso o Django
   responde "Host não permitido" para o celular; só com o IP, o
   navegador da própria máquina (`127.0.0.1`) quebra.
4. **Na sua máquina:** suba o ERP acessível na rede local:
   `python manage.py runserver 0.0.0.0:8000`
   (o `0.0.0.0` é importante: sem ele o celular não alcança o servidor).
   Confira no navegador do celular: `http://192.168.1.9:8000/healthz/`
   deve responder `{"status": "ok", ...}`.
5. Instale e inicie o app:
   ```
   cd app
   npm install
   npx expo start
   ```
   Não precisa criar `app/.env` para testar na rede local: em
   desenvolvimento o app descobre sozinho o IP da máquina que serve o
   Expo e usa `http://<esse IP>:8000`. A tela de login mostra
   "Servidor: ..." em desenvolvimento para conferir o endereço.
   Celular e máquina precisam estar na **mesma rede Wi-Fi**.
6. **Escaneie o QR Code** que aparece no terminal com a câmera do celular
   (Android: pelo próprio Expo Go). O app abre no aparelho.
7. Entre com o usuário/senha de um aluno ou de um instrutor
   cadastrado no ERP: o app abre nas abas do papel (aluno:
   Início/Treino/Pagar/Configuração; instrutor:
   Início/Alunos/Agenda/Configuração, sino de avisos no
   cabeçalho, montar treino com catálogo GIF, avaliação com
   altura fixa da primeira e agenda experimental com presença). No terminal
   do `runserver` deve aparecer a linha `POST /api/app/v1/login/`.

### Se o login não chegar ao servidor

- `/healthz/` abre no celular mas nenhuma linha `/api/app/` aparece no
  `runserver`: o app está apontando para outro endereço. Confira o
  "Servidor: ..." na tela de login — tem que ser o IP da sua máquina.
- `EXPO_PUBLIC_API_URL` (em `app/.env`) só é lida quando o Expo inicia e
  fica embutida no bundle: mudar o arquivo com o Expo rodando **não**
  muda o app aberto. Pare (`Ctrl+C`) e rode `npx expo start --clear`.
  Endereço `https://` (staging/produção) sempre tem prioridade; na rede
  local o IP descoberto do Expo vem antes do `http://` manual.
- Erro nomeando o servidor após ~15 segundos: endereço inalcançável
  (IP trocou, Wi-Fi diferente ou ERP parado), não senha errada.
- CORS não se aplica: o app nativo não é navegador. HTTP sem
  criptografia só é usado na rede local de desenvolvimento pelo Expo
  Go; staging/produção são sempre `https://`.

## Emulador Android

Sem `.env`, o padrão já é `http://10.0.2.2:8000` (o emulador enxerga a
máquina nesse endereço). Rode o ERP em `127.0.0.1:8000` normalmente e
`npx expo start --android`.

## Staging / produção

Depois do deploy da API, aponte para HTTPS no `.env`:
```
EXPO_PUBLIC_API_URL=https://erpway-staging.onrender.com
```
Nenhuma outra mudança é necessária no app.

## Baixar e instalar no celular (APK direto, sem conta Expo)

O GitHub compila o **APK Android** instalável pelo workflow
`.github/workflows/apk-android.yml`, já apontando para o staging
(`https://erpway-staging.onrender.com`). Não precisa de conta
Expo/EAS nem do Expo Go. Roteiro:

1. **Uma vez só:** ative o workflow copiando o arquivo pronto
   para o lugar que o GitHub lê e subindo na `main`:
   ```
   mkdir -p .github/workflows
   cp docs/apk-android-workflow.yml .github/workflows/apk-android.yml
   git add .github/workflows/apk-android.yml
   git commit -m "APK Android via GitHub Actions"
   git push
   ```
   (A cópia fica em `docs/` porque a integração que publica o
   código não tem permissão para criar workflow; a sua conta tem.)
2. No GitHub do repositório, abra **Actions → APK Android**.
   O build roda sozinho quando `app/` muda na `main`; para gerar
   na hora, use **Run workflow**.
3. Quando a execução ficar verde, o APK é publicado sozinho na
   release fixa do GitHub, no **link estável**
   `https://github.com/jonathann353/ErpWay-system/releases/latest/download/waygym.apk`
   (também fica o artefato **waygym-apk** na execução, em ZIP).
   Cada build novo atualiza o mesmo link — nunca muda.
4. Abra o link estável no celular Android, baixe e instale
   (o Android pede permissão para instalar de fora da loja —
   é o comportamento normal de APK direto). Entre com usuário
   do **staging** (o app instalável fala com o servidor online,
   não com o seu computador).
5. O **banner "Baixe o app"** da página web já aponta para esse
   link estável por padrão: depois do build verde (release
   publicada), faça o deploy no Render e, ao atualizar a página
   web no celular, o banner aparece e o clique baixa o APK
   direto. A variável `WAYGYM_APP_ANDROID_URL` no Render só é
   necessária para trocar o link (ex.: loja) ou esvaziar para
   esconder o banner; `WAYGYM_APP_IOS_URL` entra quando houver
   iPhone. Fechar o banner esconde por 14 dias naquele aparelho.

Loja (Play Store) é fase separada: exige conta de desenvolvedor
paga, arquivo `.aab` assinado com a chave da loja e revisão.
iPhone instalável fora da loja não existe do mesmo jeito
(TestFlight exige conta Apple Developer paga). Push com o app
fechado também é fase separada (FCM/APNs + envio pelo servidor).

## Abertura e ícone

Ao abrir, o app mostra a animação de entrada (partículas e
anéis, até 10s, pulável) e, depois do login, a animação do
papel: aluno com barra/placas, instrutor com grade W e
gráfico, enquanto a tela inicial carrega atrás dela. O ícone
do menu do celular é o W amarelo sobre grafite, gerado por
`npm run gerar-icones` (roda sozinho no `npm install` e no
build do APK).

## Segurança

- Tokens (access/refresh) ficam **só** no `expo-secure-store`
  (Keychain/Keystore do aparelho). A senha nunca é salva.
- Access token expirado (401) → refresh automático uma vez (tokens
  rotativos). Só a expiração definitiva (refresh recusado pelo
  servidor) volta para o login: falha de rede/servidor na renovação
  (timeout, 429, 5xx) mantém os tokens e a sessão, e a tela mostra
  erro temporário para tentar de novo. No servidor, erro transitório
  de banco (conexão ociosa derrubada pelo pooler) ganha retry e, se
  persistir, responde 503 `temporario` — nunca 401 de sessão expirada.
- **Sair da conta** chama `POST /api/app/v1/logout/` revogando o refresh
  token no servidor e apaga os tokens locais.
- Biometria opcional (Configuração → Desbloqueio por biometria): ao reabrir o app,
  pede digital/rosto antes de mostrar os dados.

## Avisos e push

Com o app aberto, os avisos são consultados a cada 30 segundos e ao
voltar ao primeiro plano: notificação nova fora da aba Avisos aparece
como faixa tocável no topo e atualiza o badge do sino. Push de verdade
(com o app fechado) ainda não está ligado: no Android o Expo Go não
recebe push remoto (desde o SDK 53) e o caminho é build próprio
(EAS/dev build) com projeto Expo (`projectId`) + FCM no Android e
APNs no iOS, mais o envio pelo servidor guardando o token de push de
cada aparelho. Fica para a fase de build próprio/lojas; até lá, o
aviso dentro do app cobre o uso com o app aberto.

## Estrutura

```
App.tsx                  abas inferiores próprias (sem react-navigation)
src/theme.ts             cores grafite/amarelo, espaçamentos
src/api/types.ts         tipos do contrato /api/app/v1/
src/api/client.ts        fetch + tokens + refresh automático
src/auth/AuthContext.tsx sessão, restauração e trava biométrica
src/components/ui.tsx    Card, Botao, loading/erro/vazio, gráfico em Views
src/components/AberturaAnimada.tsx abertura por papel (v1/v2/v3)
scripts/gerar-icones.js  gera o ícone W grafite/amarelo (postinstall)
src/screens/             Login, Início, Treino, Catálogo, Evolução,
                         Pagamento, Avisos, Conquistas, Meus dados,
                         Configuração (MaisScreen.tsx)
```

## Comandos

```
npm install        # instala as dependências (versões fixadas)
npx expo start     # abre o QR Code para o Expo Go
npm run typecheck  # tsc --noEmit
```
