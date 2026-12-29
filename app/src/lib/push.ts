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

export type EstadoPush = {
  ok: boolean;
  detalhe: string;
};

let ultimoEstado: EstadoPush = {
  ok: false,
  detalhe: 'Ainda não verificado neste aparelho.',
};

export function estadoPush(): EstadoPush {
  return ultimoEstado;
}

/**
 * Registra o aparelho e devolve o estado em linguagem clara,
 * para a Configuracao mostrar onde parou (permissao, token do
 * Firebase ou servidor) em vez de falhar em silencio.
 */
export async function registrarPush(): Promise<EstadoPush> {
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
    if (!permissao.granted) {
      ultimoEstado = {
        ok: false,
        detalhe: 'Permissão de notificações não concedida neste aparelho.',
      };
      return ultimoEstado;
    }
    const token = await Notifications.getDevicePushTokenAsync();
    if (!token.data) {
      ultimoEstado = {
        ok: false,
        detalhe: 'O Firebase não entregou o token deste aparelho.',
      };
      return ultimoEstado;
    }
    tokenAtual = String(token.data);
    let ultimoErro: unknown = null;
    for (let tentativa = 0; tentativa < 3; tentativa += 1) {
      try {
        const resposta = await api.registrarPush(Platform.OS, tokenAtual);
        if (resposta.ok) {
          ultimoEstado = {
            ok: true,
            detalhe: 'Aparelho registrado: avisos chegam com o app fechado.',
          };
          return ultimoEstado;
        }
        ultimoErro = new Error('servidor recusou o registro');
      } catch (e) {
        ultimoErro = e;
      }
      await new Promise((r) => setTimeout(r, 2000));
    }
    ultimoEstado = {
      ok: false,
      detalhe: `Token obtido, mas o servidor não registrou o aparelho${
        ultimoErro instanceof Error ? `: ${ultimoErro.message}` : ''
      }.`,
    };
    return ultimoEstado;
  } catch (e) {
    ultimoEstado = {
      ok: false,
      detalhe: `Não foi possível ativar as notificações${
        e instanceof Error ? `: ${e.message}` : ''
      }.`,
    };
    return ultimoEstado;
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
