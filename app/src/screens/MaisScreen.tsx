import React, { useCallback, useEffect, useState } from 'react';
import { StyleSheet, Switch, Text, View } from 'react-native';
import * as LocalAuthentication from 'expo-local-authentication';
import * as SecureStore from 'expo-secure-store';
import { api, CHAVE_BIOMETRIA } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import {
  AnelProgresso,
  Avatar,
  Botao,
  Card,
  Delta,
  Dialogo,
  type DialogoDados,
  Entrada,
  EstadoErro,
  Pressionavel,
  Secao,
  Selo,
  Tela,
  formatarData,
  styles as ui,
  useDados,
} from '../components/ui';
import {
  conquistas,
  formatarDelta,
  numeroReal,
  treinoConcluido,
} from '../lib/derivados';
import { colors, spacing } from '../theme';
import { comReais } from './HomeScreen';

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

function KpiCorporal({
  valor,
  rotulo,
  deltaTexto,
  deltaValor,
  bomQuando = 'neutro',
  detalhe,
}: {
  valor: string;
  rotulo: string;
  deltaTexto?: string | null;
  deltaValor?: number | null;
  bomQuando?: 'sobe' | 'desce' | 'neutro';
  detalhe?: string;
}) {
  return (
    <View style={styles.kpiCaixa}>
      <Card style={styles.kpi}>
        <Text style={styles.kpiValor}>{valor}</Text>
        <Text style={styles.kpiRotulo}>{rotulo}</Text>
        <Delta
          texto={deltaTexto ?? null}
          valor={deltaValor ?? null}
          bomQuando={bomQuando}
        />
        {detalhe ? <Text style={styles.kpiDetalhe}>{detalhe}</Text> : null}
      </Card>
    </View>
  );
}

function BarraVariacao({
  rotulo,
  valor,
  unidade,
  maximo,
  bomQuando = 'neutro',
}: {
  rotulo: string;
  valor: number;
  unidade: string;
  maximo: number;
  bomQuando?: 'sobe' | 'desce' | 'neutro';
}) {
  const bom =
    bomQuando === 'neutro' || valor === 0
      ? null
      : bomQuando === 'sobe'
        ? valor > 0
        : valor < 0;
  const largura =
    maximo > 0 ? Math.max(4, Math.min(100, (Math.abs(valor) / maximo) * 100)) : 4;
  return (
    <View style={styles.variacao}>
      <View style={styles.variacaoTopo}>
        <Text style={styles.variacaoRotulo}>{rotulo}</Text>
        <Text
          style={[
            styles.variacaoValor,
            bom === true && styles.variacaoNegativa,
            bom === false && styles.variacaoPositiva,
          ]}
        >
          {formatarDelta(valor, unidade, 1)}
        </Text>
      </View>
      <View style={styles.variacaoTrilho}>
        <View
          style={[
            styles.variacaoBarra,
            bom === false
              ? styles.variacaoBarraPositiva
              : styles.variacaoBarraNegativa,
            { width: `${largura}%` },
          ]}
        />
      </View>
    </View>
  );
}

