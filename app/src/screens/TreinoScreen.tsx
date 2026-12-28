import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  FlatList,
  Modal,
  Pressable,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
} from 'react-native';
import { Image } from 'expo-image';
import { api } from '../api/client';
import type { ExercicioTreino, Treino } from '../api/types';
import {
  AnelProgresso,
  BarraProgresso,
  Botao,
  Card,
  Carregando,
  Chip,
  Entrada,
  EstadoErro,
  EstadoVazio,
  Pressionavel,
  Secao,
  Tela,
  formatarData,
  styles as ui,
  useDados,
  vibrar,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';

function partesExercicio(e: ExercicioTreino): { rotulo: string; valor: string }[] {
  const partes: { rotulo: string; valor: string }[] = [];
  if (e.serie != null && e.serie !== '')
    partes.push({ rotulo: 'séries', valor: String(e.serie) });
  if (e.repeticoes != null && e.repeticoes !== '')
    partes.push({ rotulo: 'repetições', valor: String(e.repeticoes) });
  if (e.carga != null && e.carga !== '')
    partes.push({ rotulo: 'carga', valor: String(e.carga) });
  if (e.intervalo != null && e.intervalo !== '')
    partes.push({ rotulo: 'descanso', valor: String(e.intervalo) });
  return partes;
}

function detalheExercicio(e: ExercicioTreino): string {
  return partesExercicio(e)
    .map((p) => `${p.valor} ${p.rotulo}`)
    .join(' · ');
}

function segundosDescanso(e: ExercicioTreino): number {
  const numero = Number(String(e.intervalo ?? '').replace(/[^0-9]/g, ''));
  return Number.isFinite(numero) && numero >= 10 && numero <= 600 ? numero : 60;
}

function GifExercicio({
  exercicio,
  altura,
}: {
  exercicio: ExercicioTreino;
  altura: number;
}) {
  if (!exercicio.gif_url) {
    return (
      <View style={[styles.gifVazio, { height: altura }]}>
        <Text style={styles.gifVazioTexto}>W</Text>
        <Text style={ui.muted}>GIF em breve</Text>
      </View>
    );
  }
  return (
    <Image
      source={{ uri: exercicio.gif_url }}
      style={[styles.gif, { height: altura }]}
      contentFit="cover"
      cachePolicy="memory-disk"
      transition={220}
    />
  );
}

function Descanso({
  total,
  aoTerminar,
  aoPular,
}: {
  total: number;
  aoTerminar: () => void;
  aoPular: () => void;
}) {
  const [restante, setRestante] = useState(total);
  const [duracao, setDuracao] = useState(total);
  const terminou = useRef(false);

  useEffect(() => {
    const relogio = setInterval(
      () => setRestante((r) => Math.max(0, r - 1)),
      1000,
    );
    return () => clearInterval(relogio);
  }, []);

  useEffect(() => {
    if (restante === 0 && !terminou.current) {
      terminou.current = true;
      vibrar([0, 180, 90, 180]);
      aoTerminar();
    }
  }, [restante, aoTerminar]);

  const minutos = Math.floor(restante / 60);
  const segundos = String(restante % 60).padStart(2, '0');
  return (
    <View style={styles.descanso}>
      <Text style={styles.descansoTitulo}>Descanso</Text>
      <AnelProgresso
        percentual={duracao > 0 ? (restante / duracao) * 100 : 0}
        tamanho={150}
        espessura={12}
      >
        <Text style={styles.descansoTempo}>
          {minutos}:{segundos}
        </Text>
        <Text style={styles.descansoRotulo}>respire</Text>
      </AnelProgresso>
      <View style={styles.linhaCentro}>
        <Chip
          texto="+15s"
          aoTocar={() => {
            setRestante((r) => r + 15);
            setDuracao((d) => d + 15);
          }}
        />
        <Chip texto="Pular descanso ›" ativo aoTocar={aoPular} />
      </View>
    </View>
  );
}

export default function TreinoScreen({
  aoAbrirCatalogo,
}: {
  aoAbrirCatalogo: () => void;
}) {
  const buscar = useCallback((forcar: boolean) => api.treinos(forcar), []);
  const { dados, setDados, carregando, atualizando, erro, recarregar } =
    useDados(buscar);
  const [treinoAberto, setTreinoAberto] = useState<number | null>(null);
  const [indice, setIndice] = useState(0);
  const [descansando, setDescansando] = useState<number | null>(null);
  const [concluindo, setConcluindo] = useState<number | null>(null);

  const treinoAtual =
    treinoAberto === null
      ? null
      : (dados ?? []).find((t) => t.cod_treino === treinoAberto) ?? null;
  const exercicioAtual = treinoAtual?.exercicios[indice] ?? null;

  // Exercicio a exercicio paginado na horizontal: arrastar o
  // card para o lado passa para o proximo (paging nativo), e
  // botoes/segmentos rolam a lista ate a pagina. O PanResponder
  // anterior disputava o gesto com o deslize de abas e com os
  // botoes, e na pratica so o botao avancava.
  const { width: larguraTela } = useWindowDimensions();
  const larguraPagina = Math.max(280, larguraTela - spacing.md * 2);
  const listaRef = useRef<FlatList<ExercicioTreino>>(null);

  const irPara = useCallback(
    (novo: number) => {
      if (!treinoAtual) return;
      const limitado = Math.max(
        0,
        Math.min(treinoAtual.exercicios.length - 1, novo),
      );
      if (limitado !== indice) {
        vibrar(12);
        setIndice(limitado);
      }
      listaRef.current?.scrollToIndex({
        index: limitado,
        animated: true,
      });
    },
    [treinoAtual, indice],
  );

  function aoDeslizarExercicio(
    evento: NativeSyntheticEvent<NativeScrollEvent>,
  ) {
    const novo = Math.round(
      evento.nativeEvent.contentOffset.x / larguraPagina,
    );
    if (novo !== indice) {
      vibrar(12);
      setIndice(novo);
    }
  }

  function abrirTreino(treino: Treino, comecarEm = 0) {
    const primeiroPendente = treino.exercicios.findIndex((e) => !e.concluido);
    setTreinoAberto(treino.cod_treino);
    setIndice(
      comecarEm > 0
        ? comecarEm
        : primeiroPendente >= 0
          ? primeiroPendente
          : 0,
    );
    setDescansando(null);
  }

  function confirmarConclusao(exercicio: ExercicioTreino) {
    Alert.alert(
      'Concluir exercício?',
      `"${exercicio.nome_exercicio}" será marcado como concluído e não poderá ser desmarcado.`,
      [
        { text: 'Cancelar', style: 'cancel' },
        { text: 'Concluir', onPress: () => void concluir(exercicio) },
      ],
    );
  }

  async function concluir(exercicio: ExercicioTreino) {
    setConcluindo(exercicio.cod_exercicio);
    try {
      await api.concluirExercicio(exercicio.cod_exercicio);
      vibrar([0, 70, 60, 120]);
      const atualizados = (dados ?? []).map((treino) => ({
        ...treino,
        exercicios: treino.exercicios.map((e) =>
          e.cod_exercicio === exercicio.cod_exercicio
            ? { ...e, concluido: true }
            : e,
        ),
      }));
      setDados(atualizados);
      const treino = atualizados.find((t) => t.cod_treino === treinoAberto);
      const restaPendente = treino?.exercicios.some((e) => !e.concluido);
      if (restaPendente) {
        setDescansando(segundosDescanso(exercicio));
      }
    } catch (e) {
      Alert.alert(
        'Não foi possível concluir',
        e instanceof Error ? e.message : 'Tente de novo.',
      );
    } finally {
      setConcluindo(null);
    }
  }

  function fimDoDescanso() {
    setDescansando(null);
    if (!treinoAtual) return;
    const proximo = treinoAtual.exercicios.findIndex(
      (e, i) => i > indice && !e.concluido,
    );
    const qualquer = treinoAtual.exercicios.findIndex((e) => !e.concluido);
    irPara(proximo >= 0 ? proximo : qualquer >= 0 ? qualquer : indice);
  }

  if (carregando) return <Carregando texto="Carregando seu treino…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Treino">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }

  const todosFeitos =
    treinoAtual !== null &&
    treinoAtual.exercicios.length > 0 &&
    treinoAtual.exercicios.every((e) => e.concluido);

  return (
    <Tela
      titulo="Meu treino"
      subtitulo="Toque em treinar e siga exercício a exercício"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
      direita={
        <Pressionavel aoTocar={aoAbrirCatalogo} rotulo="Catálogo de exercícios">
          <View style={styles.botaoCatalogo}>
            <Text style={styles.botaoCatalogoTexto}>▦</Text>
          </View>
        </Pressionavel>
      }
    >
      {dados.length === 0 ? (
        <EstadoVazio
          icone="🏋"
          titulo="Nenhum treino ativo"
          texto="Quando seu instrutor montar seu treino, ele aparece aqui."
        />
      ) : (
        dados.map((treino: Treino, ordem) => {
          const total = treino.exercicios.length;
          const feitos = treino.exercicios.filter((e) => e.concluido).length;
          const percentual = total > 0 ? (feitos / total) * 100 : 0;
          return (
            <Entrada key={treino.cod_treino} atraso={ordem * 80}>
              <Card destaque style={styles.treinoHero}>
                <AnelProgresso percentual={percentual} tamanho={104} espessura={11}>
                  <Text style={styles.anelValor}>{Math.round(percentual)}%</Text>
                  <Text style={styles.anelRotulo}>
                    {feitos}/{total}
                  </Text>
                </AnelProgresso>
                <View style={styles.treinoHeroTexto}>
                  <Text style={styles.treinoTitulo}>{treino.tipo_treino}</Text>
                  {treino.objetivo ? (
                    <Text style={ui.muted}>{treino.objetivo}</Text>
                  ) : null}
                  <Text style={styles.validade}>
                    {formatarData(treino.data_inicio)} até{' '}
                    {formatarData(treino.data_final)}
                    {treino.validade_status ? ` · ${treino.validade_status}` : ''}
                  </Text>
                  <Botao
                    texto={
                      feitos === total && total > 0
                        ? '✓ Treino concluído'
                        : feitos > 0
                          ? '▶  Continuar treino'
                          : '▶  Começar treino'
                    }
                    aoTocar={() => abrirTreino(treino)}
                  />
                </View>
              </Card>

              <Secao titulo="Exercícios" />
              <View style={styles.lista}>
                {treino.exercicios.map((exercicio, i) => (
                  <Pressionavel
                    key={exercicio.cod_exercicio}
                    aoTocar={() => abrirTreino(treino, i)}
                  >
                    <Card style={styles.exercicio}>
                      {exercicio.gif_url ? (
                        <Image
                          source={{ uri: exercicio.gif_url }}
                          style={styles.gifPequeno}
                          contentFit="cover"
                          cachePolicy="memory-disk"
                          transition={180}
                        />
                      ) : (
                        <View style={[styles.gifPequeno, styles.gifVazioMini]}>
                          <Text style={styles.gifVazioTexto}>W</Text>
                        </View>
                      )}
                      <View style={styles.exercicioTexto}>
                        <Text style={styles.exercicioNome} numberOfLines={2}>
                          {exercicio.nome_exercicio}
                        </Text>
                        <Text style={ui.muted} numberOfLines={1}>
                          {detalheExercicio(exercicio) || 'Sem detalhes'}
                        </Text>
                      </View>
                      <View
                        style={[
                          styles.marca,
                          exercicio.concluido && styles.marcaFeita,
                        ]}
                      >
                        <Text
                          style={[
                            styles.marcaTexto,
                            exercicio.concluido && styles.marcaTextoFeita,
                          ]}
                        >
                          {exercicio.concluido ? '✓' : i + 1}
                        </Text>
                      </View>
                    </Card>
                  </Pressionavel>
                ))}
              </View>
            </Entrada>
          );
        })
      )}

      <Modal
        visible={treinoAtual !== null}
        animationType="slide"
        onRequestClose={() => setTreinoAberto(null)}
      >
        <View style={styles.player}>
          {treinoAtual ? (
            <>
              <View style={styles.playerTopo}>
                <Pressable
                  onPress={() => setTreinoAberto(null)}
                  hitSlop={12}
                  accessibilityLabel="Fechar treino"
                >
                  <Text style={styles.fechar}>⌄</Text>
                </Pressable>
                <View style={styles.playerTituloCaixa}>
                  <Text style={styles.playerTitulo} numberOfLines={1}>
                    {treinoAtual.tipo_treino}
                  </Text>
                  <Text style={styles.playerSubtitulo}>
                    {treinoAtual.exercicios.filter((e) => e.concluido).length} de{' '}
                    {treinoAtual.exercicios.length} concluídos
                  </Text>
                </View>
                <Text style={styles.playerContador}>
                  {indice + 1}/{treinoAtual.exercicios.length}
                </Text>
              </View>

              <View style={styles.segmentos}>
                {treinoAtual.exercicios.map((e, i) => (
                  <Pressable
                    key={e.cod_exercicio}
                    style={styles.segmentoToque}
                    onPress={() => irPara(i)}
                  >
                    <View
                      style={[
                        styles.segmento,
                        e.concluido && styles.segmentoFeito,
                        i === indice && !e.concluido && styles.segmentoAtual,
                      ]}
                    />
                  </Pressable>
                ))}
              </View>

              {todosFeitos && descansando === null ? (
                <View style={styles.celebracao}>
                  <Text style={styles.celebracaoIcone}>🏆</Text>
                  <Text style={styles.celebracaoTitulo}>Treino concluído!</Text>
                  <Text style={[ui.muted, styles.celebracaoTexto]}>
                    Todos os exercícios foram marcados. Bom descanso, você
                    mandou bem.
                  </Text>
                  <Botao
                    texto="Voltar"
                    aoTocar={() => setTreinoAberto(null)}
                  />
                </View>
              ) : exercicioAtual ? (
                <View style={styles.playerCorpo}>
                  <FlatList
                    ref={listaRef}
                    data={treinoAtual.exercicios}
                    keyExtractor={(e) => String(e.cod_exercicio)}
                    horizontal
                    pagingEnabled
                    snapToInterval={larguraPagina}
                    decelerationRate="fast"
                    showsHorizontalScrollIndicator={false}
                    initialScrollIndex={indice}
                    getItemLayout={(_dados, i) => ({
                      length: larguraPagina,
                      offset: larguraPagina * i,
                      index: i,
                    })}
                    onMomentumScrollEnd={aoDeslizarExercicio}
                    style={styles.paginas}
                    renderItem={({ item: exercicio, index: i }) => (
                      <View
                        style={[styles.pagina, { width: larguraPagina }]}
                      >
                        <View style={styles.gifCaixa}>
                          <GifExercicio exercicio={exercicio} altura={330} />
                          <View style={styles.gifSelo}>
                            <Text style={styles.gifSeloTexto}>
                              {exercicio.concluido
                                ? '✓ Concluído'
                                : `Exercício ${i + 1}`}
                            </Text>
                          </View>
                          <Text style={styles.dicaSwipe}>‹ deslize ›</Text>
                        </View>

                        <Text style={styles.exercicioGrande}>
                          {exercicio.nome_exercicio}
                        </Text>

                        <View style={styles.metricas}>
                          {partesExercicio(exercicio).map((parte) => (
                            <View key={parte.rotulo} style={styles.metrica}>
                              <Text style={styles.metricaValor}>
                                {parte.valor}
                              </Text>
                              <Text style={styles.metricaRotulo}>
                                {parte.rotulo}
                              </Text>
                            </View>
                          ))}
                        </View>

                        {exercicio.observacao ? (
                          <Text style={ui.muted}>
                            Observação: {exercicio.observacao}
                          </Text>
                        ) : null}
                        {exercicio.gif_instrucao ? (
                          <Text style={styles.dica}>
                            💡 {exercicio.gif_instrucao}
                          </Text>
                        ) : null}
                      </View>
                    )}
                  />

                  <View style={styles.playerAcoes}>
                    <Pressable
                      style={[styles.seta, indice === 0 && styles.setaInativa]}
                      onPress={() => irPara(indice - 1)}
                      disabled={indice === 0}
                      accessibilityLabel="Exercício anterior"
                    >
                      <Text style={styles.setaTexto}>‹</Text>
                    </Pressable>
                    <View style={styles.acaoPrincipal}>
                      {exercicioAtual.concluido ? (
                        <Botao
                          texto={
                            indice < treinoAtual.exercicios.length - 1
                              ? 'Próximo exercício ›'
                              : '✓ Concluído'
                          }
                          aoTocar={() => irPara(indice + 1)}
                          variante="secundario"
                        />
                      ) : (
                        <Botao
                          texto="✓ Concluir exercício"
                          aoTocar={() => confirmarConclusao(exercicioAtual)}
                          carregando={concluindo === exercicioAtual.cod_exercicio}
                        />
                      )}
                    </View>
                    <Pressable
                      style={[
                        styles.seta,
                        indice >= treinoAtual.exercicios.length - 1 &&
                          styles.setaInativa,
                      ]}
                      onPress={() => irPara(indice + 1)}
                      disabled={indice >= treinoAtual.exercicios.length - 1}
                      accessibilityLabel="Próximo exercício"
                    >
                      <Text style={styles.setaTexto}>›</Text>
                    </Pressable>
                  </View>
                  <BarraProgresso
                    percentual={
                      treinoAtual.exercicios.length > 0
                        ? (treinoAtual.exercicios.filter((e) => e.concluido)
                            .length /
                            treinoAtual.exercicios.length) *
                          100
                        : 0
                    }
                    altura={6}
                  />
                </View>
              ) : null}

              {descansando !== null ? (
                <View style={styles.descansoFundo}>
                  <Descanso
                    total={descansando}
                    aoTerminar={fimDoDescanso}
                    aoPular={fimDoDescanso}
                  />
                </View>
              ) : null}
            </>
          ) : null}
        </View>
      </Modal>
    </Tela>
  );
}

