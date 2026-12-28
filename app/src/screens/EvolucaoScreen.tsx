import React, { useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import {
  Card,
  Carregando,
  EstadoErro,
  EstadoVazio,
  GraficoBarras,
  Tela,
  formatarData,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, spacing } from '../theme';

function diferenca(valor: number | string | null, unidade: string): string | null {
  if (valor === null || valor === '') return null;
  const numero = Number(valor);
  if (Number.isNaN(numero)) return String(valor);
  const sinal = numero > 0 ? '+' : '';
  return `${sinal}${numero}${unidade} desde a primeira avaliação`;
}

export default function EvolucaoScreen() {
  const buscar = useCallback(() => api.avaliacoes(), []);
  const { dados, carregando, atualizando, erro, recarregar } = useDados(buscar);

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

  return (
    <Tela
      titulo="Minha evolução"
      subtitulo="Avaliações físicas registradas pelo seu instrutor"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      {dados.avaliacoes.length === 0 ? (
        <EstadoVazio
          titulo="Nenhuma avaliação ainda"
          texto="Quando seu instrutor registrar sua avaliação física, peso, IMC e meta aparecem aqui."
        />
      ) : (
        <>
          {ultima ? (
            <Card>
              <Text style={styles.cardTitulo}>Última avaliação · {formatarData(ultima.data_avaliacao)}</Text>
              <View style={styles.linha}>
                {ultima.peso != null ? (
                  <View style={styles.metrica}>
                    <Text style={styles.metricaValor}>{ultima.peso} kg</Text>
                    <Text style={styles.metricaRotulo}>peso</Text>
                  </View>
                ) : null}
                {ultima.altura != null ? (
                  <View style={styles.metrica}>
                    <Text style={styles.metricaValor}>{ultima.altura} m</Text>
                    <Text style={styles.metricaRotulo}>altura</Text>
                  </View>
                ) : null}
                {ultima.imc != null ? (
                  <View style={styles.metrica}>
                    <Text style={styles.metricaValor}>{ultima.imc}</Text>
                    <Text style={styles.metricaRotulo}>IMC</Text>
                  </View>
                ) : null}
              </View>
              {ultima.meta ? <Text style={ui.muted}>Meta: {ultima.meta}</Text> : null}
              {ultima.validade_ate ? (
                <Text style={ui.muted}>
                  Válida até {formatarData(ultima.validade_ate)}
                  {ultima.validade_status ? ` · ${ultima.validade_status}` : ''}
                </Text>
              ) : null}
              {ultima.observacoes ? <Text style={ui.muted}>{ultima.observacoes}</Text> : null}
              {difPeso ? <Text style={styles.diferenca}>Peso: {difPeso}</Text> : null}
              {difImc ? <Text style={styles.diferenca}>IMC: {difImc}</Text> : null}
            </Card>
          ) : null}

          <Card>
            <Text style={styles.cardTitulo}>Peso (kg)</Text>
            <GraficoBarras
              labels={dados.grafico.labels.slice(-8)}
              valores={dados.grafico.pesos.slice(-8)}
            />
          </Card>
          <Card>
            <Text style={styles.cardTitulo}>IMC</Text>
            <GraficoBarras
              labels={dados.grafico.labels.slice(-8)}
              valores={dados.grafico.imcs.slice(-8)}
            />
          </Card>

          <Text style={styles.cardTitulo}>Histórico</Text>
          {dados.avaliacoes.map((avaliacao, i) => (
            <Card key={`${avaliacao.data_avaliacao ?? i}-${i}`}>
              <Text style={styles.historicoTitulo}>{formatarData(avaliacao.data_avaliacao)}</Text>
              <Text style={ui.muted}>
                {avaliacao.peso != null ? `${avaliacao.peso} kg` : 'Peso não registrado'}
                {avaliacao.imc != null ? ` · IMC ${avaliacao.imc}` : ''}
                {avaliacao.meta ? `\nMeta: ${avaliacao.meta}` : ''}
              </Text>
            </Card>
          ))}
        </>
      )}
    </Tela>
  );
}

const styles = StyleSheet.create({
  cardTitulo: { color: colors.text, fontSize: 18, fontWeight: '800' },
  linha: { flexDirection: 'row', gap: spacing.lg, flexWrap: 'wrap' },
  metrica: { gap: 2 },
  metricaValor: { color: colors.accent, fontSize: 26, fontWeight: '900' },
  metricaRotulo: { color: colors.muted, fontSize: 13 },
  diferenca: { color: colors.text, fontWeight: '600' },
  historicoTitulo: { color: colors.text, fontSize: 16, fontWeight: '700' },
});
