import React, { useCallback, useMemo, useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { Image } from 'expo-image';
import { api } from '../api/client';
import {
  Botao,
  Card,
  Carregando,
  EstadoErro,
  EstadoVazio,
  Tela,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';

export default function CatalogoScreen({ aoVoltar }: { aoVoltar: () => void }) {
  const buscar = useCallback(() => api.catalogo(), []);
  const { dados, carregando, atualizando, erro, recarregar } = useDados(buscar);
  const [busca, setBusca] = useState('');
  const [grupo, setGrupo] = useState<string | null>(null);

  const grupos = useMemo(
    () => Array.from(new Set((dados ?? []).map((e) => e.grupo).filter(Boolean))).sort(),
    [dados],
  );
  const filtrados = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return (dados ?? []).filter(
      (e) =>
        (!grupo || e.grupo === grupo) &&
        (!termo || e.nome.toLowerCase().includes(termo) || e.grupo.toLowerCase().includes(termo)),
    );
  }, [dados, busca, grupo]);

  if (carregando) return <Carregando texto="Carregando o catálogo…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Catálogo">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
        <Botao texto="Voltar" aoTocar={aoVoltar} variante="secundario" />
      </Tela>
    );
  }

  return (
    <Tela
      titulo="Catálogo de exercícios"
      subtitulo={`${filtrados.length} exercício(s)`}
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Botao texto="← Voltar" aoTocar={aoVoltar} variante="secundario" />
      <TextInput
        style={styles.campo}
        value={busca}
        onChangeText={setBusca}
        placeholder="Buscar exercício…"
        placeholderTextColor={colors.muted}
        autoCapitalize="none"
      />
      <View style={styles.chips}>
        <Pressable
          style={[styles.chip, grupo === null && styles.chipAtivo]}
          onPress={() => setGrupo(null)}
        >
          <Text style={[styles.chipTexto, grupo === null && styles.chipTextoAtivo]}>Todos</Text>
        </Pressable>
        {grupos.map((g) => (
          <Pressable
            key={g}
            style={[styles.chip, grupo === g && styles.chipAtivo]}
            onPress={() => setGrupo(g)}
          >
            <Text style={[styles.chipTexto, grupo === g && styles.chipTextoAtivo]}>{g}</Text>
          </Pressable>
        ))}
      </View>
      {filtrados.length === 0 ? (
        <EstadoVazio
          titulo="Nada encontrado"
          texto="Nenhum exercício bate com essa busca/filtro. Limpe a busca para ver todos."
        />
      ) : (
        filtrados.map((exercicio) => (
          <Card key={exercicio.slug} style={styles.item}>
            {exercicio.gif_url ? (
              <Image
                source={{ uri: exercicio.gif_url }}
                style={styles.gif}
                contentFit="cover"
                cachePolicy="memory-disk"
              />
            ) : (
              <View style={[styles.gif, styles.gifVazio]}>
                <Text style={styles.gifVazioTexto}>W</Text>
              </View>
            )}
            <View style={styles.texto}>
              <Text style={styles.nome}>{exercicio.nome}</Text>
              <Text style={ui.muted}>
                {exercicio.grupo}
                {exercicio.equipamento ? ` · ${exercicio.equipamento}` : ''}
                {exercicio.nivel ? ` · ${exercicio.nivel}` : ''}
              </Text>
              {exercicio.instrucoes ? (
                <Text style={ui.muted} numberOfLines={3}>
                  {exercicio.instrucoes}
                </Text>
              ) : null}
            </View>
          </Card>
        ))
      )}
    </Tela>
  );
}

const styles = StyleSheet.create({
  campo: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    color: colors.text,
    fontSize: 16,
    minHeight: 52,
    paddingHorizontal: spacing.md,
  },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs },
  chip: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    minHeight: 44,
    justifyContent: 'center',
  },
  chipAtivo: { backgroundColor: colors.accent, borderColor: colors.accent },
  chipTexto: { color: colors.text, fontWeight: '700' },
  chipTextoAtivo: { color: colors.onAccent },
  item: { flexDirection: 'row', alignItems: 'center' },
  gif: { width: 80, height: 80, borderRadius: radius.sm, backgroundColor: colors.surfaceAlt },
  gifVazio: { alignItems: 'center', justifyContent: 'center' },
  gifVazioTexto: { color: colors.accent, fontSize: 30, fontWeight: '900' },
  texto: { flex: 1, gap: 2 },
  nome: { color: colors.text, fontSize: 16, fontWeight: '700' },
});
