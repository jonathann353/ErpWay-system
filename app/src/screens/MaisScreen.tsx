import React, { useCallback, useEffect, useState } from 'react';
import { Alert, StyleSheet, Switch, Text, View } from 'react-native';
import * as LocalAuthentication from 'expo-local-authentication';
import * as SecureStore from 'expo-secure-store';
import { api, CHAVE_BIOMETRIA } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import {
  Avatar,
  Botao,
  Card,
  Entrada,
  EstadoErro,
  Pressionavel,
  Secao,
  Tela,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, spacing } from '../theme';

function LinhaMenu({
  icone,
  titulo,
  detalhe,
  aoTocar,
}: {
  icone: string;
  titulo: string;
  detalhe?: string;
  aoTocar?: () => void;
}) {
  return (
    <Pressionavel aoTocar={aoTocar}>
      <View style={styles.linhaMenu}>
        <View style={styles.linhaIcone}>
          <Text style={styles.linhaIconeTexto}>{icone}</Text>
        </View>
        <View style={styles.linhaTexto}>
          <Text style={styles.linhaTitulo}>{titulo}</Text>
          {detalhe ? <Text style={ui.muted}>{detalhe}</Text> : null}
        </View>
        <Text style={styles.seta}>›</Text>
      </View>
    </Pressionavel>
  );
}

