import { Platform } from 'react-native';
import Constants from 'expo-constants';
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

// Endereço da API, nesta ordem:
// 1. EXPO_PUBLIC_API_URL em https:// (staging/produção) — sempre respeitada.
// 2. Desenvolvimento (Expo Go): o IP da máquina que serve o bundle
//    (hostUri, ex. "192.168.1.9:8081") com a porta do Django (8000).
//    Isso dispensa editar app/.env e evita o erro clássico de mudar o
//    .env depois do `expo start`, quando a variável já foi embutida no
//    bundle e o app continuava apontando para o padrão do emulador
//    (10.0.2.2), que o celular físico não alcança — o login nem chegava
//    ao runserver.
// 3. EXPO_PUBLIC_API_URL em http:// (rede local informada à mão).
// 4. Padrão do emulador Android (10.0.2.2) / localhost no iOS.
// Em produção o endereço é https://; http:// só existe na rede local de
// desenvolvimento, servido pelo Expo Go.
const configurada = process.env.EXPO_PUBLIC_API_URL?.trim().replace(/\/+$/, '');

function urlDoServidorDeDesenvolvimento(): string | null {
  if (process.env.NODE_ENV === 'production') return null;
  const hostUri = Constants.expoConfig?.hostUri;
  if (!hostUri) return null;
  const host = hostUri.replace(/^\w+:\/\//, '').split(/[:/]/)[0] ?? '';
  // Túneis (exp.direct etc.) não são a máquina do Django; só IP da rede local.
  if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host === '127.0.0.1') return null;
  return `http://${host}:8000`;
}

export const EM_DESENVOLVIMENTO = process.env.NODE_ENV !== 'production';

export const API_URL =
  configurada && configurada.startsWith('https://')
    ? configurada
    : (urlDoServidorDeDesenvolvimento() ??
      (configurada && configurada.length > 0
        ? configurada
        : Platform.OS === 'android'
          ? 'http://10.0.2.2:8000'
          : 'http://localhost:8000'));

const CHAVE_ACCESS = 'waygym.access_token';
const CHAVE_REFRESH = 'waygym.refresh_token';
export const CHAVE_BIOMETRIA = 'waygym.biometria';

export class ApiError extends Error {
  status: number;
  codigo?: string;
  constructor(mensagem: string, status: number, codigo?: string) {
    super(mensagem);
    this.status = status;
    this.codigo = codigo;
  }
  // Falha que nao prova sessao expirada (sem rede, timeout,
  // 429, 5xx): manter os tokens e tentar de novo, sem deslogar.
  get temporaria(): boolean {
    return this.status === 0 || this.status === 429 || this.status >= 500;
  }
}

let accessToken: string | null = null;
let refreshToken: string | null = null;
let aoExpirarSessao: (() => void) | null = null;
type ResultadoRefresh = 'ok' | 'expirada' | 'temporaria';
let refreshEmAndamento: Promise<ResultadoRefresh> | null = null;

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
  // Refresh primeiro: se o app fechar entre as duas gravacoes,
  // sobra access antigo + refresh novo (renova normal). O
  // contrario (access novo + refresh de geracao antiga) seria
  // lido pelo servidor como reuso e revogaria a familia.
  await SecureStore.setItemAsync(CHAVE_REFRESH, tokens.refresh_token);
  await SecureStore.setItemAsync(CHAVE_ACCESS, tokens.access_token);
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
  // Sem timeout, um endereço inalcançável deixava o login "pensando"
  // por muito tempo sem dizer nada. 15s e erro nomeando o endereço.
  const controle = new AbortController();
  const relogio = setTimeout(() => controle.abort(), 15000);
  try {
    resposta = await fetch(`${API_URL}${caminho}`, {
      method,
      headers: {
        'Content-Type': 'application/json',
        ...(autenticado && accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      signal: controle.signal,
    });
  } catch (e) {
    const estourou = e instanceof Error && e.name === 'AbortError';
    throw new ApiError(
      estourou
        ? `O servidor ${API_URL} não respondeu em 15 segundos. Confira se o ERP está rodando nessa máquina e se o celular está na mesma rede Wi-Fi.`
        : `Sem conexão com o servidor ${API_URL}. Confira se o celular está na mesma rede Wi-Fi e se o ERP está rodando.`,
      0,
    );
  } finally {
    clearTimeout(relogio);
  }

  if (resposta.status === 401 && autenticado && !jaTentouRefresh) {
    const renovacao = await renovarTokens();
    if (renovacao === 'ok') return requisicao<T>(caminho, opcoes, true);
    if (renovacao === 'temporaria') {
      // Servidor/rede falhou na renovacao: a sessao pode estar
      // viva. Manter os tokens; a tela mostra o erro e o aluno
      // tenta de novo sem precisar entrar com a senha.
      throw new ApiError(
        'Servidor temporariamente indisponível. Tente de novo em alguns instantes.',
        503,
        'temporario',
      );
    }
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
    const codigo =
      dados && typeof dados === 'object' && 'codigo' in dados
        ? String((dados as { codigo: unknown }).codigo)
        : undefined;
    // 401 definitivo ja com refresh tentado (ou sem refresh):
    // sessao encerrada no servidor; limpar e voltar ao login.
    if (resposta.status === 401 && autenticado && codigo === 'sessao_expirada') {
      await limparTokens();
      aoExpirarSessao?.();
    }
    throw new ApiError(erro, resposta.status, codigo);
  }
  return dados as T;
}

async function renovarTokens(): Promise<ResultadoRefresh> {
  if (!refreshToken) return 'expirada';
  if (!refreshEmAndamento) {
    refreshEmAndamento = (async (): Promise<ResultadoRefresh> => {
      try {
        return await tentarRenovar(refreshToken as string, true);
      } finally {
        refreshEmAndamento = null;
      }
    })();
  }
  return refreshEmAndamento;
}

async function tentarRenovar(
  tokenUsado: string,
  podeRelerDisco: boolean,
): Promise<ResultadoRefresh> {
  try {
    const tokens = await requisicao<Tokens>(
      '/api/app/v1/refresh/',
      { method: 'POST', body: { refresh_token: tokenUsado }, autenticado: false },
      true,
    );
    await salvarTokens(tokens);
    return 'ok';
  } catch (e) {
    if (e instanceof ApiError && e.temporaria) return 'temporaria';
    if (podeRelerDisco) {
      // Corrida entre instancias do app (recarregamento no Expo
      // Go): outra instancia pode ter rotacionado e gravado o
      // refresh novo no aparelho. Se o disco tem outro token,
      // tentar com ele antes de declarar a sessao expirada.
      const guardado = await SecureStore.getItemAsync(CHAVE_REFRESH);
      if (guardado && guardado !== tokenUsado) {
        refreshToken = guardado;
        return tentarRenovar(guardado, false);
      }
    }
    return 'expirada';
  }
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
