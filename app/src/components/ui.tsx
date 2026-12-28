import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { colors, radius, spacing } from '../theme';

export function useDados<T>(buscar: () => Promise<T>) {
  const [dados, setDados] = useState<T | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [atualizando, setAtualizando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  const carregar = useCallback(
    async (puxar = false) => {
      if (puxar) setAtualizando(true);
      else setCarregando(true);
      setErro(null);
      try {
        setDados(await buscar());
      } catch (e) {
        setErro(e instanceof Error ? e.message : 'Algo deu errado. Tente de novo.');
      } finally {
        setCarregando(false);
        setAtualizando(false);
      }
    },
    // buscar é estável nas telas (useCallback) ou função do módulo api.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  useEffect(() => {
    void carregar();
  }, [carregar]);

  return { dados, setDados, carregando, atualizando, erro, recarregar: carregar };
}

export function Tela({
  titulo,
  subtitulo,
  atualizando,
  aoAtualizar,
  children,
}: {
  titulo: string;
  subtitulo?: string;
  atualizando?: boolean;
  aoAtualizar?: () => void;
  children: React.ReactNode;
}) {
  return (
    <ScrollView
      style={styles.tela}
      contentContainerStyle={styles.conteudo}
      refreshControl={
        aoAtualizar ? (
          <RefreshControl
            refreshing={Boolean(atualizando)}
            onRefresh={aoAtualizar}
            tintColor={colors.accent}
          />
        ) : undefined
      }
    >
      <Text style={styles.titulo}>{titulo}</Text>
      {subtitulo ? <Text style={styles.subtitulo}>{subtitulo}</Text> : null}
      {children}
    </ScrollView>
  );
}

export function Card({ children, style }: { children: React.ReactNode; style?: object }) {
  return <View style={[styles.card, style]}>{children}</View>;
}

export function Botao({
  texto,
  aoTocar,
  variante = 'primario',
  carregando = false,
  desabilitado = false,
}: {
  texto: string;
  aoTocar: () => void;
  variante?: 'primario' | 'secundario' | 'perigo';
  carregando?: boolean;
  desabilitado?: boolean;
}) {
  const inativo = desabilitado || carregando;
  return (
    <Pressable
      onPress={aoTocar}
      disabled={inativo}
      style={({ pressed }) => [
        styles.botao,
        variante === 'primario' && styles.botaoPrimario,
        variante === 'secundario' && styles.botaoSecundario,
        variante === 'perigo' && styles.botaoPerigo,
        pressed && styles.botaoPressionado,
        inativo && styles.botaoInativo,
      ]}
    >
      {carregando ? (
        <ActivityIndicator color={variante === 'primario' ? colors.onAccent : colors.accent} />
      ) : (
        <Text
          style={[
            styles.botaoTexto,
            variante === 'primario' ? styles.botaoTextoPrimario : styles.botaoTextoSecundario,
            variante === 'perigo' && styles.botaoTextoPerigo,
          ]}
        >
          {texto}
        </Text>
      )}
    </Pressable>
  );
}

export function Carregando({ texto = 'Carregando…' }: { texto?: string }) {
  return (
    <View style={styles.centro}>
      <ActivityIndicator size="large" color={colors.accent} />
      <Text style={styles.muted}>{texto}</Text>
    </View>
  );
}

export function EstadoErro({ mensagem, aoTentar }: { mensagem: string; aoTentar: () => void }) {
  return (
    <Card>
      <Text style={styles.erroTitulo}>Não foi possível carregar</Text>
      <Text style={styles.muted}>{mensagem}</Text>
      <Botao texto="Tentar de novo" aoTocar={aoTentar} variante="secundario" />
    </Card>
  );
}

export function EstadoVazio({ titulo, texto }: { titulo: string; texto: string }) {
  return (
    <Card>
      <Text style={styles.vazioTitulo}>{titulo}</Text>
      <Text style={styles.muted}>{texto}</Text>
    </Card>
  );
}

