import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';
import type {
  AvaliacoesResposta,
  CatalogoExercicio,
  EuResposta,
  LoginResposta,
  Notificacao,
  PagamentosResposta,
  PixResposta,
  Tokens,
  Treino,
} from './types';

// EXPO_PUBLIC_API_URL vem do .env (veja .env.example / README).
// Sem ela: emulador Android enxerga a máquina em 10.0.2.2; iOS usa localhost.
const configurada = process.env.EXPO_PUBLIC_API_URL?.trim();
export const API_URL = (
  configurada && configurada.length > 0
    ? configurada
    : Platform.OS === 'android'
      ? 'http://10.0.2.2:8000'
      : 'http://localhost:8000'
).replace(/\/+$/, '');

const CHAVE_ACCESS = 'waygym.access_token';
const CHAVE_REFRESH = 'waygym.refresh_token';
export const CHAVE_BIOMETRIA = 'waygym.biometria';

export class ApiError extends Error {
  status: number;
  constructor(mensagem: string, status: number) {
    super(mensagem);
    this.status = status;
  }
}

let accessToken: string | null = null;
let refreshToken: string | null = null;
let aoExpirarSessao: (() => void) | null = null;
let refreshEmAndamento: Promise<boolean> | null = null;

export function registrarExpiracaoSessao(fn: () => void): void {
  aoExpirarSessao = fn;
}

export async function carregarTokens(): Promise<boolean> {
  accessToken = await SecureStore.getItemAsync(CHAVE_ACCESS);
  refreshToken = await SecureStore.getItemAsync(CHAVE_REFRESH);
  return Boolean(accessToken && refreshToken);
}

async function salvarTokens(tokens: Tokens): Promise<void> {
  accessToken = tokens.access_token;
  refreshToken = tokens.refresh_token;
  await SecureStore.setItemAsync(CHAVE_ACCESS, tokens.access_token);
  await SecureStore.setItemAsync(CHAVE_REFRESH, tokens.refresh_token);
}

export async function limparTokens(): Promise<void> {
  accessToken = null;
  refreshToken = null;
  await SecureStore.deleteItemAsync(CHAVE_ACCESS);
  await SecureStore.deleteItemAsync(CHAVE_REFRESH);
}

async function requisicao<T>(
  caminho: string,
  opcoes: { method?: string; body?: unknown; autenticado?: boolean } = {},
  jaTentouRefresh = false,
): Promise<T> {
  const { method = 'GET', body, autenticado = true } = opcoes;
  let resposta: Response;
  try {
    resposta = await fetch(`${API_URL}${caminho}`, {
      method,
      headers: {
        'Content-Type': 'application/json',
        ...(autenticado && accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    });
  } catch {
    throw new ApiError(
      'Sem conexão com o servidor. Confira se o celular está na mesma rede Wi-Fi e se o ERP está rodando.',
      0,
    );
  }

  if (resposta.status === 401 && autenticado && !jaTentouRefresh) {
    const renovou = await renovarTokens();
    if (renovou) return requisicao<T>(caminho, opcoes, true);
    await limparTokens();
    aoExpirarSessao?.();
    throw new ApiError('Sua sessão expirou. Entre novamente.', 401);
  }

  const texto = await resposta.text();
  let dados: unknown = null;
  if (texto) {
    try {
      dados = JSON.parse(texto);
    } catch {
      dados = null;
    }
  }
  if (!resposta.ok) {
    const erro =
      dados && typeof dados === 'object' && 'erro' in dados
        ? String((dados as { erro: unknown }).erro)
        : `Erro ${resposta.status}. Tente de novo.`;
    throw new ApiError(erro, resposta.status);
  }
  return dados as T;
}

async function renovarTokens(): Promise<boolean> {
  if (!refreshToken) return false;
  if (!refreshEmAndamento) {
    refreshEmAndamento = (async () => {
      try {
        const tokens = await requisicao<Tokens>(
          '/api/app/v1/refresh/',
          { method: 'POST', body: { refresh_token: refreshToken }, autenticado: false },
          true,
        );
        await salvarTokens(tokens);
        return true;
      } catch {
        return false;
      } finally {
        refreshEmAndamento = null;
      }
    })();
  }
  return refreshEmAndamento;
}

export const api = {
  async login(username: string, password: string): Promise<LoginResposta> {
    const resposta = await requisicao<LoginResposta>(
      '/api/app/v1/login/',
      {
        method: 'POST',
        body: { username, password, dispositivo: `${Platform.OS} (WayGym app)` },
        autenticado: false,
      },
      true,
    );
    await salvarTokens(resposta);
    return resposta;
  },

  async logout(): Promise<void> {
    const refresh = refreshToken;
    try {
      if (refresh) {
        await requisicao(
          '/api/app/v1/logout/',
          { method: 'POST', body: { refresh_token: refresh } },
          true,
        );
      }
    } catch {
      // Mesmo se o servidor não responder, os tokens locais são apagados.
    } finally {
      await limparTokens();
    }
  },

  eu: () => requisicao<EuResposta>('/api/app/v1/eu/'),

  treinos: async (): Promise<Treino[]> =>
    (await requisicao<{ treinos: Treino[] }>('/api/app/v1/treinos/')).treinos ?? [],

  concluirExercicio: (id: number) =>
    requisicao<{ mensagem: string; concluido: boolean }>(
      `/api/app/v1/exercicios/${id}/concluir/`,
      { method: 'POST', body: {} },
    ),

  catalogo: async (): Promise<CatalogoExercicio[]> =>
    (await requisicao<{ exercicios: CatalogoExercicio[] }>('/api/app/v1/catalogo/')).exercicios ??
    [],

  avaliacoes: () => requisicao<AvaliacoesResposta>('/api/app/v1/avaliacoes/'),

  notificacoes: () =>
    requisicao<{ notificacoes: Notificacao[]; nao_lidas: number }>('/api/app/v1/notificacoes/'),

  marcarLidas: (ids?: number[]) =>
    requisicao<{ nao_lidas?: number }>('/api/app/v1/notificacoes/lidas/', {
      method: 'POST',
      body: ids && ids.length > 0 ? { ids } : {},
    }),

  pagamentos: () => requisicao<PagamentosResposta>('/api/app/v1/pagamentos/'),

  gerarPix: () =>
    requisicao<PixResposta>('/api/app/v1/pagamentos/pix/', { method: 'POST', body: {} }),

  cancelarPix: (mpPaymentId: string | number) =>
    requisicao<{ mensagem?: string }>('/api/app/v1/pagamentos/pix/cancelar/', {
      method: 'POST',
      body: { mp_payment_id: mpPaymentId },
    }),
};
