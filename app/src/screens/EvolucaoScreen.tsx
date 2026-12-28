import React, { useCallback, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import {
  Card,
  Carregando,
  Chip,
  Entrada,
  EstadoErro,
  EstadoVazio,
  GraficoBarras,
  GraficoLinha,
  Secao,
  Tela,
  formatarData,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';

function diferenca(
  valor: number | string | null,
  unidade: string,
): string | null {
  if (valor === null || valor === '') return null;
  const numero = Number(valor);
  if (Number.isNaN(numero)) return String(valor);
  const sinal = numero > 0 ? '+' : '';
  return `${sinal}${numero}${unidade}`;
}

function numero(valor: number | string | null | undefined): number | null {
  if (valor === null || valor === undefined || valor === '') return null;
  const n = Number(valor);
  return Number.isFinite(n) ? n : null;
}

export default function EvolucaoScreen() {
  const buscar = useCallback((forcar: boolean) => api.avaliacoes(forcar), []);
  const { dados, carregando, atualizando, erro, recarregar } = useDados(buscar);
  const [metrica, setMetrica] = useState<'peso' | 'imc'>('peso');

  if (carregando) return <Carregando texto="Carregando sua evolução…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Evolução">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }

  const ultima = dados.avaliacoes[0] ?? null;
  const difPeso = diferenca(dados.peso_diferenca, ' kg');
  const difImc = diferenca(dados.imc_diferenca, '');
  const imc = numero(ultima?.imc);
  // Faixa visual do IMC: 15 a 40, com marca em 18,5 e 25.
  const posicaoImc =
    imc === null ? null : Math.max(0, Math.min(100, ((imc - 15) / 25) * 100));

  return (
    <Tela
      titulo="Minha evolução"
      subtitulo="Avaliações físicas do seu instrutor"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      {dados.avaliacoes.length === 0 ? (
        <EstadoVazio
          icone="↗"
          titulo="Nenhuma avaliação ainda"
          texto="Quando seu instrutor registrar sua avaliação física, peso, IMC e meta aparecem aqui."
        />
      ) : (
        <>
          {ultima ? (
            <Entrada atraso={60}>
              <Card destaque style={styles.hero}>
                <View style={styles.heroBrilho} />
                <Text style={styles.heroRotulo}>
                  Última avaliação · {formatarData(ultima.data_avaliacao)}
                </Text>
                <View style={styles.metricas}>
                  {ultima.peso != null ? (
                    <View style={styles.metrica}>
                      <Text style={styles.metricaValor}>{ultima.peso}</Text>
                      <Text style={styles.metricaRotulo}>kg de peso</Text>
                      {difPeso ? (
                        <Text style={styles.diferenca}>{difPeso} no total</Text>
                      ) : null}
                    </View>
                  ) : null}
                  {ultima.imc != null ? (
                    <View style={styles.metrica}>
                      <Text style={styles.metricaValor}>{ultima.imc}</Text>
                      <Text style={styles.metricaRotulo}>IMC</Text>
                      {difImc ? (
                        <Text style={styles.diferenca}>{difImc} no total</Text>
                      ) : null}
                    </View>
                  ) : null}
                  {ultima.altura != null ? (
                    <View style={styles.metrica}>
                      <Text style={styles.metricaValor}>{ultima.altura}</Text>
                      <Text style={styles.metricaRotulo}>m de altura</Text>
                    </View>
                  ) : null}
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
                      <Text style={styles.imcRotulo}>faixa ideal</Text>
                      <Text style={styles.imcRotulo}>25</Text>
                    </View>
                  </View>
                ) : null}

                {ultima.meta ? (
                  <View style={styles.meta}>
                    <Text style={styles.metaIcone}>◎</Text>
                    <Text style={styles.metaTexto}>Meta: {ultima.meta}</Text>
                  </View>
                ) : null}
                {ultima.validade_ate ? (
                  <Text style={ui.muted}>
                    Válida até {formatarData(ultima.validade_ate)}
                    {ultima.validade_status ? ` · ${ultima.validade_status}` : ''}
                  </Text>
                ) : null}
                {ultima.observacoes ? (
                  <Text style={ui.muted}>{ultima.observacoes}</Text>
                ) : null}
              </Card>
            </Entrada>
          ) : null}

          <Entrada atraso={140}>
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
              <GraficoLinha
                labels={dados.grafico.labels.slice(-8)}
                valores={(metrica === 'peso'
                  ? dados.grafico.pesos
                  : dados.grafico.imcs
                ).slice(-8)}
                unidade={metrica === 'peso' ? ' kg' : ''}
                altura={170}
              />
            </Card>
          </Entrada>

          <Entrada atraso={220}>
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
              <Entrada key={`${avaliacao.data_avaliacao ?? i}-${i}`} atraso={i * 50}>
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
                      {avaliacao.imc != null ? ` · IMC ${avaliacao.imc}` : ''}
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
  hero: { overflow: 'hidden', paddingVertical: spacing.lg },
  heroBrilho: {
    position: 'absolute',
    right: -80,
    top: -80,
    width: 210,
    height: 210,
    borderRadius: 105,
    backgroundColor: colors.accent,
    opacity: 0.09,
  },
  heroRotulo: {
    color: colors.muted,
    fontSize: 13,
    fontWeight: '800',
    letterSpacing: 1,
    textTransform: 'uppercase',
  },
  metricas: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.lg },
  metrica: { gap: 1 },
  metricaValor: { color: colors.text, fontSize: 38, fontWeight: '900' },
  metricaRotulo: { color: colors.muted, fontSize: 13, fontWeight: '700' },
  diferenca: { color: colors.accent, fontWeight: '800', fontSize: 13 },
  imcCaixa: { gap: spacing.xs, marginTop: spacing.sm },
  imcFaixa: {
    flexDirection: 'row',
    height: 12,
    borderRadius: 6,
    overflow: 'visible',
  },
  imcTrecho: { height: '100%' },
  imcBaixo: { flex: 14, backgroundColor: colors.info, borderTopLeftRadius: 6, borderBottomLeftRadius: 6 },
  imcIdeal: { flex: 26, backgroundColor: colors.success },
  imcAlto: { flex: 60, backgroundColor: colors.danger, borderTopRightRadius: 6, borderBottomRightRadius: 6 },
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
  meta: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    backgroundColor: colors.surfaceAlt,
    borderRadius: radius.md,
    padding: spacing.sm,
  },
  metaIcone: { color: colors.accent, fontSize: 20, fontWeight: '900' },
  metaTexto: { color: colors.text, fontWeight: '700', flex: 1 },
  alternador: { flexDirection: 'row', gap: spacing.xs },
  cardTitulo: { color: colors.text, fontSize: 17, fontWeight: '800' },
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