export default function MaisScreen({
  aoAbrirCatalogo,
  aoAbrirEvolucao,
  aoAbrirPagamento,
}: {
  aoAbrirCatalogo: () => void;
  aoAbrirEvolucao: () => void;
  aoAbrirPagamento: () => void;
}) {
  const { aluno, sair } = useAuth();
  const buscar = useCallback((forcar: boolean) => api.eu(forcar), []);
  const { dados, erro, recarregar, atualizando } = useDados(buscar);
  const [biometria, setBiometria] = useState(false);
  const [biometriaDisponivel, setBiometriaDisponivel] = useState(false);
  const [saindo, setSaindo] = useState(false);

  useEffect(() => {
    (async () => {
      const [salva, temHardware, temCadastro] = await Promise.all([
        SecureStore.getItemAsync(CHAVE_BIOMETRIA),
        LocalAuthentication.hasHardwareAsync(),
        LocalAuthentication.isEnrolledAsync(),
      ]);
      setBiometria(salva === '1');
      setBiometriaDisponivel(temHardware && temCadastro);
    })();
  }, []);

  async function alternarBiometria(ativar: boolean) {
    if (ativar) {
      const resultado = await LocalAuthentication.authenticateAsync({
        promptMessage: 'Confirmar para ativar o desbloqueio por biometria',
        cancelLabel: 'Cancelar',
      });
      if (!resultado.success) return;
    }
    await SecureStore.setItemAsync(CHAVE_BIOMETRIA, ativar ? '1' : '0');
    setBiometria(ativar);
  }

  async function aoSair() {
    setSaindo(true);
    try {
      await sair();
    } finally {
      setSaindo(false);
    }
  }

  const nome = dados?.aluno.nome ?? aluno?.nome ?? 'Aluno';

  return (
    <Tela
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Entrada>
        <Card destaque style={styles.perfil}>
          <View style={styles.perfilBrilho} />
          <Avatar nome={nome} tamanho={72} />
          <Text style={styles.nome}>{nome}</Text>
          <Text style={ui.muted}>
            {dados?.aluno.academia_nome ?? aluno?.academia_nome ?? ''}
          </Text>
          <View style={styles.selos}>
            {dados?.aluno.status ? (
              <View style={styles.selo}>
                <Text style={styles.seloTexto}>{dados.aluno.status}</Text>
              </View>
            ) : null}
            {dados?.plano.nome ? (
              <View style={[styles.selo, styles.seloPlano]}>
                <Text style={[styles.seloTexto, styles.seloTextoPlano]}>
                  Plano {dados.plano.nome}
                  {dados.plano.valor_fmt ? ` · ${dados.plano.valor_fmt}` : ''}
                </Text>
              </View>
            ) : null}
          </View>
          {dados?.aluno.nome_instrutor ? (
            <Text style={ui.muted}>Instrutor: {dados.aluno.nome_instrutor}</Text>
          ) : null}
        </Card>
      </Entrada>

      {erro ? <EstadoErro mensagem={erro} aoTentar={() => void recarregar()} /> : null}

      <Entrada atraso={80}>
        <Secao titulo="Atalhos" />
        <Card style={styles.menu}>
          <LinhaMenu
            icone="▦"
            titulo="Catálogo de exercícios"
            detalhe="GIFs por grupo muscular"
            aoTocar={aoAbrirCatalogo}
          />
          <View style={styles.divisor} />
          <LinhaMenu
            icone="↗"
            titulo="Minha evolução"
            detalhe="Peso, IMC e avaliações"
            aoTocar={aoAbrirEvolucao}
          />
          <View style={styles.divisor} />
          <LinhaMenu
            icone="◆"
            titulo="Pagamento"
            detalhe="Mensalidade e Pix"
            aoTocar={aoAbrirPagamento}
          />
        </Card>
      </Entrada>

      <Entrada atraso={160}>
        <Secao titulo="Segurança" />
        <Card>
          <View style={styles.biometriaTopo}>
            <View style={styles.linhaIcone}>
              <Text style={styles.linhaIconeTexto}>◎</Text>
            </View>
            <View style={styles.linhaTexto}>
              <Text style={styles.linhaTitulo}>Desbloqueio por biometria</Text>
              <Text style={ui.muted}>
                {biometriaDisponivel
                  ? 'Ao abrir o app, pede sua digital/rosto antes de mostrar seus dados. Sua senha nunca fica salva no aparelho.'
                  : 'Este aparelho não tem biometria cadastrada, então o desbloqueio fica indisponível.'}
              </Text>
            </View>
            <Switch
              value={biometria}
              disabled={!biometriaDisponivel}
              onValueChange={(valor) => void alternarBiometria(valor)}
              trackColor={{ true: colors.accent, false: colors.surfaceAlt }}
              thumbColor={colors.text}
            />
          </View>
        </Card>
      </Entrada>

      <Entrada atraso={240}>
        <Botao
          texto="Sair da conta"
          variante="perigo"
          carregando={saindo}
          aoTocar={() =>
            Alert.alert(
              'Sair da conta?',
              'Você precisará entrar de novo com usuário e senha.',
              [
                { text: 'Cancelar', style: 'cancel' },
                {
                  text: 'Sair',
                  style: 'destructive',
                  onPress: () => void aoSair(),
                },
              ],
            )
          }
        />
        <Text style={styles.rodape}>WayGym · Gestão Way</Text>
      </Entrada>
    </Tela>
  );
}

const styles = StyleSheet.create({
  perfil: { alignItems: 'center', overflow: 'hidden', paddingVertical: spacing.lg },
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
  nome: { color: colors.text, fontSize: 25, fontWeight: '900', textAlign: 'center' },
  selos: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  selo: {
    backgroundColor: colors.surfaceAlt,
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 6,
  },
  seloPlano: { backgroundColor: colors.accent },
  seloTexto: { color: colors.text, fontWeight: '800', fontSize: 13 },
  seloTextoPlano: { color: colors.onAccent },
  menu: { paddingVertical: spacing.xs },
  linhaMenu: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    paddingVertical: spacing.sm,
    minHeight: 64,
  },
  linhaIcone: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
  },
  linhaIconeTexto: { color: colors.accent, fontSize: 20, fontWeight: '900' },
  linhaTexto: { flex: 1, gap: 2 },
  linhaTitulo: { color: colors.text, fontSize: 16, fontWeight: '800' },
  seta: { color: colors.mutedFraco, fontSize: 28, fontWeight: '300' },
  divisor: { height: 1, backgroundColor: colors.border, marginLeft: 64 },
  biometriaTopo: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  rodape: { color: colors.mutedFraco, fontSize: 12, textAlign: 'center' },
});
