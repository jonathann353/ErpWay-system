import React, { useCallback, useEffect, useState } from 'react';
import { StyleSheet, Switch, Text, View } from 'react-native';
import * as LocalAuthentication from 'expo-local-authentication';
import * as SecureStore from 'expo-secure-store';
import Constants from 'expo-constants';
import { api, CHAVE_BIOMETRIA } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import {
  Avatar,
  Botao,
  Card,
  Dialogo,
  type DialogoDados,
  Entrada,
  EstadoErro,
  Pressionavel,
  Secao,
  Tela,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, spacing } from '../theme';
import { comReais } from './HomeScreen';
import { estadoPush, registrarPush } from '../lib/push';

function LinhaMenu({
  icone,
  titulo,
  detalhe,
  selo,
  aoTocar,
}: {
  icone: string;
  titulo: string;
  detalhe?: string;
  selo?: string;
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
        {selo ? (
          <View style={styles.seloMenu}>
            <Text style={styles.seloMenuTexto}>{selo}</Text>
          </View>
        ) : null}
        <Text style={styles.seta}>›</Text>
      </View>
    </Pressionavel>
  );
}

/**
 * Configuracao (a antiga tela "Mais"): preferencias e conta.
 * Evolucao corporal, conquistas e perfil sairam daqui: evolucao
 * tem tela propria, conquistas abrem pelo trofeu do cabecalho
 * e o perfil abre pela foto, com Meus dados completo.
 */
