import React, { useCallback, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import {
  AnelProgresso,
  Card,
  Carregando,
  Chip,
  Delta,
  Entrada,
  EstadoErro,
  EstadoVazio,
  GraficoBarras,
  GraficoLinha,
  Secao,
  Selo,
  Tela,
  formatarData,
  styles as ui,
  useDados,
} from '../components/ui';
import { formatarDelta, numeroReal } from '../lib/derivados';
import { colors, spacing } from '../theme';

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
    maximo > 0
      ? Math.max(4, Math.min(100, (Math.abs(valor) / maximo) * 100))
      : 4;
  return (
    <View style={styles.variacao}>
      <View style={styles.variacaoTopo}>
        <Text style={styles.variacaoRotulo}>{rotulo}</Text>
        <Text
          style={[
            styles.variacaoValor,
            bom === true && styles.variacaoBoa,
            bom === false && styles.variacaoRuim,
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
              ? styles.variacaoBarraRuim
              : styles.variacaoBarraBoa,
            { width: `${largura}%` },
          ]}
        />
      </View>
    </View>
  );
}

/**
 * Evolucao: os 3 cards corporais que viviam em "Mais" (KPIs
 * 2x2, composicao em rosca e medidas em barras) + o grafico de
 * evolucao do peso que vivia no Inicio. Composicao corporal
 * (gordura/massa/agua) nao e registrada no sistema: a rosca
 * mostra o progresso real ate a meta de peso, sem inventar %.
 */
