import React, { useEffect, useState } from 'react';
import { Pressable, SafeAreaView, StyleSheet, Text, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { api } from './src/api/client';
import { AuthProvider, useAuth } from './src/auth/AuthContext';
import { Botao, Carregando } from './src/components/ui';
import AvisosScreen from './src/screens/AvisosScreen';
import CatalogoScreen from './src/screens/CatalogoScreen';
import EvolucaoScreen from './src/screens/EvolucaoScreen';
import HomeScreen from './src/screens/HomeScreen';
import LoginScreen, { LogoW } from './src/screens/LoginScreen';
import MaisScreen from './src/screens/MaisScreen';
import PagamentoScreen from './src/screens/PagamentoScreen';
import TreinoScreen from './src/screens/TreinoScreen';
import { colors, spacing } from './src/theme';

type Aba = 'inicio' | 'treino' | 'evolucao' | 'pagamento' | 'avisos' | 'mais';

const ABAS: { id: Aba; rotulo: string; icone: string }[] = [
  { id: 'inicio', rotulo: 'Início', icone: '⌂' },
  { id: 'treino', rotulo: 'Treino', icone: '🏋' },
  { id: 'evolucao', rotulo: 'Evolução', icone: '↗' },
  { id: 'pagamento', rotulo: 'Pagamento', icone: '◉' },
  { id: 'avisos', rotulo: 'Avisos', icone: '🔔' },
  { id: 'mais', rotulo: 'Mais', icone: '•••' },
];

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
      <LogoW />
      <Text style={styles.bloqueioTitulo}>Olá, {aluno?.nome.split(' ')[0] ?? 'aluno'}</Text>
      <Text style={styles.bloqueioTexto}>
        Use sua biometria para desbloquear o WayGym.
      </Text>
      <Botao texto="Desbloquear" aoTocar={() => void tentar()} carregando={tentando} />
      <Botao texto="Sair da conta" aoTocar={() => void sair()} variante="secundario" />
    </View>
  );
}

function Conteudo() {
  const { aluno, restaurando, bloqueado } = useAuth();
  const [aba, setAba] = useState<Aba>('inicio');
  const [catalogoAberto, setCatalogoAberto] = useState(false);
  const [naoLidas, setNaoLidas] = useState(0);

  useEffect(() => {
    if (!aluno || bloqueado) return;
    api
      .notificacoes()
      .then((r) => setNaoLidas(r.nao_lidas))
      .catch(() => undefined);
  }, [aluno, bloqueado, aba]);

  if (restaurando) {
    return (
      <View style={styles.fundo}>
        <Carregando texto="Abrindo o WayGym…" />
      </View>
    );
  }
  if (!aluno) return <LoginScreen />;
  if (bloqueado) return <TelaBloqueio />;

  return (
    <View style={styles.fundo}>
      <View style={styles.area}>
        {catalogoAberto ? (
          <CatalogoScreen aoVoltar={() => setCatalogoAberto(false)} />
        ) : aba === 'inicio' ? (
          <HomeScreen
            aoAbrirTreino={() => setAba('treino')}
            aoAbrirPagamento={() => setAba('pagamento')}
          />
        ) : aba === 'treino' ? (
          <TreinoScreen aoAbrirCatalogo={() => setCatalogoAberto(true)} />
        ) : aba === 'evolucao' ? (
          <EvolucaoScreen />
        ) : aba === 'pagamento' ? (
          <PagamentoScreen />
        ) : aba === 'avisos' ? (
          <AvisosScreen aoMudarNaoLidas={setNaoLidas} />
        ) : (
          <MaisScreen aoAbrirCatalogo={() => setCatalogoAberto(true)} />
        )}
      </View>
      <View style={styles.barraAbas}>
        {ABAS.map((item) => {
          const ativa = aba === item.id && !catalogoAberto;
          return (
            <Pressable
              key={item.id}
              style={styles.aba}
              onPress={() => {
                setCatalogoAberto(false);
                setAba(item.id);
              }}
            >
              <View>
                <Text style={[styles.abaIcone, ativa && styles.abaAtiva]}>{item.icone}</Text>
                {item.id === 'avisos' && naoLidas > 0 ? (
                  <View style={styles.badge}>
                    <Text style={styles.badgeTexto}>{naoLidas > 9 ? '9+' : naoLidas}</Text>
                  </View>
                ) : null}
              </View>
              <Text style={[styles.abaRotulo, ativa && styles.abaAtiva]}>{item.rotulo}</Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <SafeAreaView style={styles.fundo}>
        <StatusBar style="light" />
        <Conteudo />
      </SafeAreaView>
    </AuthProvider>
  );
}

const styles = StyleSheet.create({
  fundo: { flex: 1, backgroundColor: colors.bg },
  area: { flex: 1 },
  barraAbas: {
    flexDirection: 'row',
    backgroundColor: colors.surface,
    borderTopColor: colors.border,
    borderTopWidth: 1,
    paddingTop: spacing.xs,
    paddingBottom: spacing.sm,
  },
  aba: { flex: 1, alignItems: 'center', gap: 2, minHeight: 52, justifyContent: 'center' },
  abaIcone: { color: colors.muted, fontSize: 20, textAlign: 'center' },
  abaRotulo: { color: colors.muted, fontSize: 11, fontWeight: '600' },
  abaAtiva: { color: colors.accent },
  badge: {
    position: 'absolute',
    right: -14,
    top: -4,
    backgroundColor: colors.danger,
    borderRadius: 999,
    minWidth: 18,
    height: 18,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 4,
  },
  badgeTexto: { color: '#FFFFFF', fontSize: 10, fontWeight: '800' },
  bloqueio: {
    flex: 1,
    backgroundColor: colors.bg,
    justifyContent: 'center',
    padding: spacing.lg,
    gap: spacing.md,
  },
  bloqueioTitulo: { color: colors.text, fontSize: 28, fontWeight: '800' },
  bloqueioTexto: { color: colors.muted, fontSize: 16 },
});
