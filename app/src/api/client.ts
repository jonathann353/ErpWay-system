import { Platform } from 'react-native';
import Constants from 'expo-constants';
import * as SecureStore from 'expo-secure-store';
import {
  ImageManipulator,
  SaveFormat,
} from 'expo-image-manipulator';
import { File } from 'expo-file-system';
import type {
  AvaliacoesResposta,
  CatalogoExercicio,
  EuResposta,
  InicioResposta,
  NotificacoesResposta,
  LoginResposta,
  BoletoResposta,
  CartaoResposta,
  EnderecoBoleto,
  PagamentosResposta,
  PixResposta,
  Tokens,
  Treino,
  PapelApp,
  UsuarioResumo,
  InstrutorEu,
  InstrutorInicio,
  AlunoDetalheInstrutor,
  ExercicioMontado,
  Cadastro,
  ConferenciaResposta,
  PendenciaAluno,
  SolicitacaoExclusao,
  AdminEu,
  AdminInicio,
  AcaoAdminResposta,
  PreviaImportacaoAdmin,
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
const CHAVE_PAPEL = 'waygym.papel';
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
let papelAtual: PapelApp = 'aluno';
export function papelDoApp(): PapelApp { return papelAtual; }

/** Prefixo das rotas compartilhadas: avisos, push e foto. */
function rotaPapel(sufixo: string): string {
  if (papelAtual === 'admin') return `/api/app/v1/admin/${sufixo}`;
  if (papelAtual === 'instrutor') return `/api/app/v1/instrutor/${sufixo}`;
  return `/api/app/v1/${sufixo}`;
}
async function guardarPapel(papel?: string | null): Promise<void> {
  papelAtual = papel === 'instrutor' || papel === 'admin' ? papel : 'aluno';
  await SecureStore.setItemAsync(CHAVE_PAPEL, papelAtual);
}
let aoExpirarSessao: (() => void) | null = null;
type ResultadoRefresh = 'ok' | 'expirada' | 'temporaria';
let refreshEmAndamento: Promise<ResultadoRefresh> | null = null;

export function registrarExpiracaoSessao(fn: () => void): void {
  aoExpirarSessao = fn;
}

export async function carregarTokens(): Promise<boolean> {
  accessToken = await SecureStore.getItemAsync(CHAVE_ACCESS);
  refreshToken = await SecureStore.getItemAsync(CHAVE_REFRESH);
  const papelGuardado = await SecureStore.getItemAsync(CHAVE_PAPEL);
  papelAtual = papelGuardado === 'instrutor' || papelGuardado === 'admin'
    ? papelGuardado : 'aluno';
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
  await SecureStore.deleteItemAsync(CHAVE_PAPEL);
  papelAtual = 'aluno';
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
    const tokens = await requisicao<Tokens & { papel?: PapelApp }>(
      '/api/app/v1/refresh/',
      { method: 'POST', body: { refresh_token: tokenUsado }, autenticado: false },
      true,
    );
    await salvarTokens(tokens);
    if (tokens.papel) await guardarPapel(tokens.papel);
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


// Cache curto das leituras: trocar de aba remontava a tela e
// relia tudo do servidor (cada endpoint relia o perfil inteiro),
// com skeleton a cada troca. Agora a tela abre na hora com o
// dado guardado e revalida em segundo plano; puxar para
// atualizar forca a rede. Acao que muda dado invalida o cache
// relacionado. Nada de dado de outro aluno: login/logout limpa.
const CACHE_TTL_MS = 45_000;
const CACHE_MAX_MS = 5 * 60_000;
const cacheLeituras = new Map<string, { quando: number; dados: unknown }>();
const leiturasEmAndamento = new Map<string, Promise<unknown>>();

function guardarCache(chave: string, dados: unknown): void {
  cacheLeituras.set(chave, { quando: Date.now(), dados });
}

function invalidarCache(...chaves: string[]): void {
  for (const chave of chaves) cacheLeituras.delete(chave);
}

export function limparCacheLeituras(): void {
  cacheLeituras.clear();
  leiturasEmAndamento.clear();
}

async function leituraComCache<T>(
  chave: string,
  buscar: () => Promise<T>,
  forcar = false,
  ttlMs = CACHE_TTL_MS,
): Promise<T> {
  const guardado = cacheLeituras.get(chave);
  const idade = guardado ? Date.now() - guardado.quando : Infinity;
  if (!forcar && guardado && idade < CACHE_MAX_MS) {
    if (idade >= ttlMs && !leiturasEmAndamento.has(chave)) {
      // Revalida sem travar a tela; a proxima abertura ja pega
      // o dado novo. Falha mantem o guardado.
      const promessa = buscar()
        .then((dados) => {
          guardarCache(chave, dados);
          return dados;
        })
        .catch(() => guardado.dados as T)
        .finally(() => leiturasEmAndamento.delete(chave));
      leiturasEmAndamento.set(chave, promessa);
    }
    return guardado.dados as T;
  }
  const emAndamento = leiturasEmAndamento.get(chave);
  if (!forcar && emAndamento) return emAndamento as Promise<T>;
  const promessa = buscar()
    .then((dados) => {
      guardarCache(chave, dados);
      return dados;
    })
    .finally(() => leiturasEmAndamento.delete(chave));
  leiturasEmAndamento.set(chave, promessa);
  return promessa;
}

export function cabecalhoAutorizacao(): Record<string, string> {
  return accessToken ? { Authorization: `Bearer ${accessToken}` } : {};
}

/** foto_url relativa vira endereco completo da API. */
export function urlFoto(fotoUrl?: string | null): string | null {
  if (!fotoUrl) return null;
  return fotoUrl.startsWith('http') ? fotoUrl : `${API_URL}${fotoUrl}`;
}

// Foto de celular moderno tem 8000px e varios MB, as vezes
// em HEIC: enviar o original estoura o tempo ou o servidor
// recusa o formato, e vira "Sem conexao". Sempre normaliza
// para JPEG de ate 512px (o servidor guarda 512px) com a API
// atual do manipulador, limitando a decodificacao na abertura
// para nao estourar a memoria com a foto em tamanho cheio.
async function reduzirFoto(
  uri: string,
  largura?: number,
  altura?: number,
): Promise<string> {
  const contexto = ImageManipulator.manipulate(uri, {
    maxWidth: 1024,
    maxHeight: 1024,
  });
  try {
    contexto.resize(
      (largura ?? 0) >= (altura ?? 0)
        ? { width: 512 }
        : { height: 512 },
    );
    const imagem = await contexto.renderAsync();
    try {
      const salva = await imagem.saveAsync({
        compress: 0.8,
        format: SaveFormat.JPEG,
      });
      return salva.uri;
    } finally {
      imagem.release();
    }
  } finally {
    contexto.release();
  }
}

async function requisicaoFoto(
  uriOriginal: string,
  largura?: number,
  altura?: number,
): Promise<{ foto_url: string; mensagem: string }> {
  let uri: string;
  try {
    uri = await reduzirFoto(uriOriginal, largura, altura);
  } catch {
    throw new ApiError(
      'Não foi possível preparar essa foto no aparelho. ' +
        'Escolha outra foto e tente de novo.',
      0,
    );
  }
  const caminho = rotaPapel('eu/foto/');
  // Servidor gratuito pode estar acordando: falha de rede
  // tenta de novo com formulario novo, em vez de desistir
  // na primeira e mostrar "Sem conexao".
  let ultimoErro: unknown = null;
  let jaRenovou = false;
  for (let tentativa = 0; tentativa < 4; tentativa += 1) {
    if (tentativa > 0) {
      await new Promise((resolver) =>
        setTimeout(resolver, tentativa * 2500));
    }
    const formulario = new FormData();
    // SDK 58: o fetch global e o do Expo, que nao aceita o
    // objeto { uri, name, type } do React Native antigo no
    // FormData ("Unsupported FormDataPart implementation"):
    // a requisicao morria no aparelho, sem tocar a rede, e
    // virava "Sem conexao" mesmo com o servidor no ar. O
    // File do expo-file-system e um Blob com bytes(), que e
    // o que o codificador multipart do Expo aceita.
    formulario.append('foto', new File(uri), 'foto.jpg');
    const controle = new AbortController();
    const relogio = setTimeout(() => controle.abort(), 90000);
    let resposta: Response;
    try {
      resposta = await fetch(`${API_URL}${caminho}`, {
        method: 'POST',
        headers: { ...cabecalhoAutorizacao() },
        body: formulario,
        signal: controle.signal,
      });
    } catch (erro) {
      ultimoErro = erro;
      continue;
    } finally {
      clearTimeout(relogio);
    }
    const dados = (await resposta.json().catch(() => null)) as
      | { foto_url?: string; mensagem?: string; erro?: string }
      | null;
    // Access token de 15 min vencido: renova e reenvia, como
    // o resto do app. Sem isso a foto falhava com sessao viva.
    if (resposta.status === 401 && !jaRenovou) {
      jaRenovou = true;
      const renovacao = await renovarTokens();
      if (renovacao === 'ok') continue;
      if (renovacao === 'temporaria') {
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
    if (!resposta.ok) {
      throw new ApiError(
        dados?.erro ?? `Erro ${resposta.status}. Tente de novo.`,
        resposta.status,
      );
    }
    return {
      foto_url: dados?.foto_url ?? '',
      mensagem: dados?.mensagem ?? 'Foto atualizada.',
    };
  }
  // Detalhe tecnico junto: "sem conexao" sozinho escondia a
  // causa real (o fetch do Expo recusando o FormData).
  const detalhe = ultimoErro instanceof Error ? ultimoErro.message : '';
  throw new ApiError(
    'Sem conexão para enviar a foto. Tente de novo.' +
      (detalhe ? ` (${detalhe})` : ''),
    0,
  );
}


/** Upload de arquivo (planilha da importacao), mesmo cuidado
 * da foto: File do expo-file-system no FormData do SDK 58,
 * renova o access token vencido e reenvia uma vez. */
async function requisicaoArquivo<T>(
  caminho: string,
  campo: string,
  uri: string,
  nomeArquivo: string,
): Promise<T> {
  let jaRenovou = false;
  let ultimoErro: unknown = null;
  for (let tentativa = 0; tentativa < 3; tentativa += 1) {
    if (tentativa > 0) {
      await new Promise((resolver) =>
        setTimeout(resolver, tentativa * 2500));
    }
    const formulario = new FormData();
    formulario.append(campo, new File(uri), nomeArquivo);
    const controle = new AbortController();
    const relogio = setTimeout(() => controle.abort(), 90000);
    let resposta: Response;
    try {
      resposta = await fetch(`${API_URL}${caminho}`, {
        method: 'POST',
        headers: { ...cabecalhoAutorizacao() },
        body: formulario,
        signal: controle.signal,
      });
    } catch (erro) {
      ultimoErro = erro;
      continue;
    } finally {
      clearTimeout(relogio);
    }
    const dados = (await resposta.json().catch(() => null)) as
      | (T & { erro?: string })
      | null;
    if (resposta.status === 401 && !jaRenovou) {
      jaRenovou = true;
      const renovacao = await renovarTokens();
      if (renovacao === 'ok') continue;
      if (renovacao === 'temporaria') {
        throw new ApiError(
          'Sem conexão para conferir o arquivo. Tente de novo.',
          503, 'temporario');
      }
      await limparTokens();
      aoExpirarSessao?.();
      throw new ApiError('Sua sessão expirou. Entre novamente.', 401);
    }
    if (!resposta.ok) {
      throw new ApiError(
        dados?.erro ?? `Erro ${resposta.status}. Tente de novo.`,
        resposta.status);
    }
    return dados as T;
  }
  const detalhe = ultimoErro instanceof Error ? ultimoErro.message : '';
  throw new ApiError(
    'Sem conexão para enviar o arquivo. Tente de novo.' +
      (detalhe ? ` (${detalhe})` : ''), 0);
}

/** Download autenticado em texto (exportar meus dados). */
async function requisicaoTexto(caminho: string): Promise<string> {
  const controle = new AbortController();
  const relogio = setTimeout(() => controle.abort(), 30000);
  let resposta: Response;
  try {
    resposta = await fetch(`${API_URL}${caminho}`, {
      headers: { ...cabecalhoAutorizacao() },
      signal: controle.signal,
    });
  } catch {
    throw new ApiError('Sem conexão para exportar. Tente de novo.', 0);
  } finally {
    clearTimeout(relogio);
  }
  const texto = await resposta.text();
  if (!resposta.ok) {
    let mensagem = `Erro ${resposta.status}. Tente de novo.`;
    try {
      const dados = JSON.parse(texto) as { erro?: string };
      if (dados.erro) mensagem = dados.erro;
    } catch {
      // Mantem a mensagem generica.
    }
    throw new ApiError(mensagem, resposta.status);
  }
  return texto;
}

export const api = {
  versaoApp: () =>
    requisicao<{
      versao_atual: string;
      runtime_atual?: string;
      notas?: string[];
      url_android: string;
      url_ios: string;
    }>('/api/app/v1/versao/', { autenticado: false }, true),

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
    limparCacheLeituras();
    await salvarTokens(resposta);
    await guardarPapel(resposta.papel);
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
      limparCacheLeituras();
      await limparTokens();
    }
  },

  // Abertura: uma chamada alimenta inicio, treino, evolucao,
  // pagamento e avisos; cada tela depois le do cache.
  inicio: (forcar = false) =>
    leituraComCache<InicioResposta>(
      'inicio',
      async () => {
        const dados = await requisicao<InicioResposta>('/api/app/v1/inicio/');
        guardarCache('eu', dados.eu);
        guardarCache('treinos', dados.treinos ?? []);
        guardarCache('avaliacoes', dados.avaliacoes);
        guardarCache('pagamentos', dados.pagamentos);
        guardarCache('notificacoes', dados.notificacoes);
        return dados;
      },
      forcar,
    ),

  eu: (forcar = false) =>
    leituraComCache<EuResposta>(
      'eu',
      () => requisicao<EuResposta>('/api/app/v1/eu/'),
      forcar,
    ),

  treinos: (forcar = false) =>
    leituraComCache<Treino[]>(
      'treinos',
      async () =>
        (await requisicao<{ treinos: Treino[] }>('/api/app/v1/treinos/'))
          .treinos ?? [],
      forcar,
    ),

  concluirExercicio: async (id: number) => {
    const resposta = await requisicao<{
      mensagem: string;
      concluido: boolean;
    }>(`/api/app/v1/exercicios/${id}/concluir/`, {
      method: 'POST',
      body: {},
    });
    invalidarCache('inicio', 'eu', 'treinos', 'notificacoes');
    return resposta;
  },

  catalogo: (forcar = false) =>
    leituraComCache<CatalogoExercicio[]>(
      'catalogo',
      async () =>
        (
          await requisicao<{ exercicios: CatalogoExercicio[] }>(
            rotaPapel('catalogo/'),
          )
        ).exercicios ?? [],
      forcar,
      10 * 60_000,
    ),

  avaliacoes: (forcar = false) =>
    leituraComCache<AvaliacoesResposta>(
      'avaliacoes',
      () => requisicao<AvaliacoesResposta>('/api/app/v1/avaliacoes/'),
      forcar,
    ),

  notificacoes: (forcar = false) =>
    leituraComCache<NotificacoesResposta>(
      'notificacoes',
      () =>
        requisicao<NotificacoesResposta>(
          rotaPapel('notificacoes/')),
      forcar,
      10_000,
    ),

  marcarLidas: async (ids?: number[]) => {
    const resposta = await requisicao<{ nao_lidas?: number }>(
      rotaPapel('notificacoes/lidas/'),
      {
        method: 'POST',
        body: ids && ids.length > 0 ? { ids } : {},
      },
    );
    invalidarCache('inicio', 'eu', 'notificacoes');
    return resposta;
  },

  registrarPush: async (plataforma: string, token: string) =>
    requisicao<{ ok: boolean }>(
      rotaPapel('push/aparelho/'),
      { method: 'POST', body: { plataforma, token } },
    ),

  removerPush: async (token: string) =>
    requisicao<{ ok: boolean }>(
      rotaPapel('push/aparelho/'),
      { method: 'POST', body: { token, remover: true } },
    ),

  pagamentos: (forcar = false) =>
    leituraComCache<PagamentosResposta>(
      'pagamentos',
      () => requisicao<PagamentosResposta>('/api/app/v1/pagamentos/'),
      forcar,
    ),

  gerarPix: async () => {
    const resposta = await requisicao<PixResposta>(
      '/api/app/v1/pagamentos/pix/',
      { method: 'POST', body: {} },
    );
    invalidarCache('inicio', 'eu', 'pagamentos');
    return resposta;
  },

  cancelarPix: async (pix: {
    mp_payment_id?: string | number | null;
    cobranca_id?: number | null;
  }) => {
    // Banco direto nao tem mp_payment_id: quem identifica o
    // Pix e a cobranca. Sem nenhum id, o servidor cancela a
    // cobranca Pix pendente do proprio aluno.
    const resposta = await requisicao<{ mensagem?: string }>(
      '/api/app/v1/pagamentos/pix/cancelar/',
      {
        method: 'POST',
        body: {
          mp_payment_id: pix.mp_payment_id ?? '',
          cobranca_id: pix.cobranca_id ?? null,
        },
      },
    );
    invalidarCache('inicio', 'eu', 'pagamentos');
    return resposta;
  },

  // Boleto hibrido: o corpo so leva o endereco que o provedor
  // exige; valor/plano/gateway sao do servidor.
  emitirBoleto: async (endereco: EnderecoBoleto) => {
    const resposta = await requisicao<BoletoResposta>(
      '/api/app/v1/pagamentos/boleto/',
      { method: 'POST', body: endereco },
    );
    invalidarCache('inicio', 'eu', 'pagamentos');
    return resposta;
  },

  cancelarCobranca: async (cobrancaId: number) => {
    const resposta = await requisicao<{ mensagem?: string }>(
      '/api/app/v1/pagamentos/cobranca/cancelar/',
      { method: 'POST', body: { cobranca_id: cobrancaId } },
    );
    invalidarCache('inicio', 'eu', 'pagamentos');
    return resposta;
  },

  // Cartao direto no app: para o servidor vai so o token de
  // uso unico gerado no aparelho com o provedor (Mercado Pago)
  // ou, nos demais gateways, o pedido do checkout hospedado.
  // Numero/CVV nunca passam pelo WayGym.
  autorizarCartao: async (dados: {
    modo: 'cartao_recorrente' | 'cartao_parcelado';
    card_token_id?: string;
    payment_method_id?: string;
    issuer_id?: string;
    cartao_final?: string;
    parcelas?: number;
  }) => {
    const resposta = await requisicao<CartaoResposta>(
      '/api/app/v1/pagamentos/cartao/',
      { method: 'POST', body: dados },
    );
    invalidarCache('inicio', 'eu', 'pagamentos');
    return resposta;
  },

  // Cancela o cartao recorrente salvo do proprio aluno.
  cancelarCartao: async (assinaturaId: number) => {
    const resposta = await requisicao<{
      ok: boolean;
      status: string;
      mensagem?: string;
    }>('/api/app/v1/pagamentos/cartao/cancelar/', {
      method: 'POST',
      body: { assinatura_id: assinaturaId },
    });
    invalidarCache('inicio', 'eu', 'pagamentos');
    return resposta;
  },

  // Meus dados: aluno altera o proprio e-mail/telefone.
  atualizarContato: async (email: string, telefone: string) => {
    const resposta = await requisicao<{
      ok: boolean;
      mensagem: string;
      email: string;
      telefone: string;
    }>(
      rotaPapel('eu/contato/'),
      {
        method: 'POST',
        body: { email, telefone },
      },
    );
    invalidarCache('inicio', 'eu', 'instrutor-inicio', 'instrutor-eu', 'admin-inicio', 'admin-eu');
    return resposta;
  },

  // Meu cadastro no formato do modal web: campos do papel e
  // ciencia de privacidade/termos obrigatoria ao salvar.
  salvarCadastro: async (dados: Record<string, string | boolean>) => {
    const resposta = await requisicao<{
      ok: boolean;
      mensagem: string;
      nivel: string;
      cadastro: Cadastro;
    }>(
      rotaPapel('eu/cadastro/'),
      { method: 'POST', body: dados },
    );
    invalidarCache(
      'inicio', 'eu', 'instrutor-inicio', 'instrutor-eu',
      'conferencia', 'notificacoes');
    return resposta;
  },

  // Conferencia: pendencias + exportar/excluir (dois papeis).
  conferencia: (forcar = false) =>
    leituraComCache<ConferenciaResposta>(
      'conferencia',
      () => requisicao<ConferenciaResposta>(
        rotaPapel('conferencia/')),
      forcar,
    ),

  conferenciaAcao: async (dados: {
    acao: 'ok' | 'sinalizar' | 'avisar';
    cod_aluno: number;
    divergencia?: string;
  }) => {
    const resposta = await requisicao<{
      ok: boolean;
      mensagem: string;
      fila: PendenciaAluno[];
      fila_disponivel: boolean;
    }>('/api/app/v1/instrutor/conferencia/acao/', {
      method: 'POST', body: dados,
    });
    invalidarCache('conferencia', 'instrutor-inicio', 'notificacoes');
    return resposta;
  },

  solicitarExclusao: async (motivo: string) => {
    const resposta = await requisicao<{
      ok: boolean;
      criada: boolean;
      mensagem: string;
      solicitacoes: SolicitacaoExclusao[];
    }>(
      rotaPapel('conferencia/exclusao/'),
      { method: 'POST', body: { motivo } },
    );
    invalidarCache('conferencia', 'notificacoes');
    return resposta;
  },

  exportarMeusDados: (formato: 'json' | 'csv') =>
    requisicaoTexto(
      `${rotaPapel('conferencia/exportar/')}?formato=${formato}`),

  enviarFoto: async (uri: string, largura?: number, altura?: number) => {
    const resposta = await requisicaoFoto(uri, largura, altura);
    invalidarCache('inicio', 'eu', 'instrutor-inicio', 'instrutor-eu', 'admin-inicio', 'admin-eu');
    return resposta;
  },

  removerFoto: async () => {
    const resposta = await requisicao<{ ok: boolean; mensagem: string; foto_url: string }>(
      rotaPapel('eu/foto/remover/'),
      { method: 'POST', body: {} },
    );
    invalidarCache('inicio', 'eu', 'instrutor-inicio', 'instrutor-eu', 'admin-inicio', 'admin-eu');
    return resposta;
  },

  // Card do plano anual: registra o pedido e avisa o admin da
  // academia; a troca de plano e feita com a academia.
  solicitarPlanoAnual: async () => {
    return requisicao<{
      ok: boolean;
      ja_solicitado: boolean;
      mensagem: string;
    }>('/api/app/v1/pagamentos/plano-anual/', {
      method: 'POST',
      body: {},
    });
  },

  // ---- App do instrutor (so alunos dele, sem financeiro) ----
  instrutorEu: (forcar = false) =>
    leituraComCache<InstrutorEu>(
      'instrutor-eu',
      () => requisicao<InstrutorEu>('/api/app/v1/instrutor/eu/'),
      forcar,
    ),

  instrutorInicio: (forcar = false) =>
    leituraComCache<InstrutorInicio>(
      'instrutor-inicio',
      async () => {
        const dados = await requisicao<InstrutorInicio>(
          '/api/app/v1/instrutor/inicio/');
        guardarCache('notificacoes', dados.notificacoes);
        return dados;
      },
      forcar,
    ),

  alunoDoInstrutor: (codAluno: number, forcar = false) =>
    leituraComCache<AlunoDetalheInstrutor>(
      `instrutor-aluno-${codAluno}`,
      () => requisicao<AlunoDetalheInstrutor>(
        `/api/app/v1/instrutor/alunos/${codAluno}/`),
      forcar,
    ),

  montarTreino: async (
    codAluno: number,
    dados: {
      tipo_treino: string; dia_semana: string;
      data_inicio: string; data_final: string;
      objetivo?: string; observacoes?: string;
      exercicios: ExercicioMontado[];
    },
  ) => {
    const resposta = await requisicao<{
      ok: boolean; cod_treino: number; mensagem: string;
    }>(`/api/app/v1/instrutor/alunos/${codAluno}/treinos/`, {
      method: 'POST', body: dados,
    });
    invalidarCache('instrutor-inicio', `instrutor-aluno-${codAluno}`);
    return resposta;
  },

  salvarAvaliacao: async (
    codAluno: number,
    dados: {
      data_avaliacao: string; peso: number;
      altura: number | null; meta: number | null;
      observacoes: string; validade_ate: string;
    },
  ) => {
    const resposta = await requisicao<{ ok: boolean; mensagem: string }>(
      `/api/app/v1/instrutor/alunos/${codAluno}/avaliacoes/`,
      { method: 'POST', body: dados });
    invalidarCache('instrutor-inicio', `instrutor-aluno-${codAluno}`);
    return resposta;
  },

  contatoAluno: async (codAluno: number, email: string, telefone: string) => {
    const resposta = await requisicao<{ ok: boolean; mensagem: string }>(
      `/api/app/v1/instrutor/alunos/${codAluno}/contato/`,
      { method: 'POST', body: { email, telefone } });
    invalidarCache('instrutor-inicio', `instrutor-aluno-${codAluno}`);
    return resposta;
  },

  presencaAula: async (aulaId: number, resultado: string) => {
    const resposta = await requisicao<{
      ok: boolean; status: string; mensagem: string;
    }>(`/api/app/v1/instrutor/agenda/${aulaId}/presenca/`, {
      method: 'POST', body: { resultado },
    });
    invalidarCache('instrutor-inicio', 'notificacoes');
    return resposta;
  },

  // ---- App do admin (gestao da propria academia) ----
  adminEu: (forcar = false) =>
    leituraComCache<AdminEu>(
      'admin-eu',
      () => requisicao<AdminEu>('/api/app/v1/admin/eu/'),
      forcar,
    ),

  adminInicio: (forcar = false) =>
    leituraComCache<AdminInicio>(
      'admin-inicio',
      async () => {
        const dados = await requisicao<AdminInicio>(
          '/api/app/v1/admin/inicio/');
        guardarCache('notificacoes', dados.notificacoes);
        return dados;
      },
      forcar,
    ),

  adminAcao: async (
    caminho: string,
    dados: Record<string, unknown>,
  ): Promise<AcaoAdminResposta> => {
    const resposta = await requisicao<AcaoAdminResposta>(
      `/api/app/v1/admin/${caminho}`,
      { method: 'POST', body: dados });
    invalidarCache('admin-inicio', 'notificacoes');
    return resposta;
  },

  // Cobrar agora os vencidos: mesmo ciclo do Financeiro web.
  adminTestarConexaoGateway: async () => {
    const resposta = await requisicao<{
      ok: boolean; mensagem: string;
    }>('/api/app/v1/admin/financeiro/testar-conexao/', {
      method: 'POST', body: {},
    });
    return resposta;
  },
  // Salvar financeiro do modal: mesmos campos da tela web;
  // segredo vazio mantem o atual no servidor.
  adminSalvarGateway: async (dados: Record<string, unknown>) => {
    const resposta = await requisicao<{
      ok: boolean; mensagem: string;
    }>('/api/app/v1/admin/financeiro/salvar/', {
      method: 'POST', body: dados,
    });
    invalidarCache('admin-inicio', 'notificacoes');
    return resposta;
  },
  // Salvar acesso/catraca do modal: mesmo servico da tela web;
  // a chave nova volta uma unica vez para colar no conector.
  adminSalvarAcesso: async (dados: Record<string, unknown>) => {
    const resposta = await requisicao<{
      ok: boolean; mensagem: string; chave_nova: string;
    }>('/api/app/v1/admin/acesso/salvar/', {
      method: 'POST', body: dados,
    });
    invalidarCache('admin-inicio', 'notificacoes');
    return resposta;
  },
  adminSimularAcesso: async (dados: Record<string, unknown>) => {
    const resposta = await requisicao<{
      ok: boolean; liberado: boolean; nome: string;
      motivo: string;
    }>('/api/app/v1/admin/acesso/simular/', {
      method: 'POST', body: dados,
    });
    invalidarCache('admin-inicio', 'notificacoes');
    return resposta;
  },
  adminImportacaoPrevia: (uri: string, nomeArquivo: string) =>
    requisicaoArquivo<PreviaImportacaoAdmin>(
      '/api/app/v1/admin/importacao/previa/',
      'planilha', uri, nomeArquivo),
  adminImportacaoConfirmar: async (tokenPrevia: string) => {
    const resposta = await requisicao<{
      ok: boolean; mensagem: string;
    }>('/api/app/v1/admin/importacao/confirmar/', {
      method: 'POST', body: { token_previa: tokenPrevia },
    });
    invalidarCache('admin-inicio', 'notificacoes');
    return resposta;
  },
  adminDispararCobrancas: async () => {
    const resposta = await requisicao<{
      ok: boolean; mensagem: string;
      resultado: Record<string, unknown>;
    }>('/api/app/v1/admin/financeiro/disparar/', {
      method: 'POST', body: {},
    });
    invalidarCache('admin-inicio', 'notificacoes');
    return resposta;
  },
};
