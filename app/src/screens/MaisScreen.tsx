import React, { useCallback, useEffect, useState } from 'react';
import { Alert, StyleSheet, Switch, Text } from 'react-native';
import * as LocalAuthentication from 'expo-local-authentication';
import * as SecureStore from 'expo-secure-store';
import { api, CHAVE_BIOMETRIA } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Botao, Card, EstadoErro, Tela, styles as ui, useDados } from '../components/ui';
import { colors } from '../theme';

export default function MaisScreen({ aoAbrirCatalogo }: { aoAbrirCatalogo: () => void }) {
  const { aluno, sair } = useAuth();
  const buscar = useCallback(() => api.eu(), []);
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

  return (
    <Tela
      titulo="Mais"
      subtitulo="Seu perfil e configurações"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Card>
        <Text style={styles.nome}>{dados?.aluno.nome ?? aluno?.nome ?? 'Aluno'}</Text>
        <Text style={ui.muted}>{dados?.aluno.academia_nome ?? aluno?.academia_nome ?? ''}</Text>
        {dados?.aluno.nome_instrutor ? (
          <Text style={ui.muted}>Instrutor: {dados.aluno.nome_instrutor}</Text>
        ) : null}
        {dados?.aluno.status ? <Text style={ui.muted}>Situação: {dados.aluno.status}</Text> : null}
        {dados?.plano.nome ? (
          <Text style={ui.muted}>
            Plano {dados.plano.nome}
            {dados.plano.valor_fmt ? ` · ${dados.plano.valor_fmt}` : ''}
          </Text>
        ) : null}
      </Card>
      {erro ? <EstadoErro mensagem={erro} aoTentar={() => void recarregar()} /> : null}

      <Botao texto="Catálogo de exercícios" aoTocar={aoAbrirCatalogo} variante="secundario" />

      <Card>
        <Text style={styles.cardTitulo}>Desbloqueio por biometria</Text>
        <Text style={ui.muted}>
          {biometriaDisponivel
            ? 'Ao abrir o app, pede sua digital/rosto antes de mostrar seus dados. Sua senha nunca fica salva no aparelho.'
            : 'Este aparelho não tem biometria cadastrada, então o desbloqueio fica indisponível.'}
        </Text>
        <Switch
          value={biometria}
          disabled={!biometriaDisponivel}
          onValueChange={(valor) => void alternarBiometria(valor)}
          trackColor={{ true: colors.accent, false: colors.surfaceAlt }}
          thumbColor={colors.text}
        />
      </Card>

      <Botao
        texto="Sair da conta"
        variante="perigo"
        carregando={saindo}
        aoTocar={() =>
          Alert.alert('Sair da conta?', 'Você precisará entrar de novo com usuário e senha.', [
            { text: 'Cancelar', style: 'cancel' },
            { text: 'Sair', style: 'destructive', onPress: () => void aoSair() },
          ])
        }
      />
      <Text style={styles.rodape}>WayGym · Gestão Way</Text>
    </Tela>
  );
}

const styles = StyleSheet.create({
  nome: { color: colors.text, fontSize: 22, fontWeight: '800' },
  cardTitulo: { color: colors.text, fontSize: 17, fontWeight: '800' },
  rodape: { color: colors.muted, fontSize: 12, textAlign: 'center' },
});