const styles = StyleSheet.create({
  botaoCatalogo: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  botaoCatalogoTexto: { color: colors.accent, fontSize: 20, fontWeight: '900' },
  treinoHero: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  anelValor: { color: colors.text, fontSize: 24, fontWeight: '900' },
  anelRotulo: { color: colors.muted, fontSize: 11, fontWeight: '700' },
  treinoHeroTexto: { flex: 1, gap: spacing.sm },
  treinoTitulo: { color: colors.text, fontSize: 22, fontWeight: '900' },
  validade: { color: colors.mutedFraco, fontSize: 13 },
  lista: { gap: spacing.sm },
  exercicio: { flexDirection: 'row', alignItems: 'center', padding: spacing.sm },
  gifPequeno: {
    width: 76,
    height: 76,
    borderRadius: radius.sm,
    backgroundColor: colors.surfaceAlt,
  },
  gifVazioMini: { alignItems: 'center', justifyContent: 'center' },
  gifVazioTexto: { color: colors.accent, fontSize: 28, fontWeight: '900' },
  exercicioTexto: { flex: 1, gap: 3 },
  exercicioNome: { color: colors.text, fontSize: 16, fontWeight: '800' },
  marca: {
    width: 34,
    height: 34,
    borderRadius: 17,
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  marcaFeita: { backgroundColor: colors.success, borderColor: colors.success },
  marcaTexto: { color: colors.muted, fontWeight: '900' },
  marcaTextoFeita: { color: '#062B16' },
  player: { flex: 1, backgroundColor: colors.bg, paddingTop: spacing.lg },
  playerTopo: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    paddingHorizontal: spacing.md,
  },
  fechar: { color: colors.text, fontSize: 34, fontWeight: '300', lineHeight: 36 },
  playerTituloCaixa: { flex: 1 },
  playerTitulo: { color: colors.text, fontSize: 19, fontWeight: '900' },
  playerSubtitulo: { color: colors.muted, fontSize: 13 },
  playerContador: { color: colors.accent, fontSize: 16, fontWeight: '900' },
  segmentos: {
    flexDirection: 'row',
    gap: 5,
    paddingHorizontal: spacing.md,
    marginTop: spacing.md,
  },
  segmentoToque: { flex: 1, paddingVertical: 8 },
  segmento: { height: 5, borderRadius: 3, backgroundColor: colors.surfaceAlt },
  segmentoFeito: { backgroundColor: colors.success },
  segmentoAtual: { backgroundColor: colors.accent },
  playerCorpo: {
    flex: 1,
    paddingHorizontal: spacing.md,
    paddingBottom: spacing.lg,
    gap: spacing.md,
  },
  paginas: { flexGrow: 0 },
  pagina: { gap: spacing.md, paddingRight: 0 },
  gifCaixa: { borderRadius: radius.lg, overflow: 'hidden' },
  gif: { width: '100%', backgroundColor: colors.surfaceAlt },
  gifVazio: {
    width: '100%',
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.sm,
  },
  gifSelo: {
    position: 'absolute',
    left: spacing.sm,
    top: spacing.sm,
    backgroundColor: 'rgba(10,10,12,0.78)',
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 6,
  },
  gifSeloTexto: { color: colors.accent, fontWeight: '800', fontSize: 13 },
  dicaSwipe: {
    position: 'absolute',
    right: spacing.sm,
    bottom: spacing.sm,
    color: colors.text,
    backgroundColor: 'rgba(10,10,12,0.62)',
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 5,
    fontSize: 12,
    fontWeight: '700',
    overflow: 'hidden',
  },
  exercicioGrande: {
    color: colors.text,
    fontSize: 27,
    fontWeight: '900',
    letterSpacing: -0.4,
  },
  metricas: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  metrica: {
    flexGrow: 1,
    flexBasis: '22%',
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    paddingVertical: spacing.sm,
    alignItems: 'center',
    gap: 1,
  },
  metricaValor: { color: colors.accent, fontSize: 20, fontWeight: '900' },
  metricaRotulo: { color: colors.muted, fontSize: 12, fontWeight: '700' },
  dica: { color: colors.muted, fontSize: 15, lineHeight: 21 },
  playerAcoes: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: 'auto' },
  acaoPrincipal: { flex: 1 },
  seta: {
    width: 54,
    height: 56,
    borderRadius: radius.md,
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  setaInativa: { opacity: 0.35 },
  setaTexto: { color: colors.text, fontSize: 30, fontWeight: '300' },
  celebracao: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.lg,
    gap: spacing.md,
  },
  celebracaoIcone: { fontSize: 72 },
  celebracaoTitulo: { color: colors.text, fontSize: 30, fontWeight: '900' },
  celebracaoTexto: { textAlign: 'center' },
  descansoFundo: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(5,5,7,0.92)',
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.lg,
  },
  descanso: { alignItems: 'center', gap: spacing.lg },
  descansoTitulo: {
    color: colors.text,
    fontSize: 15,
    fontWeight: '900',
    letterSpacing: 3,
    textTransform: 'uppercase',
  },
  descansoTempo: { color: colors.text, fontSize: 42, fontWeight: '900' },
  descansoRotulo: { color: colors.muted, fontSize: 13, fontWeight: '700' },
  linhaCentro: { flexDirection: 'row', gap: spacing.sm },
});
