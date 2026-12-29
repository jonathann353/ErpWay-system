import React, { useEffect, useRef, useState } from 'react';
import {
  Keyboard,
  KeyboardAvoidingView,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useAuth } from '../auth/AuthContext';
import { API_URL, EM_DESENVOLVIMENTO } from '../api/client';
import { Botao, Entrada } from '../components/ui';
import BrilhoRadial from '../components/BrilhoRadial';
import { colors, glowAmarelo, radius, spacing } from '../theme';

export function LogoW({ tamanho = 84 }: { tamanho?: number }) {
  // Mesma logo da animacao web (.anim-logo): caixa grafite com
  // borda amarela translucida, W amarelo e sombra amarela.
  return (
    <View
      style={[
        styles.logo,
        { width: tamanho, height: tamanho, borderRadius: tamanho * 0.27 },
      ]}
    >
      <Text style={[styles.logoTexto, { fontSize: tamanho * 0.5 }]}>W</Text>
    </View>
  );
}

export default function LoginScreen() {
  const { entrar } = useAuth();
  const [usuario, setUsuario] = useState('');
  const [senha, setSenha] = useState('');
  const [mostrarSenha, setMostrarSenha] = useState(false);
  const [foco, setFoco] = useState<'usuario' | 'senha' | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [entrando, setEntrando] = useState(false);
  const senhaRef = useRef<{ focus: () => void } | null>(null);
  const rolagemRef = useRef<{ scrollToEnd: (opcoes?: { animated?: boolean }) => void } | null>(null);
  const [tecladoAberto, setTecladoAberto] = useState(false);

  // Com o teclado aberto o cabecalho compacta e a tela rola ate
  // o fim: usuario, senha e botao Entrar acima do teclado.
  useEffect(() => {
    const abrir = Keyboard.addListener('keyboardDidShow', () => {
      setTecladoAberto(true);
      rolagemRef.current?.scrollToEnd({ animated: true });
    });
    const fechar = Keyboard.addListener('keyboardDidHide', () =>
      setTecladoAberto(false),
    );
    return () => { abrir.remove(); fechar.remove(); };
  }, []);

  async function aoEntrar() {
    if (!usuario.trim() || !senha) {
      setErro('Preencha usuário e senha.');
      return;
    }
    setErro(null);
    setEntrando(true);
    try {
      await entrar(usuario, senha);
      setSenha('');
    } catch (e) {
      setErro(
        e instanceof Error ? e.message : 'Não foi possível entrar. Tente de novo.',
      );
    } finally {
      setEntrando(false);
    }
  }

  return (
    <KeyboardAvoidingView
      style={styles.tela}
      behavior="padding"
    >
      <BrilhoRadial esquerda={88} topo={8} largura={520} altura={380} />
      <BrilhoRadial esquerda={12} topo={88} largura={460} altura={340} intensidade={0.06} />
      <ScrollView
        ref={(instancia) => { rolagemRef.current = instancia; }}
        contentContainerStyle={[
          styles.conteudo,
          tecladoAberto && styles.conteudoTeclado,
        ]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        <Entrada>
          <LogoW tamanho={tecladoAberto ? 48 : 84} />
          <Text style={[styles.nome, tecladoAberto && styles.nomeTeclado]}>
            WayGym
          </Text>
          {tecladoAberto ? null : (
            <Text style={styles.subtitulo}>
              Seu treino, sua evolução, seu pagamento — num lugar só.
            </Text>
          )}
        </Entrada>

        <Entrada atraso={130}>
          <View style={styles.formulario}>
            <Text style={styles.rotulo}>Usuário</Text>
            <View
              style={[
                styles.campoCaixa,
                foco === 'usuario' && styles.campoFoco,
                erro ? styles.campoErro : null,
              ]}
            >
              <Text style={styles.campoIcone}>◎</Text>
              <TextInput
                style={styles.campo}
                value={usuario}
                onChangeText={setUsuario}
                onFocus={() => setFoco('usuario')}
                onBlur={() => setFoco(null)}
                autoCapitalize="none"
                autoCorrect={false}
                autoComplete="username"
                placeholder="Seu usuário da academia"
                placeholderTextColor={colors.mutedFraco}
                returnKeyType="next"
                onSubmitEditing={() => senhaRef.current?.focus()}
              />
            </View>

            <Text style={styles.rotulo}>Senha</Text>
            <View
              style={[
                styles.campoCaixa,
                foco === 'senha' && styles.campoFoco,
                erro ? styles.campoErro : null,
              ]}
            >
              <Text style={styles.campoIcone}>⬢</Text>
              <TextInput
                ref={(instancia) => { senhaRef.current = instancia; }}
                style={styles.campo}
                value={senha}
                onChangeText={setSenha}
                onFocus={() => {
                  setFoco('senha');
                  rolagemRef.current?.scrollToEnd({ animated: true });
                }}
                onBlur={() => setFoco(null)}
                secureTextEntry={!mostrarSenha}
                autoCapitalize="none"
                autoComplete="password"
                placeholder="Sua senha"
                placeholderTextColor={colors.mutedFraco}
                returnKeyType="done"
                onSubmitEditing={() => void aoEntrar()}
              />
              <Pressable
                onPress={() => setMostrarSenha((m) => !m)}
                hitSlop={10}
                accessibilityLabel={mostrarSenha ? 'Ocultar senha' : 'Mostrar senha'}
              >
                <Text style={styles.olho}>{mostrarSenha ? '◉' : '◎'}</Text>
              </Pressable>
            </View>

            {erro ? (
              <View style={styles.erroCaixa}>
                <Text style={styles.erro}>⚠ {erro}</Text>
              </View>
            ) : null}
            <Botao
              texto="Entrar  ›"
              aoTocar={() => void aoEntrar()}
              carregando={entrando}
            />
            <Text style={styles.ajuda}>
              Esqueceu a senha? Fale com a recepção da sua academia para
              redefinir.
            </Text>
            {EM_DESENVOLVIMENTO ? (
              <Text style={styles.ajuda}>Servidor: {API_URL}</Text>
            ) : null}
          </View>
        </Entrada>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  tela: { flex: 1, backgroundColor: colors.bg },
  conteudo: {
    flexGrow: 1,
    justifyContent: 'center',
    padding: spacing.lg,
    gap: spacing.md,
  },
  conteudoTeclado: { justifyContent: 'flex-start', paddingTop: spacing.md },
  nomeTeclado: { fontSize: 30, marginTop: spacing.sm },
  logo: {
    backgroundColor: '#101012',
    borderWidth: 1,
    borderColor: 'rgba(255,208,0,0.45)',
    alignItems: 'center',
    justifyContent: 'center',
    ...glowAmarelo,
  },
  logoTexto: { color: '#FFD000', fontWeight: '900' },
  nome: {
    color: colors.text,
    fontSize: 46,
    fontWeight: '900',
    letterSpacing: -1,
    marginTop: spacing.lg,
  },
  subtitulo: { color: colors.muted, fontSize: 16, lineHeight: 23, maxWidth: 320 },
  formulario: { marginTop: spacing.lg, gap: spacing.sm },
  rotulo: { color: colors.text, fontSize: 14, fontWeight: '800', marginTop: spacing.xs },
  campoCaixa: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    minHeight: 58,
    paddingHorizontal: spacing.md,
  },
  campoFoco: { borderColor: colors.accent },
  campoErro: { borderColor: colors.danger },
  campoIcone: { color: colors.accent, fontSize: 17, fontWeight: '900' },
  campo: { flex: 1, color: colors.text, fontSize: 16, minHeight: 56 },
  olho: { color: colors.muted, fontSize: 19 },
  erroCaixa: {
    backgroundColor: 'rgba(255,82,82,0.12)',
    borderColor: colors.danger,
    borderWidth: 1,
    borderRadius: radius.md,
    padding: spacing.sm,
  },
  erro: { color: colors.danger, fontSize: 15, fontWeight: '700' },
  ajuda: {
    color: colors.mutedFraco,
    fontSize: 13,
    textAlign: 'center',
    marginTop: spacing.xs,
    lineHeight: 18,
  },
});
