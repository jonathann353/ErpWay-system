import { Platform } from 'react-native';
import * as Notifications from 'expo-notifications';
import { api } from '../api/client';

// Push com o app fechado: token do aparelho (FCM no Android,
// APNs no iPhone) registrado no servidor na conta logada.
// Sem o arquivo do Firebase no APK, o registro falha em
// silencio e o aviso dentro do app continua valendo.
Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: true,
  }),
});

let tokenAtual: string | null = null;

export async function registrarPush(): Promise<void> {
  try {
    if (Platform.OS === 'android') {
      await Notifications.setNotificationChannelAsync('avisos', {
        name: 'Avisos da academia',
        importance: Notifications.AndroidImportance.HIGH,
      });
    }
    const atual = await Notifications.getPermissionsAsync();
    const permissao = atual.granted
      ? atual
      : await Notifications.requestPermissionsAsync();
    if (!permissao.granted) return;
    const token = await Notifications.getDevicePushTokenAsync();
    if (!token.data) return;
    tokenAtual = String(token.data);
    await api.registrarPush(Platform.OS, tokenAtual);
  } catch {
    // Sem Firebase no build ou sem permissao: sem push fechado,
    // mas nunca trava o uso do app.
  }
}

export async function removerPush(): Promise<void> {
  if (!tokenAtual) return;
  try {
    await api.removerPush(tokenAtual);
  } catch {
    // Sair da conta nao pode travar por causa do push.
  }
  tokenAtual = null;
}

export function aoTocarPush(abrirAvisos: () => void): () => void {
  const assinatura = Notifications.addNotificationResponseReceivedListener(
    () => abrirAvisos(),
  );
  void Notifications.getLastNotificationResponseAsync().then((resposta) => {
    if (resposta) abrirAvisos();
  }).catch(() => undefined);
  return () => assinatura.remove();
}