export default function EvolucaoScreen() {
  const buscar = useCallback((forcar: boolean) => api.avaliacoes(forcar), []);
  const { dados, carregando, atualizando, erro, recarregar } =
    useDados(buscar);
  const [metrica, setMetrica] = useState<'peso' | 'imc'>('peso');

  if (carregando) return <Carregando texto="Carregando sua evolução…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Evolução">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }

  const ultima = dados.avaliacoes[0] ?? null;
  const primeira = dados.avaliacoes[dados.avaliacoes.length - 1] ?? null;
  const peso = numeroReal(ultima?.peso);
  const imc = numeroReal(ultima?.imc);
  const altura = numeroReal(ultima?.altura);
  const metaPeso = numeroReal(ultima?.meta);
  const pesoInicial = numeroReal(primeira?.peso);
  const difPeso = numeroReal(dados.peso_diferenca);
  const difImc = numeroReal(dados.imc_diferenca);
  const bomPeso: 'sobe' | 'desce' | 'neutro' =
    peso !== null && metaPeso !== null && metaPeso !== peso
      ? metaPeso < peso
        ? 'desce'
        : 'sobe'
      : 'neutro';
  // Progresso real ate a meta: quanto do caminho entre o peso
  // inicial e a meta ja foi percorrido (0-100, sem inventar).
  const progressoMeta =
    peso !== null &&
    metaPeso !== null &&
    pesoInicial !== null &&
    pesoInicial !== metaPeso
      ? Math.max(
          0,
          Math.min(
            100,
            Math.round(
              ((pesoInicial - peso) / (pesoInicial - metaPeso)) * 100,
            ),
          ),
        )
      : peso !== null && metaPeso !== null && peso === metaPeso
        ? 100
        : null;
  const maximoVariacao = Math.max(
    Math.abs(difPeso ?? 0),
    Math.abs(difImc ?? 0),
  );
  const posicaoImc =
    imc === null ? null : Math.max(0, Math.min(100, ((imc - 15) / 25) * 100));
  const temGraficoPeso = dados.grafico.pesos.some((p) => p !== null);

  return (
    <Tela
      titulo="Minha evolução"
      subtitulo="Avaliações físicas do seu instrutor"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      {dados.avaliacoes.length === 0 || !ultima ? (
        <EstadoVazio
          icone="↗"
          titulo="Nenhuma avaliação ainda"
          texto="Quando seu instrutor registrar sua avaliação física, peso, IMC, meta e os gráficos aparecem aqui."
        />
      ) : (
        <>
          <Entrada>
            <View style={styles.kpis}>
              <KpiCorporal
                valor={
                  peso !== null ? `${String(peso).replace('.', ',')} kg` : '—'
                }
                rotulo="peso"
                deltaTexto={
                  difPeso !== null
                    ? `${formatarDelta(difPeso, ' kg', 1)} no total`
                    : null
                }
                deltaValor={difPeso}
                bomQuando={bomPeso}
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
              />
              <KpiCorporal
                valor={
                  altura !== null
                    ? `${String(altura).replace('.', ',')} m`
                    : '—'
                }
                rotulo="altura"
                detalhe={
                  ultima.data_avaliacao
                    ? `avaliação de ${formatarData(ultima.data_avaliacao)}`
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
          </Entrada>

          <Entrada atraso={70}>
            <Card>
              <View style={styles.cardTopo}>
                <Text style={styles.cardTitulo}>Composição corporal</Text>
                {ultima.data_avaliacao ? (
                  <Selo
                    texto={formatarData(ultima.data_avaliacao)}
                    tom="neutro"
                  />
                ) : null}
              </View>
              <View style={styles.roscaLinha}>
                <AnelProgresso
                  percentual={progressoMeta ?? 0}
                  tamanho={118}
                  espessura={15}
                >
                  <Text style={styles.roscaValor}>
                    {progressoMeta !== null ? `${progressoMeta}%` : '—'}
                  </Text>
                  <Text style={styles.roscaRotulo}>até a meta</Text>
                </AnelProgresso>
                <View style={styles.roscaTexto}>
                  <View style={styles.legendaLinha}>
                    <View style={[styles.legendaPonto, styles.legendaAmarela]} />
                    <Text style={ui.muted}>
                      Peso atual
                      {peso !== null
                        ? ` · ${String(peso).replace('.', ',')} kg`
                        : ''}
                    </Text>
                  </View>
                  <View style={styles.legendaLinha}>
                    <View style={[styles.legendaPonto, styles.legendaVerde]} />
                    <Text style={ui.muted}>
                      Meta
                      {metaPeso !== null
                        ? ` · ${String(metaPeso).replace('.', ',')} kg`
                        : ' · não registrada'}
                    </Text>
                  </View>
                  <View style={styles.legendaLinha}>
                    <View style={[styles.legendaPonto, styles.legendaAzul]} />
                    <Text style={ui.muted}>
                      IMC
                      {imc !== null
                        ? ` · ${String(imc).replace('.', ',')}`
                        : ''}
                    </Text>
                  </View>
                  <Text style={styles.legendaNota}>
                    Gordura, massa muscular e água ainda não são
                    registrados no sistema; a rosca mostra o progresso
                    real do seu peso até a meta.
                  </Text>
                </View>
              </View>
              {posicaoImc !== null ? (
                <View style={styles.imcCaixa}>
                  <View style={styles.imcFaixa}>
                    <View style={[styles.imcTrecho, styles.imcBaixo]} />
                    <View style={[styles.imcTrecho, styles.imcIdeal]} />
                    <View style={[styles.imcTrecho, styles.imcAlto]} />
                    <View
                      style={[styles.imcMarcador, { left: `${posicaoImc}%` }]}
                    />
                  </View>
                  <View style={styles.imcRotulos}>
                    <Text style={styles.imcRotulo}>18,5</Text>
                    <Text style={styles.imcRotulo}>faixa ideal do IMC</Text>
                    <Text style={styles.imcRotulo}>25</Text>
                  </View>
                </View>
              ) : null}
              {ultima.validade_ate ? (
                <Text style={ui.muted}>
                  Avaliação válida até {formatarData(ultima.validade_ate)}
                  {ultima.validade_status
                    ? ` · ${ultima.validade_status}`
                    : ''}
                </Text>
              ) : null}
              {ultima.observacoes ? (
                <Text style={ui.muted}>{ultima.observacoes}</Text>
              ) : null}
            </Card>
          </Entrada>

          {difPeso !== null || difImc !== null ? (
            <Entrada atraso={140}>
              <Card>
                <Text style={styles.cardTitulo}>Medidas · evolução</Text>
                <Text style={ui.muted}>
                  Variação entre a primeira e a última avaliação.
                </Text>
                {difPeso !== null ? (
                  <BarraVariacao
                    rotulo="Peso"
                    valor={difPeso}
                    unidade=" kg"
                    maximo={maximoVariacao}
                    bomQuando={bomPeso}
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
                  Medidas de braço, peito, coxa, cintura e quadril
                  ainda não são registradas no sistema.
                </Text>
              </Card>
            </Entrada>
          ) : null}

          {temGraficoPeso ? (
            <Entrada atraso={210}>
              <Card>
                <View style={styles.cardTopo}>
                  <Text style={styles.cardTitulo}>Evolução do peso</Text>
                  {difPeso !== null ? (
                    <Selo
                      texto={`${formatarDelta(difPeso, ' kg', 1)} no total`}
                      tom="amarelo"
                    />
                  ) : null}
                </View>
                <Text style={ui.muted}>Últimas avaliações · kg</Text>
                <GraficoLinha
                  labels={dados.grafico.labels.slice(-6)}
                  valores={dados.grafico.pesos.slice(-6)}
                  unidade=" kg"
                  area
                />
              </Card>
            </Entrada>
          ) : null}

          <Entrada atraso={280}>
            <Secao titulo="Ao longo do tempo" />
            <View style={styles.alternador}>
              <Chip
                texto="Peso"
                ativo={metrica === 'peso'}
                aoTocar={() => setMetrica('peso')}
              />
              <Chip
                texto="IMC"
                ativo={metrica === 'imc'}
                aoTocar={() => setMetrica('imc')}
              />
            </View>
            <Card>
              <Text style={styles.cardTitulo}>
                {metrica === 'peso' ? 'Peso por avaliação' : 'IMC por avaliação'}
              </Text>
              <GraficoBarras
                labels={dados.grafico.labels.slice(-8)}
                valores={(metrica === 'peso'
                  ? dados.grafico.pesos
                  : dados.grafico.imcs
                ).slice(-8)}
                unidade={metrica === 'peso' ? ' kg' : ''}
              />
            </Card>
          </Entrada>

          <Secao titulo="Histórico" />
          <View style={styles.linhaTempo}>
            {dados.avaliacoes.map((avaliacao, i) => (
              <Entrada
                key={`${avaliacao.data_avaliacao ?? i}-${i}`}
                atraso={i * 50}
              >
                <View style={styles.evento}>
                  <View style={styles.eventoTrilho}>
                    <View
                      style={[
                        styles.eventoPonto,
                        i === 0 && styles.eventoPontoAtual,
                      ]}
                    />
                    {i < dados.avaliacoes.length - 1 ? (
                      <View style={styles.eventoLinha} />
                    ) : null}
                  </View>
                  <Card style={styles.eventoCard}>
                    <Text style={styles.historicoTitulo}>
                      {formatarData(avaliacao.data_avaliacao)}
                      {i === 0 ? '  ·  atual' : ''}
                    </Text>
                    <Text style={ui.muted}>
                      {avaliacao.peso != null
                        ? `${avaliacao.peso} kg`
                        : 'Peso não registrado'}
                      {avaliacao.imc != null
                        ? ` · IMC ${avaliacao.imc}`
                        : ''}
                      {avaliacao.meta ? `\nMeta: ${avaliacao.meta}` : ''}
                    </Text>
                  </Card>
                </View>
              </Entrada>
            ))}
          </View>
        </>
      )}
    </Tela>
  );
}

const styles = StyleSheet.create({
  kpis: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  kpiCaixa: { flexBasis: '48%', flexGrow: 1 },
  kpi: { flex: 1, minHeight: 112, justifyContent: 'center' },
  kpiValor: { color: colors.text, fontSize: 27, fontWeight: '900' },
  kpiRotulo: { color: colors.muted, fontSize: 13 },
  kpiDetalhe: { color: colors.mutedFraco, fontSize: 12, fontWeight: '700' },
  cardTopo: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  cardTitulo: { color: colors.text, fontSize: 17, fontWeight: '800', flex: 1 },
  roscaLinha: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  roscaValor: { color: colors.text, fontSize: 28, fontWeight: '900' },
  roscaRotulo: { color: colors.muted, fontSize: 12, fontWeight: '700' },
  roscaTexto: { flex: 1, gap: spacing.xs },
  legendaLinha: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  legendaPonto: { width: 12, height: 12, borderRadius: 6 },
  legendaAmarela: { backgroundColor: colors.accent },
  legendaVerde: { backgroundColor: colors.success },
  legendaAzul: { backgroundColor: colors.info },
  legendaNota: { color: colors.mutedFraco, fontSize: 12, lineHeight: 17 },
  imcCaixa: { gap: spacing.xs, marginTop: spacing.sm },
  imcFaixa: { flexDirection: 'row', height: 12, borderRadius: 6 },
  imcTrecho: { height: '100%' },
  imcBaixo: {
    flex: 14,
    backgroundColor: colors.info,
    borderTopLeftRadius: 6,
    borderBottomLeftRadius: 6,
  },
  imcIdeal: { flex: 26, backgroundColor: colors.success },
  imcAlto: {
    flex: 60,
    backgroundColor: colors.danger,
    borderTopRightRadius: 6,
    borderBottomRightRadius: 6,
  },
  imcMarcador: {
    position: 'absolute',
    top: -4,
    width: 20,
    height: 20,
    marginLeft: -10,
    borderRadius: 10,
    backgroundColor: colors.text,
    borderWidth: 4,
    borderColor: colors.bg,
  },
  imcRotulos: { flexDirection: 'row', justifyContent: 'space-between' },
  imcRotulo: { color: colors.mutedFraco, fontSize: 11, fontWeight: '700' },
  variacao: { gap: 5 },
  variacaoTopo: { flexDirection: 'row', justifyContent: 'space-between' },
  variacaoRotulo: { color: colors.muted, fontSize: 14, fontWeight: '700' },
  variacaoValor: { color: colors.text, fontSize: 14, fontWeight: '900' },
  variacaoBoa: { color: colors.success },
  variacaoRuim: { color: colors.danger },
  variacaoTrilho: {
    height: 12,
    borderRadius: 6,
    backgroundColor: colors.surfaceAlt,
    overflow: 'hidden',
  },
  variacaoBarra: { height: '100%', borderRadius: 6 },
  variacaoBarraBoa: { backgroundColor: colors.success },
  variacaoBarraRuim: { backgroundColor: colors.danger },
  alternador: { flexDirection: 'row', gap: spacing.xs },
  linhaTempo: { gap: spacing.sm },
  evento: { flexDirection: 'row', gap: spacing.sm },
  eventoTrilho: { width: 22, alignItems: 'center' },
  eventoPonto: {
    width: 13,
    height: 13,
    borderRadius: 7,
    backgroundColor: colors.surfaceAlt,
    borderWidth: 3,
    borderColor: colors.border,
    marginTop: spacing.md,
  },
  eventoPontoAtual: { backgroundColor: colors.accent, borderColor: colors.accent },
  eventoLinha: { flex: 1, width: 2, backgroundColor: colors.border, marginTop: 4 },
  eventoCard: { flex: 1 },
  historicoTitulo: { color: colors.text, fontSize: 16, fontWeight: '800' },
});
