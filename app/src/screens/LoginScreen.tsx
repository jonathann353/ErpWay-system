import React, { useState } from 'react';
import { KeyboardAvoidingView, Platform, StyleSheet, Text, TextInput, View } from 'react-native';
import { useAuth } from '../auth/AuthContext';
import { API_URL, EM_DESENVOLVIMENTO } from '../api/client';
import { Botao } from '../components/ui';
import { colors, radius, spacing } from '../theme';

export function LogoW({ tamanho = 76 }: { tamanho?: number }) {
  return (
    <View
      style={[
        styles.logo,
        { width: tamanho, height: tamanho, borderRadius: tamanho * 0.28 },
      ]}
    >
      <Text style={[styles.logoTexto, { fontSize: tamanho * 0.55 }]}>W</Text>
    </View>
  );
}

export default function LoginScreen() {
  const { entrar } = useAuth();
  const [usuario, setUsuario] = useState('');
  const [senha, setSenha] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const [entrando, setEntrando] = useState(false);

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
      setErro(e instanceof Error ? e.message : 'Não foi possível entrar. Tente de novo.');
    } finally {
      setEntrando(false);
    }
  }

  return (
    <KeyboardAvoidingView
      style={styles.tela}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <View style={styles.conteudo}>
        <LogoW />
        <Text style={styles.nome}>WayGym</Text>
        <Text style={styles.subtitulo}>Seu treino, sua evolução, seu pagamento — num lugar só.</Text>

        <View style={styles.formulario}>
          <Text style={styles.rotulo}>Usuário</Text>
          <TextInput
            style={[styles.campo, erro ? styles.campoErro : null]}
            value={usuario}
            onChangeText={setUsuario}
            autoCapitalize="none"
            autoCorrect={false}
            autoComplete="username"
            placeholder="Seu usuário da academia"
            placeholderTextColor={colors.muted}
            returnKeyType="next"
          />
          <Text style={styles.rotulo}>Senha</Text>
          <TextInput
            style={[styles.campo, erro ? styles.campoErro : null]}
            value={senha}
            onChangeText={setSenha}
            secureTextEntry
            autoCapitalize="none"
            autoComplete="password"
            placeholder="Sua senha"
            placeholderTextColor={colors.muted}
            returnKeyType="done"
            onSubmitEditing={() => void aoEntrar()}
          />
          {erro ? <Text style={styles.erro}>{erro}</Text> : null}
          <Botao texto="Entrar" aoTocar={() => void aoEntrar()} carregando={entrando} />
          <Text style={styles.ajuda}>
            Esqueceu a senha? Fale com a recepção da sua academia para redefinir.
          </Text>
          {EM_DESENVOLVIMENTO ? <Text style={styles.ajuda}>Servidor: {API_URL}</Text> : null}
        </View>
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  tela: { flex: 1, backgroundColor: colors.bg },
  conteudo: {
    flex: 1,
    justifyContent: 'center',
    padding: spacing.lg,
    gap: spacing.sm,
  },
  logo: {
    backgroundColor: colors.accent,
    alignItems: 'center',
    justifyContent: 'center',
    alignSelf: 'flex-start',
  },
  logoTexto: { color: colors.onAccent, fontWeight: '900' },
  nome: { color: colors.text, fontSize: 40, fontWeight: '900', marginTop: spacing.sm },
  subtitulo: { color: colors.muted, fontSize: 16, lineHeight: 22 },
  formulario: { marginTop: spacing.lg, gap: spacing.sm },
  rotulo: { color: colors.text, fontSize: 14, fontWeight: '700' },
  campo: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    color: colors.text,
    fontSize: 16,
    minHeight: 54,
    paddingHorizontal: spacing.md,
  },
  campoErro: { borderColor: colors.danger },
  erro: { color: colors.danger, fontSize: 15, fontWeight: '600' },
  ajuda: { color: colors.muted, fontSize: 13, textAlign: 'center', marginTop: spacing.xs },
});