export default function ConfiguracaoScreen({
  aoAbrirTreino,
  aoAbrirCatalogo,
  aoAbrirEvolucao,
  aoAbrirPagamento,
  aoAbrirMeusDados,
  aoAbrirAvisos,
  aoAbrirConquistas,
  aoAbrirConferencia,
}: {
  aoAbrirTreino: () => void;
  aoAbrirCatalogo: () => void;
  aoAbrirEvolucao: () => void;
  aoAbrirPagamento: () => void;
  aoAbrirMeusDados: () => void;
  aoAbrirAvisos: () => void;
  aoAbrirConquistas: () => void;
  aoAbrirConferencia: () => void;
}) {
  const { aluno, sair } = useAuth();
  const buscar = useCallback(async (forcar: boolean) => {
    const inicio = await api.inicio(forcar);
    return {
      eu: inicio.eu,
      pagamentos: inicio.pagamentos,
      notificacoes: inicio.notificacoes,
    };
  }, []);
  const { dados, erro, recarregar, atualizando } = useDados(buscar);
  const [biometria, setBiometria] = useState(false);
  const [biometriaDisponivel, setBiometriaDisponivel] = useState(false);
  const [saindo, setSaindo] = useState(false);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const [push, setPush] = useState(estadoPush());
  const [verificandoPush, setVerificandoPush] = useState(false);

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

  const eu = dados?.eu;
  const nome = eu?.aluno.nome ?? aluno?.nome ?? 'Aluno';
  const naoLidas = dados?.notificacoes?.nao_lidas ?? 0;

  return (
    <>
      <Tela
        titulo="Configuração"
        subtitulo="Preferências e conta"
        atualizando={atualizando}
        aoAtualizar={() => void recarregar(true)}
      >
        <Entrada>
          <Pressionavel aoTocar={aoAbrirMeusDados}>
            <Card destaque style={styles.perfilLinha}>
              <Avatar nome={nome} tamanho={56} fotoUrl={eu?.aluno.foto_url} />
              <View style={styles.linhaTexto}>
                <Text style={styles.nome}>{nome}</Text>
                <Text style={ui.muted}>
                  {[
                    eu?.aluno.academia_nome ?? aluno?.academia_nome,
                    eu?.plano.nome
                      ? `Plano ${eu.plano.nome}${eu.plano.valor_fmt ? ` · ${comReais(eu.plano.valor_fmt)}` : ''}`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </Text>
                <Text style={styles.verDados}>Meus dados ›</Text>
              </View>
            </Card>
          </Pressionavel>
        </Entrada>

        {erro ? (
          <EstadoErro mensagem={erro} aoTentar={() => void recarregar()} />
        ) : null}

        <Entrada atraso={70}>
          <Secao titulo="Conta" />
          <Card style={styles.menu}>
            <LinhaMenu
              icone="◎"
              titulo="Meus dados"
              detalhe="Meu cadastro completo"
              aoTocar={aoAbrirMeusDados}
            />
            <View style={styles.divisor} />
            <LinhaMenu
              icone="◆"
              titulo="Pagamentos"
              detalhe={
                dados?.pagamentos?.pix_pendente
                  ? 'Pix pendente esperando você'
                  : 'Mensalidade, Pix, cartão e boleto'
              }
              selo={dados?.pagamentos?.pix_pendente ? 'Pix pendente' : undefined}
              aoTocar={aoAbrirPagamento}
            />
            <View style={styles.divisor} />
            <LinhaMenu
              icone="✓"
              titulo="Conferência"
              detalhe="Pendências, exportar meus dados e exclusão"
              aoTocar={aoAbrirConferencia}
            />
            <View style={styles.divisor} />
            <LinhaMenu
              icone="🔔"
              titulo="Avisos"
              detalhe="Notificações da academia e do instrutor"
              selo={naoLidas > 0 ? `${naoLidas} novo(s)` : undefined}
              aoTocar={aoAbrirAvisos}
            />
          </Card>
        </Entrada>

        <Entrada atraso={140}>
          <Secao titulo="Meu treino" />
          <Card style={styles.menu}>
            <LinhaMenu
              icone="🏋"
              titulo="Treino do dia"
              detalhe="Exercícios, GIFs e progresso por dia"
              selo={
                eu?.kpis
                  ? `${Math.round(eu.kpis.progresso_percentual)}%`
                  : undefined
              }
              aoTocar={aoAbrirTreino}
            />
            <View style={styles.divisor} />
            <LinhaMenu
              icone="↗"
              titulo="Minha evolução"
              detalhe="Peso, IMC, meta e avaliações"
              aoTocar={aoAbrirEvolucao}
            />
            <View style={styles.divisor} />
            <LinhaMenu
              icone="🏆"
              titulo="Conquistas"
              detalhe="Marcos de treinos concluídos"
              aoTocar={aoAbrirConquistas}
            />
            <View style={styles.divisor} />
            <LinhaMenu
              icone="▦"
              titulo="Catálogo de exercícios"
              detalhe="GIFs por grupo muscular"
              aoTocar={aoAbrirCatalogo}
            />
          </Card>
        </Entrada>

        <Entrada atraso={210}>
          <Secao titulo="Segurança" />
          <Card>
            <View style={styles.biometriaTopo}>
              <View style={styles.linhaIcone}>
                <Text style={styles.linhaIconeTexto}>◎</Text>
              </View>
              <View style={styles.linhaTexto}>
                <Text style={styles.linhaTitulo}>
                  Desbloqueio por biometria
                </Text>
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

        <Entrada atraso={250}>
          <Secao titulo="Notificações" />
          <Card>
            <Text style={styles.linhaTitulo}>Notificações neste aparelho</Text>
            <Text style={ui.muted}>{push.detalhe}</Text>
            <Botao
              texto="Verificar notificações"
              variante="secundario"
              carregando={verificandoPush}
              aoTocar={() => {
                setVerificandoPush(true);
                void registrarPush()
                  .then(setPush)
                  .finally(() => setVerificandoPush(false));
              }}
            />
          </Card>
        </Entrada>

        <Entrada atraso={280}>
          <Botao
            texto="Sair da conta"
            variante="perigo"
            carregando={saindo}
            aoTocar={() =>
              setDialogo({
                titulo: 'Sair da conta?',
                mensagem: 'Você precisará entrar de novo com usuário e senha.',
                icone: '✕',
                perigo: true,
                textoCancelar: 'Cancelar',
                textoConfirmar: 'Sair',
                aoConfirmar: () => {
                  setDialogo(null);
                  void aoSair();
                },
              })
            }
          />
          <Text style={styles.rodape}>
            WayGym · Gestão Way · v{Constants.expoConfig?.version ?? '1.0.13'}
          </Text>
        </Entrada>
      </Tela>
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </>
  );
}

const styles = StyleSheet.create({
  perfilLinha: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
  },
  nome: { color: colors.text, fontSize: 19, fontWeight: '900' },
  verDados: { color: colors.accent, fontSize: 14, fontWeight: '900' },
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
  seloMenu: {
    backgroundColor: colors.accent,
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 4,
  },
  seloMenuTexto: { color: colors.onAccent, fontSize: 11, fontWeight: '900' },
});
