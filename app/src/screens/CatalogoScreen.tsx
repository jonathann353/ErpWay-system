import React, { useCallback, useMemo, useState } from 'react';
import {
  FlatList,
  Modal,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { Image } from 'expo-image';
import { api } from '../api/client';
import type { CatalogoExercicio } from '../api/types';
import {
  Botao,
  Carregando,
  Chip,
  Entrada,
  EstadoErro,
  EstadoVazio,
  Pressionavel,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';

export default function CatalogoScreen({ aoVoltar }: { aoVoltar: () => void }) {
  const buscar = useCallback((forcar: boolean) => api.catalogo(forcar), []);
  const { dados, carregando, atualizando, erro, recarregar } = useDados(buscar);
  const [busca, setBusca] = useState('');
  const [grupo, setGrupo] = useState<string | null>(null);
  const [selecionado, setSelecionado] = useState<CatalogoExercicio | null>(null);

  const grupos = useMemo(
    () =>
      Array.from(new Set((dados ?? []).map((e) => e.grupo).filter(Boolean))).sort(),
    [dados],
  );
  const filtrados = useMemo(() => {
    const termo = busca
      .trim()
      .toLowerCase()
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '');
    return (dados ?? []).filter((e) => {
      const alvo = `${e.nome} ${e.grupo} ${e.equipamento ?? ''}`
        .toLowerCase()
        .normalize('NFD')
        .replace(/[̀-ͯ]/g, '');
      return (!grupo || e.grupo === grupo) && (!termo || alvo.includes(termo));
    });
  }, [dados, busca, grupo]);

  if (carregando) return <Carregando texto="Carregando o catálogo…" />;
  if (erro || !dados) {
    return (
      <View style={styles.tela}>
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
        <Botao texto="Voltar" aoTocar={aoVoltar} variante="secundario" />
      </View>
    );
  }

  return (
    <View style={styles.tela}>
      <Entrada>
        <View style={styles.topo}>
          <Pressable onPress={aoVoltar} hitSlop={12} accessibilityLabel="Voltar">
            <Text style={styles.voltar}>‹</Text>
          </Pressable>
          <View style={styles.topoTexto}>
            <Text style={styles.titulo}>Catálogo</Text>
            <Text style={ui.muted}>{filtrados.length} exercício(s) com GIF</Text>
          </View>
        </View>
        <View style={styles.buscaCaixa}>
          <Text style={styles.buscaIcone}>⌕</Text>
          <TextInput
            style={styles.busca}
            value={busca}
            onChangeText={setBusca}
            placeholder="Buscar exercício, grupo ou equipamento…"
            placeholderTextColor={colors.mutedFraco}
            autoCapitalize="none"
            returnKeyType="search"
          />
          {busca ? (
            <Pressable onPress={() => setBusca('')} hitSlop={10}>
              <Text style={styles.limpar}>✕</Text>
            </Pressable>
          ) : null}
        </View>
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.chips}
        >
          <Chip texto="Todos" ativo={grupo === null} aoTocar={() => setGrupo(null)} />
          {grupos.map((g) => (
            <Chip
              key={g}
              texto={g}
              ativo={grupo === g}
              aoTocar={() => setGrupo(grupo === g ? null : g)}
            />
          ))}
        </ScrollView>
      </Entrada>

      <FlatList
        data={filtrados}
        keyExtractor={(e) => e.slug}
        numColumns={2}
        columnWrapperStyle={styles.colunas}
        contentContainerStyle={styles.grade}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl
            refreshing={atualizando}
            onRefresh={() => void recarregar(true)}
            tintColor={colors.accent}
            colors={[colors.accent]}
            progressBackgroundColor={colors.surfaceAlt}
          />
        }
        ListEmptyComponent={
          <EstadoVazio
            icone="⌕"
            titulo="Nada encontrado"
            texto="Nenhum exercício bate com essa busca. Limpe o filtro para ver todos."
          />
        }
        renderItem={({ item, index }) => (
          <Entrada atraso={Math.min(index, 8) * 45} style={styles.celula}>
            <Pressionavel aoTocar={() => setSelecionado(item)}>
              <View style={styles.cartao}>
                {item.gif_url ? (
                  <Image
                    source={{ uri: item.gif_url }}
                    style={styles.gif}
                    contentFit="cover"
                    cachePolicy="memory-disk"
                    transition={180}
                  />
                ) : (
                  <View style={[styles.gif, styles.gifVazio]}>
                    <Text style={styles.gifVazioTexto}>W</Text>
                  </View>
                )}
                <View style={styles.cartaoTexto}>
                  <Text style={styles.nome} numberOfLines={2}>
                    {item.nome}
                  </Text>
                  <Text style={styles.meta} numberOfLines={1}>
                    {item.grupo}
                    {item.equipamento ? ` · ${item.equipamento}` : ''}
                  </Text>
                </View>
              </View>
            </Pressionavel>
          </Entrada>
        )}
      />

      <Modal
        visible={selecionado !== null}
        animationType="slide"
        transparent
        onRequestClose={() => setSelecionado(null)}
      >
        <Pressable style={styles.folhaFundo} onPress={() => setSelecionado(null)}>
          <Pressable style={styles.folha} onPress={() => undefined}>
            <View style={styles.alca} />
            {selecionado ? (
              <>
                {selecionado.gif_url ? (
                  <Image
                    source={{ uri: selecionado.gif_url }}
                    style={styles.gifGrande}
                    contentFit="cover"
                    cachePolicy="memory-disk"
                    transition={200}
                  />
                ) : null}
                <Text style={styles.folhaTitulo}>{selecionado.nome}</Text>
                <View style={styles.selos}>
                  {[selecionado.grupo, selecionado.equipamento, selecionado.nivel]
                    .filter(Boolean)
                    .map((selo) => (
                      <View key={String(selo)} style={styles.selo}>
                        <Text style={styles.seloTexto}>{selo}</Text>
                      </View>
                    ))}
                </View>
                {selecionado.instrucoes ? (
                  <Text style={ui.muted}>{selecionado.instrucoes}</Text>
                ) : null}
                <Botao
                  texto="Fechar"
                  aoTocar={() => setSelecionado(null)}
                  variante="secundario"
                />
              </>
            ) : null}
          </Pressable>
        </Pressable>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  tela: {
    flex: 1,
    backgroundColor: colors.bg,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.lg,
    gap: spacing.md,
  },
  topo: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  voltar: { color: colors.text, fontSize: 38, fontWeight: '300', lineHeight: 40 },
  topoTexto: { flex: 1 },
  titulo: { color: colors.text, fontSize: 30, fontWeight: '900', letterSpacing: -0.5 },
  buscaCaixa: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
    minHeight: 54,
    marginTop: spacing.md,
  },
  buscaIcone: { color: colors.accent, fontSize: 22, fontWeight: '900' },
  busca: { flex: 1, color: colors.text, fontSize: 16 },
  limpar: { color: colors.muted, fontSize: 16, fontWeight: '800' },
  chips: { gap: spacing.xs, paddingVertical: spacing.sm, paddingRight: spacing.md },
  grade: { paddingBottom: 120, gap: spacing.sm },
  colunas: { gap: spacing.sm },
  celula: { flex: 1 },
  cartao: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.lg,
    overflow: 'hidden',
  },
  gif: { width: '100%', height: 150, backgroundColor: colors.surfaceAlt },
  gifVazio: { alignItems: 'center', justifyContent: 'center' },
  gifVazioTexto: { color: colors.accent, fontSize: 38, fontWeight: '900' },
  cartaoTexto: { padding: spacing.sm, gap: 3, minHeight: 68 },
  nome: { color: colors.text, fontSize: 15, fontWeight: '800', lineHeight: 19 },
  meta: { color: colors.muted, fontSize: 12 },
  folhaFundo: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.72)',
    justifyContent: 'flex-end',
  },
  folha: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.xl,
    borderTopRightRadius: radius.xl,
    padding: spacing.md,
    paddingBottom: spacing.lg,
    gap: spacing.sm,
    maxHeight: '92%',
  },
  alca: {
    alignSelf: 'center',
    width: 44,
    height: 5,
    borderRadius: 3,
    backgroundColor: colors.border,
    marginBottom: spacing.xs,
  },
  gifGrande: {
    width: '100%',
    height: 320,
    borderRadius: radius.lg,
    backgroundColor: colors.surfaceAlt,
  },
  folhaTitulo: { color: colors.text, fontSize: 24, fontWeight: '900' },
  selos: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs },
  selo: {
    backgroundColor: colors.surfaceAlt,
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 6,
  },
  seloTexto: { color: colors.accent, fontWeight: '800', fontSize: 13 },
});