export default function MaisScreen({
  aoAbrirTreino,
  aoAbrirCatalogo,
  aoAbrirEvolucao,
  aoAbrirPagamento,
}: {
  aoAbrirTreino: () => void;
  aoAbrirCatalogo: () => void;
  aoAbrirEvolucao: () => void;
  aoAbrirPagamento: () => void;
}) {
  const { aluno, sair } = useAuth();
  const buscar = useCallback(async (forcar: boolean) => {
    const inicio = await api.inicio(forcar);
    return {
      eu: inicio.eu,
      treinos: inicio.treinos ?? [],
      avaliacoes: inicio.avaliacoes,
      pagamentos: inicio.pagamentos,
    };
  }, []);
  const { dados, erro, recarregar, atualizando } = useDados(buscar);
  const [biometria, setBiometria] = useState(false);
  const [biometriaDisponivel, setBiometriaDisponivel] = useState(false);
  const [saindo, setSaindo] = useState(false);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const [preferenciasAbertas, setPreferenciasAbertas] = useState(false);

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
  const kpis = eu?.kpis;
  const avaliacao = eu?.ultima_avaliacao ?? null;
  const peso = numeroReal(avaliacao?.peso);
  const imc = numeroReal(avaliacao?.imc);
  const altura = numeroReal(avaliacao?.altura);
  const metaPeso = numeroReal(avaliacao?.meta);
  const difPeso = numeroReal(dados?.avaliacoes?.peso_diferenca);
  const difImc = numeroReal(dados?.avaliacoes?.imc_diferenca);
  const exerciciosTotal = kpis?.exercicios_total ?? 0;
  const exerciciosFeitos = kpis?.exercicios_concluidos ?? 0;
  const exerciciosRestantes = Math.max(0, exerciciosTotal - exerciciosFeitos);
  const percentualExercicios =
    exerciciosTotal > 0
      ? Math.round((exerciciosFeitos / exerciciosTotal) * 100)
      : 0;
  const treinosConcluidos =
    dados?.treinos.filter(treinoConcluido).length ??
    kpis?.treinos_concluidos ??
    0;
  const listaConquistas = conquistas(treinosConcluidos);
  const maximoVariacao = Math.max(
    Math.abs(difPeso ?? 0),
    Math.abs(difImc ?? 0),
  );

  return (
    <>
      <Tela
        titulo="Mais"
        subtitulo="Sua evolução e sua conta"
        atualizando={atualizando}
        aoAtualizar={() => void recarregar(true)}
      >
        <Entrada>
          <Card destaque style={styles.perfil}>
            <View style={styles.perfilBrilho} />
            <Avatar nome={nome} tamanho={72} />
            <Text style={styles.nome}>{nome}</Text>
            <Text style={ui.muted}>
              {eu?.aluno.academia_nome ?? aluno?.academia_nome ?? ''}
            </Text>
            <View style={styles.selos}>
              {eu?.aluno.status ? <Selo texto={eu.aluno.status} tom="neutro" /> : null}
              {eu?.plano.nome ? (
                <Selo
                  texto={`Plano ${eu.plano.nome}${eu.plano.valor_fmt ? ` · ${comReais(eu.plano.valor_fmt)}` : ''}`}
                  tom="amarelo"
                />
              ) : null}
            </View>
            {eu?.aluno.nome_instrutor ? (
              <Text style={ui.muted}>Instrutor: {eu.aluno.nome_instrutor}</Text>
            ) : null}
          </Card>
        </Entrada>

        {erro ? <EstadoErro mensagem={erro} aoTentar={() => void recarregar()} /> : null}

        <Entrada atraso={70}>
          <Secao titulo="Evolução corporal" acao="Avaliações" aoTocarAcao={aoAbrirEvolucao} />
          {avaliacao ? (
            <View style={styles.kpis}>
              <KpiCorporal
                valor={peso !== null ? `${String(peso).replace('.', ',')} kg` : '—'}
                rotulo="peso"
                deltaTexto={
                  difPeso !== null
                    ? `${formatarDelta(difPeso, ' kg', 1)} no total`
                    : null
                }
                deltaValor={difPeso}
                bomQuando={
                  peso !== null && metaPeso !== null && metaPeso !== peso
                    ? metaPeso < peso
                      ? 'desce'
                      : 'sobe'
                    : 'neutro'
                }
              />
              <KpiCorporal
                valor={imc !== null ? String(imc).replace('.', ',') : '—'}
                rotulo="IMC"
                deltaTexto={
                  difImc !== null
                    ? `${formatarDelta(difImc, '', 1)} no total`
                    : null
                }
                deltaValor={difImc}
                bomQuando="neutro"
              />
              <KpiCorporal
                valor={altura !== null ? `${String(altura).replace('.', ',')} m` : '—'}
                rotulo="altura"
                detalhe={
                  avaliacao.data_avaliacao
                    ? `avaliação de ${formatarData(avaliacao.data_avaliacao)}`
                    : undefined
                }
              />
              <KpiCorporal
                valor={
                  metaPeso !== null
                    ? `${String(metaPeso).replace('.', ',')} kg`
                    : '—'
                }
                rotulo="meta de peso"
                detalhe={
                  peso !== null && metaPeso !== null
                    ? peso === metaPeso
                      ? 'meta atingida'
                      : `faltam ${String(Math.abs(peso - metaPeso).toFixed(1)).replace('.', ',')} kg`
                    : 'sem meta registrada'
                }
              />
            </View>
          ) : (
            <Card>
              <Text style={ui.muted}>
                Nenhuma avaliação registrada ainda. Quando seu instrutor
                avaliar você, peso, IMC e meta aparecem aqui.
              </Text>
            </Card>
          )}
        </Entrada>

        <Entrada atraso={120}>
          <Card style={styles.roscaCard}>
            <AnelProgresso
              percentual={percentualExercicios}
              tamanho={118}
              espessura={15}
            >
              <Text style={styles.roscaValor}>{percentualExercicios}%</Text>
              <Text style={styles.roscaRotulo}>do plano</Text>
            </AnelProgresso>
            <View style={styles.roscaTexto}>
              <Text style={styles.cardTitulo}>Exercícios do plano</Text>
              <View style={styles.legendaLinha}>
                <View style={[styles.legendaPonto, styles.legendaFeito]} />
                <Text style={ui.muted}>{exerciciosFeitos} concluídos</Text>
              </View>
              <View style={styles.legendaLinha}>
                <View style={[styles.legendaPonto, styles.legendaRestante]} />
                <Text style={ui.muted}>{exerciciosRestantes} restantes</Text>
              </View>
              <Text style={styles.legendaNota}>
                Composição corporal não é registrada no sistema; a rosca
                mostra o andamento real do seu plano.
              </Text>
            </View>
          </Card>
        </Entrada>

        {difPeso !== null || difImc !== null ? (
          <Entrada atraso={170}>
            <Card>
              <Text style={styles.cardTitulo}>Variação nas avaliações</Text>
              {difPeso !== null ? (
                <BarraVariacao
                  rotulo="Peso"
                  valor={difPeso}
                  unidade=" kg"
                  maximo={maximoVariacao}
                  bomQuando={
                    peso !== null && metaPeso !== null && metaPeso !== peso
                      ? metaPeso < peso
                        ? 'desce'
                        : 'sobe'
                      : 'neutro'
                  }
                />
              ) : null}
              {difImc !== null ? (
                <BarraVariacao
                  rotulo="IMC"
                  valor={difImc}
                  unidade=""
                  maximo={maximoVariacao}
                />
              ) : null}
              <Text style={styles.legendaNota}>
                Diferença entre a primeira e a última avaliação registrada.
              </Text>
            </Card>
          </Entrada>
        ) : null}

        <Entrada atraso={220}>
          <Secao titulo="Conquistas" />
          <View style={styles.conquistas}>
            {listaConquistas.map((conquista) => (
              <View key={conquista.marco} style={styles.conquistaCaixa}>
                <Card
                  style={[
                    styles.conquista,
                    !conquista.atingida && styles.conquistaBloqueada,
                  ]}
                >
                  <Text style={styles.conquistaIcone}>
                    {conquista.atingida ? '🏆' : '🔒'}
                  </Text>
                  <Text
                    style={[
                      styles.conquistaTitulo,
                      !conquista.atingida && styles.conquistaTituloBloqueado,
                    ]}
                  >
                    {conquista.titulo}
                  </Text>
                  <Selo
                    texto={conquista.atingida ? 'Conquistada' : `${treinosConcluidos}/${conquista.marco}`}
                    tom={conquista.atingida ? 'amarelo' : 'neutro'}
                  />
                </Card>
              </View>
            ))}
          </View>
        </Entrada>

        <Entrada atraso={270}>
          <Secao titulo="Conta" />
          <Card style={styles.menu}>
            <LinhaMenu
              icone="◎"
              titulo="Meus dados"
              detalhe="Nome, academia, plano e instrutor"
              aoTocar={() =>
                setDialogo({
                  titulo: 'Meus dados',
                  mensagem: [
                    `Nome: ${nome}`,
                    `Academia: ${eu?.aluno.academia_nome ?? aluno?.academia_nome ?? '—'}`,
                    `Plano: ${eu?.plano.nome ?? 'sem plano ativo'}${eu?.plano.valor_fmt ? ` · ${comReais(eu.plano.valor_fmt)}` : ''}`,
                    `Instrutor: ${eu?.aluno.nome_instrutor || 'não atribuído'}`,
                    `Situação: ${eu?.aluno.status || '—'}`,
                  ].join('\n'),
                  icone: '◎',
                  somenteOk: true,
                  textoConfirmar: 'Fechar',
                })
              }
            />
            <View style={styles.divisor} />
            <LinhaMenu
              icone="↗"
              titulo="Avaliações"
              detalhe="Peso, IMC, meta e histórico"
              aoTocar={aoAbrirEvolucao}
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
              icone="⚙"
              titulo="Preferências"
              detalhe="Desbloqueio por biometria"
              selo={biometria ? 'Biometria ativa' : undefined}
              aoTocar={() => setPreferenciasAbertas((aberta) => !aberta)}
            />
            <View style={styles.divisor} />
            <LinhaMenu
              icone="🏋"
              titulo="Treino do dia"
              detalhe="Exercícios, GIFs e progresso por dia"
              selo={kpis ? `${Math.round(kpis.progresso_percentual)}%` : undefined}
              aoTocar={aoAbrirTreino}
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

        {preferenciasAbertas ? (
          <Entrada atraso={40}>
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
        ) : null}

        <Entrada atraso={320}>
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
          <Text style={styles.rodape}>WayGym · Gestão Way</Text>
        </Entrada>
      </Tela>
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </>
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
  cardTitulo: { color: colors.text, fontSize: 17, fontWeight: '800' },
  kpis: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  kpiCaixa: { flexBasis: '48%', flexGrow: 1 },
  kpi: { flex: 1, minHeight: 112, justifyContent: 'center' },
  kpiValor: { color: colors.text, fontSize: 27, fontWeight: '900' },
  kpiRotulo: { color: colors.muted, fontSize: 13 },
  kpiDetalhe: { color: colors.mutedFraco, fontSize: 12, fontWeight: '700' },
  roscaCard: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  roscaValor: { color: colors.text, fontSize: 28, fontWeight: '900' },
  roscaRotulo: { color: colors.muted, fontSize: 12, fontWeight: '700' },
  roscaTexto: { flex: 1, gap: spacing.xs },
  legendaLinha: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  legendaPonto: { width: 12, height: 12, borderRadius: 6 },
  legendaFeito: { backgroundColor: colors.accent },
  legendaRestante: { backgroundColor: colors.surfaceAlt },
  legendaNota: { color: colors.mutedFraco, fontSize: 12, lineHeight: 17 },
  variacao: { gap: 5 },
  variacaoTopo: { flexDirection: 'row', justifyContent: 'space-between' },
  variacaoRotulo: { color: colors.muted, fontSize: 14, fontWeight: '700' },
  variacaoValor: { color: colors.text, fontSize: 14, fontWeight: '900' },
  variacaoNegativa: { color: colors.success },
  variacaoPositiva: { color: colors.danger },
  variacaoTrilho: {
    height: 12,
    borderRadius: 6,
    backgroundColor: colors.surfaceAlt,
    overflow: 'hidden',
  },
  variacaoBarra: { height: '100%', borderRadius: 6 },
  variacaoBarraNegativa: { backgroundColor: colors.success },
  variacaoBarraPositiva: { backgroundColor: colors.danger },
  conquistas: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  conquistaCaixa: { flexBasis: '48%', flexGrow: 1 },
  conquista: { flex: 1, alignItems: 'center', minHeight: 132, justifyContent: 'center' },
  conquistaBloqueada: { opacity: 0.45 },
  conquistaIcone: { fontSize: 30 },
  conquistaTitulo: {
    color: colors.text,
    fontSize: 14,
    fontWeight: '800',
    textAlign: 'center',
  },
  conquistaTituloBloqueado: { color: colors.muted },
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
