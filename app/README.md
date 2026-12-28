# WayGym — app do aluno (React Native + Expo)

App do aluno do WayGym: login, início com KPIs, treino com GIFs, catálogo,
evolução, pagamento Pix e avisos. Consome a API `/api/app/v1/` do ERP
(Django). Identidade grafite/preto + amarelo WayGym.

## Testar no seu celular com Expo Go (roteiro)

1. **No celular:** instale o app **Expo Go** (Play Store / App Store).
2. **Na sua máquina:** suba o ERP acessível na rede local, por exemplo:
   `python manage.py runserver 0.0.0.0:8000`
   (o `0.0.0.0` é importante: sem ele o celular não alcança o servidor).
3. Descubra o **IP da sua máquina** na rede Wi-Fi:
   - Windows: `ipconfig` → "Endereço IPv4" (ex.: `192.168.0.10`)
   - Linux/macOS: `hostname -I` ou `ipconfig getifaddr en0`
4. Nesta pasta (`app/`), crie o arquivo `.env` (copie de `.env.example`) com:
   ```
   EXPO_PUBLIC_API_URL=http://192.168.0.10:8000
   ```
   trocando pelo IP da sua máquina. Celular e máquina precisam estar na
   **mesma rede Wi-Fi**.
5. Instale e inicie:
   ```
   npm install
   npx expo start
   ```
6. **Escaneie o QR Code** que aparece no terminal com a câmera do celular
   (Android: pelo próprio Expo Go). O app abre no aparelho.
7. Entre com o usuário/senha de um aluno cadastrado no ERP.

Se mudar o `.env`, pare o Expo (`Ctrl+C`) e rode `npx expo start` de novo —
variável `EXPO_PUBLIC_*` só é lida na inicialização.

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

## Segurança

- Tokens (access/refresh) ficam **só** no `expo-secure-store`
  (Keychain/Keystore do aparelho). A senha nunca é salva.
- Access token expirado (401) → refresh automático uma vez (tokens
  rotativos); se o refresh falhar, volta para o login.
- **Sair da conta** chama `POST /api/app/v1/logout/` revogando o refresh
  token no servidor e apaga os tokens locais.
- Biometria opcional (Mais → Desbloqueio por biometria): ao reabrir o app,
  pede digital/rosto antes de mostrar os dados.

## Estrutura

```
App.tsx                  abas inferiores próprias (sem react-navigation)
src/theme.ts             cores grafite/amarelo, espaçamentos
src/api/types.ts         tipos do contrato /api/app/v1/
src/api/client.ts        fetch + tokens + refresh automático
src/auth/AuthContext.tsx sessão, restauração e trava biométrica
src/components/ui.tsx    Card, Botao, loading/erro/vazio, gráfico em Views
src/screens/             Login, Início, Treino, Catálogo, Evolução,
                         Pagamento, Avisos, Mais
```

## Comandos

```
npm install        # instala as dependências (versões fixadas)
npx expo start     # abre o QR Code para o Expo Go
npm run typecheck  # tsc --noEmit
```