export function BarraProgresso({ percentual }: { percentual: number }) {
  const largura = Math.max(0, Math.min(100, percentual));
  return (
    <View style={styles.barraFundo}>
      <View style={[styles.barraCheia, { width: `${largura}%` }]} />
    </View>
  );
}

/** Gráfico de barras simples em Views (sem biblioteca). */
export function GraficoBarras({
  labels,
  valores,
  unidade = '',
}: {
  labels: string[];
  valores: (number | null)[];
  unidade?: string;
}) {
  const numeros = valores.filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  if (numeros.length === 0) {
    return <Text style={styles.muted}>Ainda sem dados para o gráfico.</Text>;
  }
  const max = Math.max(...numeros);
  const min = Math.min(...numeros);
  const faixa = max - min || 1;
  return (
    <View>
      <View style={styles.grafico}>
        {valores.map((valor, i) => {
          const altura =
            valor === null ? 0 : 24 + ((valor - min) / faixa) * 76;
          return (
            <View key={`${labels[i] ?? i}-${i}`} style={styles.graficoColuna}>
              <Text style={styles.graficoValor}>
                {valor === null ? '—' : `${valor}${unidade}`}
              </Text>
              <View style={[styles.graficoBarra, { height: altura }]} />
              <Text style={styles.graficoLabel} numberOfLines={1}>
                {labels[i] ?? ''}
              </Text>
            </View>
          );
        })}
      </View>
    </View>
  );
}

export function formatarData(iso: string | null | undefined): string {
  if (!iso) return '—';
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return iso;
  return data.toLocaleDateString('pt-BR');
}

export function formatarDataHora(iso: string | null | undefined): string {
  if (!iso) return '—';
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return iso;
  return `${data.toLocaleDateString('pt-BR')} às ${data.toLocaleTimeString('pt-BR', {
    hour: '2-digit',
    minute: '2-digit',
  })}`;
}

export const styles = StyleSheet.create({
  tela: { flex: 1, backgroundColor: colors.bg },
  conteudo: { padding: spacing.md, paddingTop: spacing.lg, paddingBottom: spacing.xl, gap: spacing.md },
  titulo: { color: colors.text, fontSize: 28, fontWeight: '800' },
  subtitulo: { color: colors.muted, fontSize: 15, marginTop: -spacing.sm },
  card: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    padding: spacing.md,
    gap: spacing.sm,
  },
  botao: {
    minHeight: 52,
    borderRadius: radius.md,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
  },
  botaoPrimario: { backgroundColor: colors.accent },
  botaoSecundario: { backgroundColor: colors.surfaceAlt, borderColor: colors.border, borderWidth: 1 },
  botaoPerigo: { backgroundColor: 'transparent', borderColor: colors.danger, borderWidth: 1 },
  botaoPressionado: { opacity: 0.8 },
  botaoInativo: { opacity: 0.45 },
  botaoTexto: { fontSize: 16, fontWeight: '700' },
  botaoTextoPrimario: { color: colors.onAccent },
  botaoTextoSecundario: { color: colors.text },
  botaoTextoPerigo: { color: colors.danger },
  centro: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: spacing.md, padding: spacing.lg },
  muted: { color: colors.muted, fontSize: 15, lineHeight: 21 },
  erroTitulo: { color: colors.danger, fontSize: 17, fontWeight: '700' },
  vazioTitulo: { color: colors.text, fontSize: 17, fontWeight: '700' },
  barraFundo: { height: 10, borderRadius: 5, backgroundColor: colors.surfaceAlt, overflow: 'hidden' },
  barraCheia: { height: '100%', backgroundColor: colors.accent, borderRadius: 5 },
  grafico: { flexDirection: 'row', alignItems: 'flex-end', gap: spacing.xs, minHeight: 140 },
  graficoColuna: { flex: 1, alignItems: 'center', justifyContent: 'flex-end', gap: 4 },
  graficoBarra: { width: '70%', minWidth: 14, backgroundColor: colors.accent, borderTopLeftRadius: 6, borderTopRightRadius: 6 },
  graficoValor: { color: colors.text, fontSize: 11, fontWeight: '700' },
  graficoLabel: { color: colors.muted, fontSize: 10 },
});
