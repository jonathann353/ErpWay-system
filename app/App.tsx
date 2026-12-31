import React, { useEffect, useRef, useState } from 'react';
import {
  Animated,
  AppState,
  Dimensions,
  Easing,
  Linking,
  Modal,
  PanResponder,
  Platform,
  Pressable,
  SafeAreaView,
  StatusBar as BarraStatus,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { useFonts, Inter_400Regular, Inter_700Bold, Inter_900Black } from '@expo-google-fonts/inter';
import { api } from './src/api/client';
import { AuthProvider, useAuth } from './src/auth/AuthContext';
import BrilhoRadial from './src/components/BrilhoRadial';
import AberturaAnimada, {
  DURACAO_ABERTURA_MS,
  DURACAO_POS_LOGIN_MS,
} from './src/components/AberturaAnimada';
import Constants from 'expo-constants';
import * as Updates from 'expo-updates';
import * as SecureStore from 'expo-secure-store';
import {
  Avatar, Botao, Card, Dialogo, Selo, vibrar,
  type DialogoDados,
} from './src/components/ui';
import AvisosScreen from './src/screens/AvisosScreen';
import CatalogoScreen from './src/screens/CatalogoScreen';
import EvolucaoScreen from './src/screens/EvolucaoScreen';
import HomeScreen from './src/screens/HomeScreen';
import LoginScreen, { LogoW } from './src/screens/LoginScreen';
import ConfiguracaoScreen from './src/screens/MaisScreen';
import ConquistasScreen from './src/screens/ConquistasScreen';
import MeusDadosScreen from './src/screens/MeusDadosScreen';
import ConferenciaScreen from './src/screens/ConferenciaScreen';
import PagamentoScreen from './src/screens/PagamentoScreen';
import TreinoScreen from './src/screens/TreinoScreen';
import {
  InstrutorAgendaScreen,
  InstrutorAlunoScreen,
  InstrutorAlunosScreen,
  InstrutorConfiguracaoScreen,
  InstrutorInicioScreen,
  InstrutorMeusDadosScreen,
} from './src/screens/InstrutorScreens';
import {
  AdminAgendaScreen,
  AdminAlunosScreen,
  AdminFinanceiroScreen,
  AdminInicioScreen,
  AdminMaisScreen,
  AdminMeusDadosScreen,
  type AtalhoAdmin,
} from './src/screens/AdminScreens';
import { colors, glowAmarelo, radius, sombra, spacing } from './src/theme';
import { aoTocarPush } from './src/lib/push';

// Menu inferior: Inicio, Treino, Pagar, Configuracao (a antiga
// "Mais"). Avisos so no sino do cabecalho, conquistas no trofeu
// ao lado do sino, perfil pela foto e evolucao em tela propria.
type Aba =
  | 'inicio'
  | 'treino'
  | 'pagar'
  | 'alunos'
  | 'agenda'
  | 'financeiro'
  | 'mais'
  | 'configuracao';
type TelaExtra =
  | 'catalogo'
  | 'evolucao'
  | 'avisos'
  | 'conquistas'
  | 'meusdados'
  | 'conferencia'
  | 'aluno-instrutor'
  | null;

// Aluno: Inicio, Treino, Pagar, Configuracao. Instrutor:
// Inicio, Alunos, Agenda, Configuracao (previa aprovada).
// Avisos nos dois papeis so no sino do cabecalho.
const ABAS_ALUNO: { id: Aba; rotulo: string; icone: string }[] = [
  { id: 'inicio', rotulo: 'Início', icone: '⌂' },
  { id: 'treino', rotulo: 'Treino', icone: '🏋' },
  { id: 'pagar', rotulo: 'Pagar', icone: '◆' },
  { id: 'configuracao', rotulo: 'Configuração', icone: '⚙' },
];
// Admin (previa aprovada): Inicio, Alunos, Financeiro,
// Agenda, Mais. Sino fixo no cabecalho, sem trofeu.
const ABAS_ADMIN: { id: Aba; rotulo: string; icone: string }[] = [
  { id: 'inicio', rotulo: 'Início', icone: '⌂' },
  { id: 'alunos', rotulo: 'Alunos', icone: '👥' },
  { id: 'financeiro', rotulo: 'Financeiro', icone: '◆' },
  { id: 'agenda', rotulo: 'Agenda', icone: '📅' },
  { id: 'mais', rotulo: 'Mais', icone: '▦' },
];
const ABAS_INSTRUTOR: { id: Aba; rotulo: string; icone: string }[] = [
  { id: 'inicio', rotulo: 'Início', icone: '⌂' },
  { id: 'alunos', rotulo: 'Alunos', icone: '👥' },
  { id: 'agenda', rotulo: 'Agenda', icone: '📅' },
  { id: 'configuracao', rotulo: 'Configuração', icone: '⚙' },
];


function versaoMaisNova(atual: string, instalada: string): boolean {
  const partes = (v: string) =>
    v.replace(/^v/, '').split('.').map((n) => Number(n) || 0);
  const a = partes(atual);
  const b = partes(instalada);
  for (let i = 0; i < Math.max(a.length, b.length); i += 1) {
    if ((a[i] ?? 0) !== (b[i] ?? 0)) return (a[i] ?? 0) > (b[i] ?? 0);
  }
  return false;
}

function textoNotas(notas: string[] | undefined): string {
  const limpas = (notas ?? []).filter((n) => n.trim());
  if (!limpas.length) return '';
  return `\n\nO que foi ajustado:\n${limpas.map((n) => `• ${n}`).join('\n')}`;
}

interface AtualizacaoInfo {
  versao: string;
  notas: string[];
}

/**
 * Atualizacao dentro do app, como nos apps da loja: ao abrir
 * e ao voltar ao primeiro plano, o app pergunta se ha versao
 * nova de tela/logica (OTA). Havendo, avisa com as notas e o
 * botao Atualizar baixa so o codigo novo por dentro e aplica
 * ao reabrir, sem baixar/instalar o aplicativo de novo. Ao
 * finalizar, mostra o card "Atualizacao concluida" com a
 * versao nova e o que foi ajustado. "Depois" cala aquela
 * atualizacao neste aparelho. Mudanca de parte nativa nao
 * entra por OTA: ai o aviso cai para o link do APK/loja.
 */
function AvisoAtualizacao() {
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const [baixando, setBaixando] = useState(false);
  const abertoRef = useRef(false);
  const fecharRef = useRef<(() => void) | null>(null);

  function mostrar(dados: DialogoDados, aoFecharExtra?: () => void) {
    abertoRef.current = true;
    fecharRef.current = aoFecharExtra ?? null;
    setDialogo(dados);
  }
  function fechar() {
    const extra = fecharRef.current;
    fecharRef.current = null;
    abertoRef.current = false;
    setBaixando(false);
    setDialogo(null);
    extra?.();
  }

  useEffect(() => {
    let ativo = true;
    async function consultar() {
      if (abertoRef.current) return;
      try {
        // Card de conclusao: gravado antes de reabrir com o
        // codigo novo, mostrado uma unica vez ao finalizar.
        const concluida = await SecureStore.getItemAsync(
          'waygym.atualizacao_concluida');
        if (!ativo) return;
        if (concluida) {
          await SecureStore.deleteItemAsync(
            'waygym.atualizacao_concluida');
          let info: AtualizacaoInfo | null = null;
          try {
            info = JSON.parse(concluida) as AtualizacaoInfo;
          } catch {
            info = null;
          }
          if (info?.versao) {
            mostrar({
              titulo: 'Atualização concluída',
              mensagem:
                `Você já está na versão ${info.versao} do ` +
                `WayGym.${textoNotas(info.notas)}`,
              icone: '✓',
              somenteOk: true,
              textoConfirmar: 'Entendi',
              aoConfirmar: () => fechar(),
            });
            return;
          }
        }
        const instalada = Constants.expoConfig?.version ?? '';
        if (!instalada) return;
        // 1) OTA: codigo novo por dentro do app.
        if (!__DEV__ && Updates.isEnabled) {
          try {
            const checagem = await Updates.checkForUpdateAsync();
            if (!ativo) return;
            if (checagem.isAvailable && checagem.manifest) {
              const extra = ((checagem.manifest as {
                extra?: { waygym?: AtualizacaoInfo };
              }).extra ?? {});
              const info = extra.waygym;
              const versaoNova = info?.versao ?? '';
              // Mesmo codigo do binario instalado: nao incomoda.
              if (!versaoNova || !versaoMaisNova(versaoNova, instalada)) {
                return;
              }
              const calada = await SecureStore.getItemAsync(
                'waygym.ota_calada');
              if (!ativo || calada === checagem.manifest.id) return;
              const notas = info?.notas ?? [];
              mostrar({
                titulo: 'Nova versão disponível',
                mensagem:
                  `A versão ${versaoNova} do WayGym já está ` +
                  `no ar (você está na ${instalada}). Toque em ` +
                  'Atualizar: a atualização acontece dentro do ' +
                  'app, sem baixar o aplicativo de novo.' +
                  textoNotas(notas),
                icone: '⬇',
                textoConfirmar: 'Atualizar',
                textoCancelar: 'Depois',
                aoConfirmar: () => {
                  void (async () => {
                    setBaixando(true);
                    try {
                      await Updates.fetchUpdateAsync();
                      await SecureStore.setItemAsync(
                        'waygym.atualizacao_concluida',
                        JSON.stringify({ versao: versaoNova, notas }));
                      await Updates.reloadAsync();
                    } catch {
                      setBaixando(false);
                      mostrar({
                        titulo: 'Não foi possível atualizar',
                        mensagem:
                          'A atualização não baixou agora. ' +
                          'Confira a conexão e tente de novo ' +
                          'ao abrir o app.',
                        icone: '!',
                        somenteOk: true,
                        textoConfirmar: 'Entendi',
                        aoConfirmar: () => fechar(),
                      });
                    }
                  })();
                },
              }, () => {
                void SecureStore.setItemAsync(
                  'waygym.ota_calada', checagem.manifest?.id ?? '');
              });
              return;
            }
          } catch {
            // Sem OTA (servidor antigo/sem manifesto): cai
            // para o aviso de APK abaixo.
          }
        }
        // 2) Parte nativa nova: baixar o aplicativo atualizado.
        // Mesmo runtime = tela/logica: entra por dentro do
        // app (OTA acima) e nunca vira download de APK, mesmo
        // se o manifesto ainda nao estiver no ar (defeito da
        // v1.0.25 -> v1.0.26). Sem aviso agora; na proxima
        // abertura o OTA ja responde.
        const dados = await api.versaoApp();
        const url = Platform.OS === 'ios'
          ? dados.url_ios : dados.url_android;
        if (!ativo || !dados.versao_atual || !url) return;
        if (!versaoMaisNova(dados.versao_atual, instalada)) return;
        if (
          dados.runtime_atual &&
          Updates.runtimeVersion &&
          dados.runtime_atual === Updates.runtimeVersion
        ) return;
        const calada = await SecureStore.getItemAsync(
          'waygym.versao_calada');
        if (!ativo || calada === dados.versao_atual) return;
        mostrar({
          titulo: 'Nova versão disponível',
          mensagem:
            `A versão ${dados.versao_atual} do WayGym já está ` +
            `no ar (você está na ${instalada}). Esta atualização ` +
            'mexe na parte nativa do app: toque em Atualizar ' +
            'para baixar e instalar por cima, sem perder seu ' +
            `acesso.${textoNotas(dados.notas)}`,
          icone: '⬇',
          textoConfirmar: 'Atualizar',
          textoCancelar: 'Depois',
          aoConfirmar: () => {
            fechar();
            void Linking.openURL(url);
          },
        }, () => {
          void SecureStore.setItemAsync(
            'waygym.versao_calada', dados.versao_atual);
        });
      } catch {
        // Sem conexao/servidor antigo: nao incomoda.
      }
    }
    void consultar();
    const assinatura = AppState.addEventListener('change', (estado) => {
      if (estado === 'active') void consultar();
    });
    return () => {
      ativo = false;
      assinatura.remove();
    };
    // mostrar/fechar sao estaveis o bastante para este efeito.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <Dialogo dados={dialogo} aoFechar={fechar} carregando={baixando} />
  );
}

function TelaBloqueio() {
  const { aluno, desbloquear, sair } = useAuth();
  const [tentando, setTentando] = useState(false);

  async function tentar() {
    setTentando(true);
    try {
      await desbloquear();
    } finally {
      setTentando(false);
    }
  }

  useEffect(() => {
    void tentar();
    // Só na primeira exibição da trava.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <View style={styles.bloqueio}>
      <BrilhoRadial esquerda={88} topo={8} largura={520} altura={380} />
      <LogoW />
      <Text style={styles.bloqueioTitulo}>
        Olá, {aluno?.nome.split(' ')[0] ?? 'aluno'}
      </Text>
      <Text style={styles.bloqueioTexto}>
        Use sua biometria para desbloquear o WayGym.
      </Text>
      <Botao
        texto="◎  Desbloquear"
        aoTocar={() => void tentar()}
        carregando={tentando}
      />
      <Botao
        texto="Sair da conta"
        aoTocar={() => void sair()}
        variante="secundario"
      />
    </View>
  );
}

function Conteudo() {
  const { aluno, usuario, restaurando, bloqueado } = useAuth();
  const ehInstrutor = usuario?.papel === 'instrutor';
  const ehAdmin = usuario?.papel === 'admin';
  const ABAS = ehAdmin ? ABAS_ADMIN : ehInstrutor ? ABAS_INSTRUTOR : ABAS_ALUNO;
  const [aba, setAba] = useState<Aba>('inicio');
  const [extra, setExtra] = useState<TelaExtra>(null);
  const [naoLidas, setNaoLidas] = useState(0);
  const [avisoNovo, setAvisoNovo] = useState<string | null>(null);
  const [perfilAberto, setPerfilAberto] = useState(false);
  const [codAlunoInstrutor, setCodAlunoInstrutor] = useState<number | null>(null);
  const [atalhoAdmin, setAtalhoAdmin] = useState<AtalhoAdmin | null>(null);
  const [resumo, setResumo] = useState<{
    planoNome: string | null;
    planoValor: string | null;
    status: string;
    instrutor: string;
    fotoUrl: string | null;
  } | null>(null);
  const [larguraBarra, setLarguraBarra] = useState(0);
  // Abertura animada: versao 1 na entrada (10s, pulavel) e,
  // depois do login/restauracao, a variante do papel (aluno
  // barra/placas, instrutor grade W) enquanto os dados da
  // tela inicial carregam atras dela. Pular e imediato.
  const [faseAbertura, setFaseAbertura] =
    useState<'inicial' | 'papel' | null>('inicial');
  const [inicioFase, setInicioFase] = useState(() => Date.now());
  const [agoraAbertura, setAgoraAbertura] = useState(() => Date.now());
  const [dadosProntos, setDadosProntos] = useState(false);
  const aberturaPuladaRef = useRef(false);
  const papelMostradoRef = useRef<string | null>(null);
  const naoLidasRef = useRef<number | null>(null);
  const abaRef = useRef<Aba>('inicio');
  abaRef.current = aba;
  const extraRef = useRef<TelaExtra>(null);
  extraRef.current = extra;
  const abasRef = useRef(ABAS);
  abasRef.current = ABAS;

  const transicao = useRef(new Animated.Value(1)).current;
  const indicador = useRef(new Animated.Value(0)).current;
  const faixa = useRef(new Animated.Value(0)).current;
  const direcao = useRef(1);

  function trocarAba(nova: Aba) {
    const atual = ABAS.findIndex((a) => a.id === abaRef.current);
    const destino = ABAS.findIndex((a) => a.id === nova);
    direcao.current = destino >= atual ? 1 : -1;
    setExtra(null);
    if (nova !== abaRef.current) {
      vibrar(10);
      setAba(nova);
    }
  }
  const trocarRef = useRef(trocarAba);
  trocarRef.current = trocarAba;

  // Atalho do Inicio do admin: vai para a tela dona do modal e
  // ela abre o modal pedido uma unica vez.
  function abrirAtalhoAdmin(atalho: AtalhoAdmin) {
    setAtalhoAdmin(atalho);
    trocarAba(
      atalho === 'novo-aluno' || atalho === 'instrutor'
        ? 'alunos'
        : atalho === 'agendar'
          ? 'agenda'
          : 'mais',
    );
  }

  // Tocar no push (app fechado ou aberto) abre os Avisos.
  useEffect(() => {
    if (!usuario) return undefined;
    return aoTocarPush(() => setExtra('avisos'));
  }, [usuario]);

  // Transição de tela: entra deslizando do lado da navegação.
  useEffect(() => {
    transicao.setValue(0);
    Animated.timing(transicao, {
      toValue: 1,
      duration: 340,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  }, [aba, extra, transicao]);

  useEffect(() => {
    Animated.spring(indicador, {
      toValue: ABAS.findIndex((a) => a.id === aba),
      friction: 9,
      tension: 90,
      useNativeDriver: true,
    }).start();
  }, [aba, indicador, ABAS]);

  useEffect(() => {
    Animated.spring(faixa, {
      toValue: avisoNovo ? 1 : 0,
      friction: 8,
      tension: 80,
      useNativeDriver: true,
    }).start();
  }, [avisoNovo, faixa]);

  // Deslizar para o lado troca de aba, como nos apps nativos.
  const gestoAbas = useRef(
    PanResponder.create({
      onMoveShouldSetPanResponder: (e, g) =>
        extraRef.current === null &&
        (e.nativeEvent.pageX - g.dx < 28 ||
          e.nativeEvent.pageX - g.dx >
            Dimensions.get('window').width - 28) &&
        Math.abs(g.dx) > 42 &&
        Math.abs(g.dx) > Math.abs(g.dy) * 2.2,
      onPanResponderRelease: (_e, g) => {
        if (Math.abs(g.dx) < 72) return;
        const abas = abasRef.current;
        const atual = abas.findIndex((a) => a.id === abaRef.current);
        const destino = g.dx < 0 ? atual + 1 : atual - 1;
        const abaDestino = abas[destino];
        if (abaDestino) trocarRef.current(abaDestino.id);
      },
    }),
  ).current;

  // Avisos chegando com o app aberto: consulta periodica e ao
  // voltar ao primeiro plano. Notificacao nova fora da aba
  // Avisos vira faixa tocavel no topo (push real com o app
  // fechado exige build proprio + FCM/APNs; ver app/README.md).
  useEffect(() => {
    if (!aluno || bloqueado) return;
    let ativo = true;
    async function consultar(inicial: boolean) {
      try {
        const r = await api.notificacoes(true);
        if (!ativo) return;
        const anteriores = naoLidasRef.current;
        naoLidasRef.current = r.nao_lidas;
        setNaoLidas(r.nao_lidas);
        if (
          !inicial &&
          anteriores !== null &&
          r.nao_lidas > anteriores &&
          extraRef.current !== 'avisos'
        ) {
          const nova = r.notificacoes.find((n) => !n.lida);
          vibrar([0, 70, 60, 70]);
          setAvisoNovo(nova ? nova.titulo : 'Você tem um aviso novo');
        }
      } catch {
        // Falha temporaria nao derruba a sessao nem o badge.
      }
    }
    void consultar(true);
    const intervalo = setInterval(() => void consultar(false), 30000);
    const assinatura = AppState.addEventListener('change', (estado) => {
      if (estado === 'active') void consultar(false);
    });
    return () => {
      ativo = false;
      clearInterval(intervalo);
      assinatura.remove();
    };
  }, [aluno, bloqueado]);

  // Resumo para o card de perfil (foto no cabecalho): mesma
  // leitura em cache da abertura, sem chamada extra pesada.
  useEffect(() => {
    if (!aluno || bloqueado) return;
    if (ehAdmin) {
      let ativoAdmin = true;
      api.adminInicio().then((dados) => {
        if (!ativoAdmin) return;
        setResumo({
          planoNome: null, planoValor: null, status: '',
          instrutor: '', fotoUrl: dados.admin.foto_url ?? null,
        });
        naoLidasRef.current = dados.kpis.notificacoes_nao_lidas;
        setNaoLidas(dados.kpis.notificacoes_nao_lidas);
      }).catch(() => null).finally(() => {
        if (ativoAdmin) setDadosProntos(true);
      });
      return () => { ativoAdmin = false; };
    }
    if (ehInstrutor) {
      let ativoInstrutor = true;
      api.instrutorEu().then((dados) => {
        if (!ativoInstrutor) return;
        setResumo({
          planoNome: null, planoValor: null, status: '',
          instrutor: '', fotoUrl: dados.instrutor.foto_url ?? null,
        });
      }).catch(() => null).finally(() => {
        if (ativoInstrutor) setDadosProntos(true);
      });
      return () => { ativoInstrutor = false; };
    }
    let ativo = true;
    api
      .inicio()
      .then((dados) => {
        if (!ativo) return;
        setResumo({
          planoNome: dados.eu.plano.nome,
          planoValor: dados.eu.plano.valor_fmt,
          status: dados.eu.aluno.status,
          instrutor: dados.eu.aluno.nome_instrutor ?? '',
          fotoUrl: dados.eu.aluno.foto_url ?? null,
        });
      })
      .catch(() => null)
      .finally(() => {
        if (ativo) setDadosProntos(true);
      });
    return () => {
      ativo = false;
    };
  }, [aluno, bloqueado, ehInstrutor, ehAdmin]);

  // Pre-carrega o catalogo em segundo plano: abrir o catalogo
  // depois e instantaneo (cache de 10 min no cliente).
  useEffect(() => {
    if (!aluno || bloqueado || ehAdmin) return;
    const relogio = setTimeout(() => {
      void api.catalogo().catch(() => null);
    }, 2500);
    return () => clearTimeout(relogio);
  }, [aluno, bloqueado, ehAdmin]);

  useEffect(() => {
    if (!avisoNovo) return;
    const relogio = setTimeout(() => setAvisoNovo(null), 8000);
    return () => clearTimeout(relogio);
  }, [avisoNovo]);

  useEffect(() => {
    if (usuario && !ABAS.some((a) => a.id === aba)) setAba('inicio');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [usuario?.papel]);

  const chaveUsuario = usuario
    ? `${usuario.papel}:${usuario.cod_aluno ?? usuario.cod_instrutor ?? usuario.nome}`
    : null;
  const duracaoFase =
    faseAbertura === 'inicial'
      ? DURACAO_ABERTURA_MS
      : DURACAO_POS_LOGIN_MS[ehAdmin ? 'admin' : ehInstrutor ? 'instrutor' : 'aluno'] ?? 2600;
  const decorridoFase = Math.max(0, agoraAbertura - inicioFase);
  const prontoFase =
    faseAbertura === 'inicial'
      ? !restaurando
      : dadosProntos || decorridoFase > 12000;
  const progressoAbertura = prontoFase
    ? Math.min(100, (decorridoFase / duracaoFase) * 100)
    : Math.min(92, (decorridoFase / duracaoFase) * 100);
  const etapaAbertura =
    faseAbertura === 'inicial'
      ? restaurando
        ? 'Validando a sessão e buscando seus dados…'
        : 'Carregando…'
      : dadosProntos
        ? 'Quase lá…'
        : 'Montando o seu painel…';

  function avancarAbertura() {
    if (faseAbertura === 'inicial') {
      aberturaPuladaRef.current = false;
      if (usuario && !bloqueado && chaveUsuario) {
        papelMostradoRef.current = chaveUsuario;
        setInicioFase(Date.now());
        setAgoraAbertura(Date.now());
        setFaseAbertura('papel');
      } else {
        setFaseAbertura(null);
      }
    } else if (faseAbertura === 'papel') {
      setFaseAbertura(null);
    }
  }
  const avancarRef = useRef(avancarAbertura);
  avancarRef.current = avancarAbertura;

  function pularAbertura() {
    if (faseAbertura === 'inicial' && restaurando) {
      // Pular nao espera os 10s: assim que a sessao resolver,
      // avanca direto (login ou animacao do papel).
      aberturaPuladaRef.current = true;
      return;
    }
    avancarAbertura();
  }

  useEffect(() => {
    if (!faseAbertura) return;
    const relogio = setInterval(() => setAgoraAbertura(Date.now()), 100);
    return () => clearInterval(relogio);
  }, [faseAbertura]);

  useEffect(() => {
    if (!faseAbertura) return;
    if (bloqueado && faseAbertura === 'inicial') {
      // Biometria primeiro: a abertura nao cobre a trava.
      setFaseAbertura(null);
      return;
    }
    if (aberturaPuladaRef.current && !restaurando) {
      avancarRef.current();
      return;
    }
    if (decorridoFase >= duracaoFase && prontoFase) {
      avancarRef.current();
    }
  }, [faseAbertura, decorridoFase, duracaoFase, prontoFase, restaurando, bloqueado]);

  useEffect(() => {
    if (!usuario) {
      papelMostradoRef.current = null;
      setDadosProntos(false);
      return;
    }
    // Login novo (ou desbloqueio) depois da abertura inicial:
    // mostra a animacao do papel uma vez por sessao.
    if (
      faseAbertura === null &&
      !bloqueado &&
      chaveUsuario &&
      papelMostradoRef.current !== chaveUsuario
    ) {
      papelMostradoRef.current = chaveUsuario;
      setInicioFase(Date.now());
      setAgoraAbertura(Date.now());
      setFaseAbertura('papel');
    }
  }, [usuario, bloqueado, faseAbertura, chaveUsuario]);

  const sobreposicaoAbertura = faseAbertura ? (
    <View style={styles.sobreposicaoAbertura}>
      <AberturaAnimada
        papel={
          faseAbertura === 'inicial'
            ? 'abertura'
            : ehAdmin
              ? 'admin'
              : ehInstrutor
                ? 'instrutor'
                : 'aluno'
        }
        nome={usuario?.nome ?? null}
        academia={usuario?.academia_nome ?? null}
        etapa={etapaAbertura}
        progresso={progressoAbertura}
        aoPular={pularAbertura}
        rotuloPular={faseAbertura === 'papel' ? 'Entrar agora' : 'Pular'}
      />
    </View>
  ) : null;

  if (restaurando) {
    return sobreposicaoAbertura ?? (
      <AberturaAnimada
        papel="abertura"
        etapa="Validando a sessão e buscando seus dados…"
        progresso={92}
        aoPular={() => null}
      />
    );
  }
  if (!aluno) {
    return (
      <View style={styles.fundo}>
        <LoginScreen />
        {sobreposicaoAbertura}
      </View>
    );
  }
  if (bloqueado) return <TelaBloqueio />;

  const larguraAba = larguraBarra > 0 ? larguraBarra / ABAS.length : 0;
  const hora = new Date().getHours();
  const saudacao =
    hora < 12 ? 'Bom dia' : hora < 18 ? 'Boa tarde' : 'Boa noite';
  const primeiroNome = aluno.nome.split(' ')[0] ?? aluno.nome;

  return (
    <View style={styles.fundo}>
      {sobreposicaoAbertura}
      {/* Cabecalho fixo: foto, nome, mensagem e sino de avisos
          sempre visiveis; aviso nao ocupa o menu inferior. */}
      <View style={styles.cabecalho}>
        <Pressable
          style={styles.cabecalhoPerfil}
          onPress={() => setPerfilAberto(true)}
          accessibilityLabel="Abrir meu perfil"
        >
          <Avatar nome={aluno.nome} tamanho={48} fotoUrl={aluno.foto_url ?? resumo?.fotoUrl} />
          <View style={styles.cabecalhoTexto}>
            <Text style={styles.cabecalhoSaudacao} numberOfLines={1}>
              {saudacao}, {primeiroNome}
            </Text>
            <Text style={styles.cabecalhoAcademia} numberOfLines={1}>
              {aluno.academia_nome || 'WayGym'}
            </Text>
          </View>
        </Pressable>
        {!ehInstrutor && !ehAdmin ? (
        <Pressable
          style={[
            styles.sino,
            extra === 'conquistas' && styles.sinoAtivo,
          ]}
          onPress={() =>
            setExtra(extra === 'conquistas' ? null : 'conquistas')
          }
          accessibilityLabel="Conquistas"
        >
          <Text style={styles.sinoIcone}>🏆</Text>
        </Pressable>
        ) : null}
        <Pressable
          style={[
            styles.sino,
            extra === 'avisos' && styles.sinoAtivo,
          ]}
          onPress={() => setExtra(extra === 'avisos' ? null : 'avisos')}
          accessibilityLabel={
            naoLidas > 0
              ? `Avisos, ${naoLidas} novo(s)`
              : 'Avisos'
          }
        >
          <Text style={styles.sinoIcone}>🔔</Text>
          {naoLidas > 0 ? (
            <View style={styles.badge}>
              <Text style={styles.badgeTexto}>
                {naoLidas > 9 ? '9+' : naoLidas}
              </Text>
            </View>
          ) : null}
        </Pressable>
      </View>
      {avisoNovo ? (
        <Animated.View
          style={[
            styles.faixaAviso,
            {
              opacity: faixa,
              transform: [
                {
                  translateY: faixa.interpolate({
                    inputRange: [0, 1],
                    outputRange: [-90, 0],
                  }),
                },
              ],
            },
          ]}
        >
          <Pressable
            style={styles.faixaToque}
            onPress={() => {
              setAvisoNovo(null);
              setExtra('avisos');
            }}
          >
            <Text style={styles.faixaIcone}>🔔</Text>
            <View style={styles.faixaTextoCaixa}>
              <Text style={styles.faixaRotulo}>Aviso novo</Text>
              <Text style={styles.faixaTexto} numberOfLines={2}>
                {avisoNovo}
              </Text>
            </View>
            <Text style={styles.faixaAbrir}>Abrir ›</Text>
          </Pressable>
        </Animated.View>
      ) : null}

      <Animated.View
        style={[
          styles.area,
          {
            opacity: transicao,
            transform: [
              {
                translateX: transicao.interpolate({
                  inputRange: [0, 1],
                  outputRange: [34 * direcao.current, 0],
                }),
              },
            ],
          },
        ]}
        {...gestoAbas.panHandlers}
      >
        {extra === 'catalogo' ? (
          <CatalogoScreen aoVoltar={() => setExtra(null)} />
        ) : extra === 'avisos' ? (
          <AvisosScreen
            aoMudarNaoLidas={(n) => {
              naoLidasRef.current = n;
              setNaoLidas(n);
            }}
          />
        ) : extra === 'evolucao' ||
          extra === 'conquistas' ||
          extra === 'conferencia' ||
          extra === 'meusdados' ? (
          <View style={styles.area}>
            <Pressable
              style={styles.voltarFlutuante}
              onPress={() => setExtra(null)}
              accessibilityLabel="Voltar"
            >
              <Text style={styles.voltarTexto}>‹</Text>
            </Pressable>
            {extra === 'evolucao' ? (
              <EvolucaoScreen />
            ) : extra === 'conquistas' ? (
              <ConquistasScreen />
            ) : extra === 'conferencia' ? (
              <ConferenciaScreen
                papel={ehInstrutor ? 'instrutor' : 'aluno'}
                aoAbrirMeusDados={() => setExtra('meusdados')}
              />
            ) : ehAdmin ? (
              <AdminMeusDadosScreen />
            ) : ehInstrutor ? (
              <InstrutorMeusDadosScreen />
            ) : (
              <MeusDadosScreen />
            )}
          </View>
        ) : extra === 'aluno-instrutor' && codAlunoInstrutor !== null ? (
          <InstrutorAlunoScreen
            codAluno={codAlunoInstrutor}
            aoVoltar={() => setExtra(null)}
          />
        ) : ehAdmin && aba === 'inicio' ? (
          <AdminInicioScreen
            aoAbrirAlunos={() => trocarAba('alunos')}
            aoAbrirFinanceiro={() => trocarAba('financeiro')}
            aoAbrirAgenda={() => trocarAba('agenda')}
            aoAbrirAtalho={abrirAtalhoAdmin}
          />
        ) : ehAdmin && aba === 'alunos' ? (
          <AdminAlunosScreen
            atalhoInicial={
              atalhoAdmin === 'novo-aluno' || atalhoAdmin === 'instrutor'
                ? atalhoAdmin
                : null
            }
            aoConsumirAtalho={() => setAtalhoAdmin(null)}
          />
        ) : ehAdmin && aba === 'financeiro' ? (
          <AdminFinanceiroScreen />
        ) : ehAdmin && aba === 'agenda' ? (
          <AdminAgendaScreen
            atalhoInicial={atalhoAdmin === 'agendar' ? 'agendar' : null}
            aoConsumirAtalho={() => setAtalhoAdmin(null)}
          />
        ) : ehAdmin ? (
          <AdminMaisScreen
            aoAbrirMeusDados={() => setExtra('meusdados')}
            aoAbrirAvisos={() => setExtra('avisos')}
            modalInicial={
              atalhoAdmin === 'planos' ||
              atalhoAdmin === 'relatorio' ||
              atalhoAdmin === 'importacao' ||
              atalhoAdmin === 'assinatura'
                ? atalhoAdmin
                : null
            }
            aoConsumirAtalho={() => setAtalhoAdmin(null)}
          />
        ) : ehInstrutor && aba === 'inicio' ? (
          <InstrutorInicioScreen
            aoAbrirAluno={(cod) => {
              setCodAlunoInstrutor(cod);
              setExtra('aluno-instrutor');
            }}
            aoAbrirAlunos={() => trocarAba('alunos')}
            aoAbrirAgenda={() => trocarAba('agenda')}
          />
        ) : ehInstrutor && aba === 'alunos' ? (
          <InstrutorAlunosScreen
            aoAbrirAluno={(cod) => {
              setCodAlunoInstrutor(cod);
              setExtra('aluno-instrutor');
            }}
          />
        ) : ehInstrutor && aba === 'agenda' ? (
          <InstrutorAgendaScreen />
        ) : ehInstrutor ? (
          <InstrutorConfiguracaoScreen
            aoAbrirMeusDados={() => setExtra('meusdados')}
            aoAbrirAlunos={() => trocarAba('alunos')}
            aoAbrirAgenda={() => trocarAba('agenda')}
            aoAbrirCatalogo={() => setExtra('catalogo')}
            aoAbrirAvisos={() => setExtra('avisos')}
            aoAbrirConferencia={() => setExtra('conferencia')}
          />
        ) : aba === 'inicio' ? (
          <HomeScreen
            aoAbrirTreino={() => trocarAba('treino')}
            aoAbrirPagamento={() => trocarAba('pagar')}
            aoAbrirEvolucao={() => setExtra('evolucao')}
          />
        ) : aba === 'treino' ? (
          <TreinoScreen aoAbrirCatalogo={() => setExtra('catalogo')} />
        ) : aba === 'pagar' ? (
          <PagamentoScreen />
        ) : (
          <ConfiguracaoScreen
            aoAbrirTreino={() => trocarAba('treino')}
            aoAbrirCatalogo={() => setExtra('catalogo')}
            aoAbrirEvolucao={() => setExtra('evolucao')}
            aoAbrirPagamento={() => trocarAba('pagar')}
            aoAbrirMeusDados={() => setExtra('meusdados')}
            aoAbrirAvisos={() => setExtra('avisos')}
            aoAbrirConquistas={() => setExtra('conquistas')}
            aoAbrirConferencia={() => setExtra('conferencia')}
          />
        )}
      </Animated.View>

      <Modal
        visible={perfilAberto}
        transparent
        animationType="fade"
        onRequestClose={() => setPerfilAberto(false)}
      >
        <Pressable
          style={styles.perfilFundo}
          onPress={() => setPerfilAberto(false)}
          accessibilityLabel="Fechar perfil"
        >
          <Pressable style={styles.perfilCaixa} onPress={() => null}>
            <Card destaque style={styles.perfilCard}>
              <View style={styles.perfilBrilho} />
              <Pressable
                style={styles.perfilFechar}
                onPress={() => setPerfilAberto(false)}
                accessibilityLabel="Fechar"
              >
                <Text style={styles.perfilFecharTexto}>✕</Text>
              </Pressable>
              <Avatar nome={aluno.nome} tamanho={76} fotoUrl={aluno.foto_url ?? resumo?.fotoUrl} />
              <Text style={styles.perfilNome}>{aluno.nome}</Text>
              <Text style={styles.perfilAcademia}>
                {aluno.academia_nome || 'WayGym'}
              </Text>
              <View style={styles.perfilSelos}>
                {ehAdmin ? <Selo texto="Administração" tom="amarelo" /> : null}
                {ehInstrutor ? <Selo texto="Instrutor" tom="amarelo" /> : null}
                {!ehInstrutor && !ehAdmin && resumo?.status ? (
                  <Selo texto={resumo.status} tom="neutro" />
                ) : null}
                {!ehInstrutor && !ehAdmin && resumo?.planoNome ? (
                  <Selo
                    texto={`Plano ${resumo.planoNome}${resumo.planoValor ? ` · R$ ${resumo.planoValor.replace(/^R\$\s*/, '')}` : ''}`}
                    tom="amarelo"
                  />
                ) : null}
              </View>
              {!ehInstrutor && !ehAdmin && resumo?.instrutor ? (
                <Text style={styles.perfilAcademia}>
                  Instrutor: {resumo.instrutor}
                </Text>
              ) : null}
              <Botao
                texto="Meus dados"
                aoTocar={() => {
                  setPerfilAberto(false);
                  setExtra('meusdados');
                }}
              />
            </Card>
          </Pressable>
        </Pressable>
      </Modal>

      <View style={styles.barraCaixa}>
        <View
          style={styles.barraAbas}
          onLayout={(e) => setLarguraBarra(e.nativeEvent.layout.width)}
        >
          {larguraAba > 0 && extra === null ? (
            <Animated.View
              style={[
                styles.indicador,
                {
                  width: larguraAba - 12,
                  transform: [
                    {
                      translateX: indicador.interpolate({
                        inputRange: ABAS.map((_, i) => i),
                        outputRange: ABAS.map((_, i) => i * larguraAba + 6),
                      }),
                    },
                  ],
                },
              ]}
            />
          ) : null}
          {ABAS.map((item) => {
            const ativa = aba === item.id && extra === null;
            return (
              <Pressable
                key={item.id}
                style={styles.aba}
                onPress={() => trocarAba(item.id)}
                accessibilityRole="tab"
                accessibilityState={{ selected: ativa }}
                accessibilityLabel={item.rotulo}
              >
                <Text style={[styles.abaIcone, ativa && styles.abaAtiva]}>
                  {item.icone}
                </Text>
                <Text style={[styles.abaRotulo, ativa && styles.abaAtiva]}>
                  {item.rotulo}
                </Text>
              </Pressable>
            );
          })}
        </View>
      </View>
    </View>
  );
}

// Splash nativa grafite (app.json) segurada ate a abertura
// animada montar: sem tela branca e sem salto entre as duas.
// require com tipo proprio: no SDK 58 o .d.ts web do pacote
// vem vazio e o tsc nao enxerga as funcoes nativas.
const SplashScreen = require('expo-splash-screen') as {
  preventAutoHideAsync: () => Promise<boolean | undefined>;
  hideAsync: () => Promise<void>;
  setOptions: (opcoes: { fade?: boolean; duration?: number }) => void;
};
SplashScreen.setOptions({ fade: true, duration: 300 });
void SplashScreen.preventAutoHideAsync().catch(() => null);

export default function App() {
  const [fontePronta] = useFonts({ Inter_400Regular, Inter_700Bold, Inter_900Black });
  useEffect(() => {
    if (!fontePronta) return;
    void SplashScreen.hideAsync().catch(() => null);
  }, [fontePronta]);
  if (!fontePronta) return <SafeAreaView style={styles.fundo} />;
  return (
    <AuthProvider>
      <SafeAreaView style={styles.fundo}>
        <StatusBar style="light" />
        <Conteudo />
        <AvisoAtualizacao />
      </SafeAreaView>
    </AuthProvider>
  );
}

const styles = StyleSheet.create({
  fundo: { flex: 1, backgroundColor: colors.bg },
  area: { flex: 1 },
  sobreposicaoAbertura: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    zIndex: 60,
    elevation: 60,
  },
  faixaAviso: {
    position: 'absolute',
    top: 92 + (Platform.OS === 'android' ? (BarraStatus.currentHeight ?? 0) : 0),
    left: spacing.md,
    right: spacing.md,
    zIndex: 20,
    backgroundColor: colors.surfaceViva,
    borderColor: colors.accentEscuro,
    borderWidth: 1,
    borderRadius: radius.lg,
    ...sombra,
  },
  faixaToque: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.md,
  },
  faixaIcone: { fontSize: 22 },
  faixaTextoCaixa: { flex: 1, gap: 1 },
  faixaRotulo: {
    color: colors.accent,
    fontSize: 11,
    fontWeight: '900',
    letterSpacing: 1,
    textTransform: 'uppercase',
  },
  faixaTexto: { color: colors.text, fontWeight: '700', fontSize: 15 },
  faixaAbrir: { color: colors.accent, fontWeight: '900' },
  cabecalho: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    // Abaixo da barra de status do aparelho: o SafeAreaView do
    // React Native nao da inset no Android, entao soma a altura
    // real da barra (hora/notificacoes/bateria) no topo.
    paddingTop:
      spacing.sm +
      (Platform.OS === 'android' ? (BarraStatus.currentHeight ?? 24) : 0),
    paddingBottom: spacing.xs,
    backgroundColor: colors.bg,
    zIndex: 15,
  },
  cabecalhoPerfil: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  cabecalhoTexto: { flex: 1, gap: 1 },
  cabecalhoSaudacao: {
    color: colors.text,
    fontSize: 19,
    fontWeight: '900',
    letterSpacing: -0.3,
  },
  cabecalhoAcademia: { color: colors.muted, fontSize: 13, fontWeight: '700' },
  sino: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sinoAtivo: { backgroundColor: colors.accent, borderColor: colors.accent },
  sinoIcone: { fontSize: 21 },
  voltarFlutuante: {
    position: 'absolute',
    top: spacing.sm,
    right: spacing.md,
    zIndex: 10,
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  voltarTexto: { color: colors.text, fontSize: 30, fontWeight: '300', lineHeight: 32 },
  barraCaixa: {
    position: 'absolute',
    left: spacing.md,
    right: spacing.md,
    bottom: spacing.md,
  },
  barraAbas: {
    flexDirection: 'row',
    backgroundColor: 'rgba(23,23,28,0.96)',
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 30,
    paddingVertical: 7,
    ...sombra,
  },
  indicador: {
    position: 'absolute',
    top: 7,
    bottom: 7,
    left: 0,
    borderRadius: 23,
    backgroundColor: colors.accent,
    ...glowAmarelo,
  },
  aba: {
    flex: 1,
    alignItems: 'center',
    gap: 1,
    minHeight: 52,
    justifyContent: 'center',
    zIndex: 1,
  },
  abaIcone: { color: colors.muted, fontSize: 20, textAlign: 'center' },
  abaRotulo: { color: colors.muted, fontSize: 11, fontWeight: '700' },
  abaAtiva: { color: colors.onAccent },
  badge: {
    position: 'absolute',
    right: -15,
    top: -5,
    backgroundColor: colors.danger,
    borderRadius: 999,
    minWidth: 18,
    height: 18,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 4,
    borderWidth: 2,
    borderColor: colors.surface,
  },
  badgeTexto: { color: '#FFFFFF', fontSize: 10, fontWeight: '900' },
  perfilFundo: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.72)',
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.lg,
  },
  perfilCaixa: { width: '100%', maxWidth: 420 },
  perfilCard: {
    alignItems: 'center',
    overflow: 'hidden',
    paddingVertical: spacing.lg,
  },
  perfilBrilho: {
    position: 'absolute',
    left: -70,
    top: -90,
    width: 220,
    height: 220,
    borderRadius: 110,
    backgroundColor: colors.accent,
    opacity: 0.1,
  },
  perfilFechar: {
    position: 'absolute',
    top: spacing.sm,
    right: spacing.sm,
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 2,
  },
  perfilFecharTexto: { color: colors.text, fontSize: 16, fontWeight: '900' },
  perfilNome: {
    color: colors.text,
    fontSize: 25,
    fontWeight: '900',
    textAlign: 'center',
  },
  perfilAcademia: { color: colors.muted, fontSize: 14, textAlign: 'center' },
  perfilSelos: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  bloqueio: {
    flex: 1,
    backgroundColor: colors.bg,
    justifyContent: 'center',
    padding: spacing.lg,
    gap: spacing.md,
  },
  bloqueioTitulo: {
    color: colors.text,
    fontSize: 30,
    fontWeight: '900',
    marginTop: spacing.md,
  },
  bloqueioTexto: { color: colors.muted, fontSize: 16, lineHeight: 22 },
});
