import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  FlatList,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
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
  Dialogo,
  type DialogoDados,
  Entrada,
  EstadoErro,
  EstadoVazio,
  GraficoLinha,
  Pressionavel,
  Secao,
  Selo,
  Tela,
  formatarData,
  styles as ui,
  useDados,
  vibrar,
} from '../components/ui';
import { cargasDoTreino } from '../lib/derivados';
import { colors, radius, spacing } from '../theme';


const DIAS_SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];
const MESES = [
  'jan', 'fev', 'mar', 'abr', 'mai', 'jun',
  'jul', 'ago', 'set', 'out', 'nov', 'dez',
];

function dataDoTreino(treino: Treino): Date | null {
  const bruto = treino.data_inicio;
  if (!bruto) return null;
  const data = new Date(
    bruto.length === 10 ? `${bruto}T12:00:00` : bruto,
  );
  return Number.isNaN(data.getTime()) ? null : data;
}

function semAcento(texto: string): string {
  return texto
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '');
}

function percentualTreino(treino: Treino): number {
  const total = treino.exercicios.length;
  if (total === 0) return 0;
  return Math.round(
    (treino.exercicios.filter((e) => e.concluido).length / total) * 100,
  );
}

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


/**
 * Timer de descanso da previa: numero grande MM:SS, chips
 * 30/60/90, iniciar/pausar/zerar e vibra ao zerar.
 */
function TimerDescanso() {
  const [duracao, setDuracao] = useState(60);
  const [restante, setRestante] = useState(60);
  const [rodando, setRodando] = useState(false);

  useEffect(() => {
    if (!rodando) return;
    const relogio = setInterval(
      () => setRestante((r) => Math.max(0, r - 1)),
      1000,
    );
    return () => clearInterval(relogio);
  }, [rodando]);

  useEffect(() => {
    if (rodando && restante === 0) {
      setRodando(false);
      vibrar([0, 220, 90, 220, 90, 320]);
    }
  }, [rodando, restante]);

  const mm = String(Math.floor(restante / 60)).padStart(2, '0');
  const ss = String(restante % 60).padStart(2, '0');
  return (
    <Card style={styles.timerCard}>
      <View style={styles.timerTopo}>
        <Text style={styles.timerTitulo}>Descanso</Text>
        <Selo texto={rodando ? 'contando' : restante === 0 ? 'tempo!' : 'pronto'} tom={restante === 0 ? 'verde' : 'neutro'} />
      </View>
      <Text style={styles.timerNumero}>
        {mm}:{ss}
      </Text>
      <View style={styles.timerChips}>
        {[30, 60, 90].map((segundos) => (
          <Chip
            key={segundos}
            texto={`${segundos}s`}
            ativo={duracao === segundos}
            aoTocar={() => {
              setDuracao(segundos);
              setRestante(segundos);
              setRodando(false);
            }}
          />
        ))}
      </View>
      <View style={styles.timerAcoes}>
        <View style={styles.timerAcaoPrincipal}>
          <Botao
            texto={rodando ? 'Pausar' : restante === 0 ? '▶  Iniciar de novo' : '▶  Iniciar'}
            aoTocar={() => {
              if (!rodando && restante === 0) setRestante(duracao);
              setRodando((r) => !r);
            }}
          />
        </View>
        <View style={styles.timerAcao}>
          <Botao
            texto="Zerar"
            variante="secundario"
            aoTocar={() => {
              setRodando(false);
              setRestante(duracao);
            }}
          />
        </View>
      </View>
    </Card>
  );
}

export default function TreinoScreen({
  aoAbrirCatalogo,
}: {
  aoAbrirCatalogo: () => void;
}) {
  const buscar = useCallback(async (forcar: boolean) => {
    const inicio = await api.inicio(forcar);
    return {
      treinos: inicio.treinos ?? [],
      instrutor: inicio.eu.aluno.nome_instrutor ?? '',
    };
  }, []);
  const { dados, setDados, carregando, atualizando, erro, recarregar } =
    useDados(buscar);
  const [treinoAberto, setTreinoAberto] = useState<number | null>(null);
  const [indice, setIndice] = useState(0);
  const [descansando, setDescansando] = useState<number | null>(null);
  const [concluindo, setConcluindo] = useState<number | null>(null);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const [busca, setBusca] = useState('');
  const [filtro, setFiltro] = useState<'todos' | 'pendentes' | 'concluidos'>(
    'todos',
  );
  const [diaIndice, setDiaIndice] = useState(0);
  const [exercicioSheet, setExercicioSheet] = useState<{
    exercicio: ExercicioTreino;
    indice: number;
  } | null>(null);
  const [grupos, setGrupos] = useState<Record<string, string>>({});

  // Grupo muscular real vem do catalogo (pre-carregado em cache);
  // exercicio fora do catalogo simplesmente nao mostra musculo.
  useEffect(() => {
    let ativo = true;
    api
      .catalogo()
      .then((catalogo) => {
        if (!ativo) return;
        const mapa: Record<string, string> = {};
        for (const item of catalogo) {
          mapa[semAcento(item.nome)] = item.grupo;
        }
        setGrupos(mapa);
      })
      .catch(() => null);
    return () => {
      ativo = false;
    };
  }, []);
  const diaInicialRef = useRef(false);
  const diasRef = useRef<{
    scrollTo: (opcoes: { x: number; animated?: boolean }) => void;
  } | null>(null);
  const treinosRef = useRef<FlatList<Treino>>(null);

  // Calendario por dia: antigos a esquerda, proximos a direita.
  const ordenados = useMemo(
    () =>
      [...(dados?.treinos ?? [])].sort((a, b) => {
        const da = dataDoTreino(a)?.getTime() ?? 0;
        const db = dataDoTreino(b)?.getTime() ?? 0;
        return da - db || a.cod_treino - b.cod_treino;
      }),
    [dados],
  );
  const diaSeguro = Math.min(diaIndice, Math.max(ordenados.length - 1, 0));
  const treinoDia = ordenados[diaSeguro] ?? null;

  useEffect(() => {
    if (diaInicialRef.current || ordenados.length === 0) return;
    diaInicialRef.current = true;
    const hoje = new Date();
    hoje.setHours(23, 59, 59, 999);
    let escolhido = 0;
    ordenados.forEach((treino, i) => {
      const data = dataDoTreino(treino);
      if (data && data.getTime() <= hoje.getTime()) escolhido = i;
    });
    setDiaIndice(escolhido);
    requestAnimationFrame(() => {
      treinosRef.current?.scrollToIndex({
        index: escolhido,
        animated: false,
      });
      diasRef.current?.scrollTo({
        x: Math.max(0, escolhido * 72 - 90),
        animated: false,
      });
    });
  }, [ordenados]);

  const exerciciosVisiveis = useMemo(() => {
    const termo = semAcento(busca.trim());
    return (treinoDia?.exercicios ?? [])
      .map((exercicio, indiceOriginal) => ({ exercicio, indiceOriginal }))
      .filter(({ exercicio }) => {
        if (filtro === 'pendentes' && exercicio.concluido) return false;
        if (filtro === 'concluidos' && !exercicio.concluido) return false;
        if (!termo) return true;
        return semAcento(
          `${exercicio.nome_exercicio} ${exercicio.observacao ?? ''}`,
        ).includes(termo);
      });
  }, [treinoDia, busca, filtro]);

  function irParaDia(novo: number, animado = true) {
    const limitado = Math.max(0, Math.min(ordenados.length - 1, novo));
    if (limitado !== diaSeguro) vibrar(12);
    setDiaIndice(limitado);
    treinosRef.current?.scrollToIndex({ index: limitado, animated: animado });
    diasRef.current?.scrollTo({
      x: Math.max(0, limitado * 72 - 90),
      animated: animado,
    });
  }

  const treinoAtual =
    treinoAberto === null
      ? null
      : (dados?.treinos ?? []).find((t) => t.cod_treino === treinoAberto) ?? null;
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
    setExercicioSheet(null);
    setDialogo({
      titulo: 'Concluir exercício?',
      mensagem: `"${exercicio.nome_exercicio}" será marcado como concluído e não poderá ser desmarcado.`,
      icone: '✓',
      textoCancelar: 'Cancelar',
      textoConfirmar: 'Concluir',
      aoConfirmar: () => {
        setDialogo(null);
        void concluir(exercicio);
      },
    });
  }

  function avisarJaConcluido(exercicio: ExercicioTreino) {
    setDialogo({
      titulo: 'Exercício já concluído',
      mensagem: `"${exercicio.nome_exercicio}" já está marcado como concluído. A conclusão é definitiva e não pode ser desmarcada.`,
      icone: '✓',
      somenteOk: true,
      textoConfirmar: 'Entendi',
    });
  }

  async function concluir(exercicio: ExercicioTreino) {
    setConcluindo(exercicio.cod_exercicio);
    try {
      await api.concluirExercicio(exercicio.cod_exercicio);
      vibrar([0, 70, 60, 120]);
      const atualizados = (dados?.treinos ?? []).map((treino) => ({
        ...treino,
        exercicios: treino.exercicios.map((e) =>
          e.cod_exercicio === exercicio.cod_exercicio
            ? { ...e, concluido: true }
            : e,
        ),
      }));
      setDados({ treinos: atualizados, instrutor: dados?.instrutor ?? '' });
      setExercicioSheet(null);
      const treino = atualizados.find((t) => t.cod_treino === treinoAberto);
      const restaPendente = treino?.exercicios.some((e) => !e.concluido);
      if (restaPendente) {
        setDescansando(segundosDescanso(exercicio));
      }
    } catch (e) {
      setDialogo({
        titulo: 'Não foi possível concluir',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠',
        perigo: true,
        somenteOk: true,
        textoConfirmar: 'Entendi',
      });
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
      titulo={treinoDia ? treinoDia.tipo_treino : 'Meu treino'}
      subtitulo={
        treinoDia
          ? [
              treinoDia.data_final
                ? `Válido até ${formatarData(treinoDia.data_final)}${treinoDia.validade_status ? ` · ${treinoDia.validade_status}` : ''}`
                : null,
              dados.instrutor ? `Instrutor: ${dados.instrutor}` : null,
            ]
              .filter(Boolean)
              .join(' · ') || 'Deslize entre os dias'
          : 'Deslize entre os dias e siga exercício a exercício'
      }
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
      {dados.treinos.length === 0 || !treinoDia ? (
        <EstadoVazio
          icone="🏋"
          titulo="Nenhum treino ativo"
          texto="Quando seu instrutor montar seu treino, ele aparece aqui."
        />
      ) : (
        <>
          {/* Faixa de dias: calendario visto por dia, com a
              porcentagem de cada treino logo abaixo do dia. */}
          <Entrada>
            <ScrollView
              ref={(instancia) => { diasRef.current = instancia; }}
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={styles.dias}
            >
              {ordenados.map((treino, i) => {
                const data = dataDoTreino(treino);
                const ativo = i === diaSeguro;
                const percentual = percentualTreino(treino);
                return (
                  <Pressable
                    key={treino.cod_treino}
                    onPress={() => irParaDia(i)}
                    accessibilityLabel={`Treino de ${
                      data ? formatarData(treino.data_inicio) : treino.tipo_treino
                    }, ${percentual}% concluído`}
                  >
                    <View style={[styles.dia, ativo && styles.diaAtivo]}>
                      <Text
                        style={[
                          styles.diaSemana,
                          ativo && styles.diaTextoAtivo,
                        ]}
                      >
                        {data ? DIAS_SEMANA[data.getDay()] : '—'}
                      </Text>
                      <Text
                        style={[
                          styles.diaNumero,
                          ativo && styles.diaTextoAtivo,
                        ]}
                      >
                        {data ? data.getDate() : '•'}
                      </Text>
                      <Text
                        style={[styles.diaMes, ativo && styles.diaTextoAtivo]}
                      >
                        {data ? MESES[data.getMonth()] : ''}
                      </Text>
                      <View
                        style={[
                          styles.diaPercentual,
                          percentual === 100 && styles.diaPercentualFeito,
                        ]}
                      >
                        <Text style={styles.diaPercentualTexto}>
                          {percentual}%
                        </Text>
                      </View>
                    </View>
                  </Pressable>
                );
              })}
            </ScrollView>
            <Text style={styles.dicaDias}>
              ‹ deslize para ver treinos antigos e próximos ›
            </Text>
          </Entrada>

          {/* Um treino por vez, deslizando para o lado. */}
          <FlatList
            ref={treinosRef}
            data={ordenados}
            keyExtractor={(t) => String(t.cod_treino)}
            horizontal
            pagingEnabled
            snapToInterval={larguraPagina}
            decelerationRate="fast"
            showsHorizontalScrollIndicator={false}
            getItemLayout={(_dados, i) => ({
              length: larguraPagina,
              offset: larguraPagina * i,
              index: i,
            })}
            onMomentumScrollEnd={(evento) => {
              const novo = Math.round(
                evento.nativeEvent.contentOffset.x / larguraPagina,
              );
              if (novo !== diaSeguro) {
                vibrar(12);
                setDiaIndice(
                  Math.max(0, Math.min(ordenados.length - 1, novo)),
                );
                diasRef.current?.scrollTo({
                  x: Math.max(0, novo * 72 - 90),
                  animated: true,
                });
              }
            }}
            style={styles.pagerTreinos}
            renderItem={({ item: treino }) => {
              const total = treino.exercicios.length;
              const feitos = treino.exercicios.filter(
                (e) => e.concluido,
              ).length;
              const percentual = percentualTreino(treino);
              const data = dataDoTreino(treino);
              return (
                <View style={{ width: larguraPagina }}>
                  <Card destaque style={styles.treinoHero}>
                    <View style={styles.treinoHeroTopo}>
                      <View style={styles.treinoHeroTexto}>
                        <Text style={styles.treinoData}>
                          {data
                            ? `${DIAS_SEMANA[data.getDay()]}, ${data.getDate()} de ${MESES[data.getMonth()]}`
                            : 'Treino'}
                        </Text>
                        <Selo
                          texto={
                            total > 0 && feitos >= total
                              ? '✓ Completo'
                              : `Faltam ${total - feitos} exercício(s)`
                          }
                          tom={total > 0 && feitos >= total ? 'verde' : 'amarelo'}
                        />
                        <Text style={styles.treinoTitulo}>
                          {feitos} de {total} exercícios
                        </Text>
                        {treino.objetivo ? (
                          <Text style={ui.muted}>{treino.objetivo}</Text>
                        ) : null}
                        <Text style={styles.validade}>
                          {formatarData(treino.data_inicio)} até{' '}
                          {formatarData(treino.data_final)}
                          {treino.validade_status
                            ? ` · ${treino.validade_status}`
                            : ''}
                        </Text>
                      </View>
                      <AnelProgresso
                        percentual={percentual}
                        tamanho={96}
                        espessura={10}
                      >
                        <Text style={styles.anelValor}>{percentual}%</Text>
                        <Text style={styles.anelRotulo}>
                          {feitos}/{total}
                        </Text>
                      </AnelProgresso>
                    </View>
                    <BarraProgresso percentual={percentual} altura={7} />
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
                  </Card>
                </View>
              );
            }}
          />

          <Entrada atraso={40}>
            <TimerDescanso />
          </Entrada>

          <Entrada atraso={60}>
            <View style={styles.buscaCaixa}>
              <Text style={styles.buscaIcone}>⌕</Text>
              <TextInput
                style={styles.busca}
                value={busca}
                onChangeText={setBusca}
                placeholder="Buscar exercício neste treino…"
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
              contentContainerStyle={styles.filtros}
            >
              <Chip
                texto="Todos"
                ativo={filtro === 'todos'}
                aoTocar={() => setFiltro('todos')}
              />
              <Chip
                texto="Pendentes"
                ativo={filtro === 'pendentes'}
                aoTocar={() => setFiltro('pendentes')}
              />
              <Chip
                texto="Concluídos"
                ativo={filtro === 'concluidos'}
                aoTocar={() => setFiltro('concluidos')}
              />
              <Chip texto="▦ Catálogo" aoTocar={aoAbrirCatalogo} />
            </ScrollView>
          </Entrada>

          <Secao
            titulo={`Exercícios · ${treinoDia.tipo_treino}`}
            acao={`${exerciciosVisiveis.length} de ${treinoDia.exercicios.length}`}
          />
          {exerciciosVisiveis.length === 0 ? (
            <EstadoVazio
              icone="⌕"
              titulo="Nenhum exercício encontrado"
              texto="Nada neste treino bate com a busca ou o filtro. Limpe para ver todos."
            />
          ) : (
            <View style={styles.lista}>
              {exerciciosVisiveis.map(({ exercicio, indiceOriginal }) => {
                const grupo = grupos[semAcento(exercicio.nome_exercicio)];
                return (
                  <Card key={exercicio.cod_exercicio} style={styles.exercicio}>
                    <Pressable
                      onPress={() =>
                        setExercicioSheet({ exercicio, indice: indiceOriginal })
                      }
                      accessibilityLabel={`Ver ${exercicio.nome_exercicio} ampliado`}
                    >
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
                    </Pressable>
                    <Pressable
                      style={styles.exercicioTexto}
                      onPress={() => abrirTreino(treinoDia, indiceOriginal)}
                      accessibilityLabel={`Abrir ${exercicio.nome_exercicio} no treino`}
                    >
                      <Text style={styles.exercicioNome} numberOfLines={2}>
                        {exercicio.nome_exercicio}
                      </Text>
                      <Text style={ui.muted} numberOfLines={1}>
                        {detalheExercicio(exercicio) || 'Sem detalhes'}
                      </Text>
                      {grupo ? (
                        <Text style={styles.musculo}>{grupo}</Text>
                      ) : null}
                      {exercicio.concluido ? (
                        <Text style={styles.feitoTexto}>✓ Concluído</Text>
                      ) : null}
                    </Pressable>
                    <Pressable
                      onPress={() =>
                        exercicio.concluido
                          ? avisarJaConcluido(exercicio)
                          : confirmarConclusao(exercicio)
                      }
                      accessibilityLabel={
                        exercicio.concluido
                          ? `${exercicio.nome_exercicio} já concluído`
                          : `Concluir ${exercicio.nome_exercicio}`
                      }
                      hitSlop={8}
                    >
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
                          {exercicio.concluido ? '✓' : indiceOriginal + 1}
                        </Text>
                      </View>
                    </Pressable>
                  </Card>
                );
              })}
            </View>
          )}
        </>
      )}

      {treinoDia &&
      cargasDoTreino(treinoDia).valores.some((v) => v !== null) ? (
        <Entrada atraso={120}>
          <Card>
            <Text style={styles.graficoTitulo}>Carga dos exercícios</Text>
            <GraficoLinha
              labels={cargasDoTreino(treinoDia).labels}
              valores={cargasDoTreino(treinoDia).valores}
              unidade=" kg"
              altura={140}
            />
            <Text style={styles.graficoLegenda}>
              Carga prescrita de cada exercício, na ordem da lista.
            </Text>
          </Card>
        </Entrada>
      ) : null}

      {diaSeguro < ordenados.length - 1 ? (
        <Botao
          texto="Ver próximo treino ›"
          variante="secundario"
          aoTocar={() => irParaDia(diaSeguro + 1)}
        />
      ) : null}

      {treinoAtual === null ? (
        <Dialogo
          dados={dialogo}
          aoFechar={() => setDialogo(null)}
          carregando={concluindo !== null}
        />
      ) : null}

      <Modal
        visible={exercicioSheet !== null}
        transparent
        animationType="slide"
        onRequestClose={() => setExercicioSheet(null)}
      >
        <View style={styles.sheetFundo}>
          <Pressable
            style={styles.sheetToqueFundo}
            onPress={() => setExercicioSheet(null)}
            accessibilityLabel="Fechar exercício"
          />
          {exercicioSheet ? (
            <View style={styles.sheet}>
              <View style={styles.sheetAlca} />
              <ScrollView showsVerticalScrollIndicator={false}>
                <View style={styles.sheetConteudo}>
                  <View style={styles.gifCaixa}>
                    <GifExercicio
                      exercicio={exercicioSheet.exercicio}
                      altura={280}
                    />
                    <View style={styles.gifSelo}>
                      <Text style={styles.gifSeloTexto}>
                        {exercicioSheet.exercicio.concluido
                          ? '✓ Concluído'
                          : `Exercício ${exercicioSheet.indice + 1}`}
                      </Text>
                    </View>
                  </View>
                  <Text style={styles.exercicioGrande}>
                    {exercicioSheet.exercicio.nome_exercicio}
                  </Text>
                  {grupos[semAcento(exercicioSheet.exercicio.nome_exercicio)] ? (
                    <Text style={styles.musculo}>
                      {grupos[semAcento(exercicioSheet.exercicio.nome_exercicio)]}
                    </Text>
                  ) : null}
                  <View style={styles.metricas}>
                    {partesExercicio(exercicioSheet.exercicio).map((parte) => (
                      <View key={parte.rotulo} style={styles.metrica}>
                        <Text style={styles.metricaValor}>{parte.valor}</Text>
                        <Text style={styles.metricaRotulo}>{parte.rotulo}</Text>
                      </View>
                    ))}
                  </View>
                  {exercicioSheet.exercicio.observacao ? (
                    <Text style={ui.muted}>
                      Observação: {exercicioSheet.exercicio.observacao}
                    </Text>
                  ) : null}
                  {exercicioSheet.exercicio.gif_instrucao ? (
                    <Text style={styles.dica}>
                      💡 {exercicioSheet.exercicio.gif_instrucao}
                    </Text>
                  ) : null}
                  {exercicioSheet.exercicio.concluido ? (
                    <Botao
                      texto="✓ Exercício concluído"
                      variante="secundario"
                      aoTocar={() =>
                        avisarJaConcluido(exercicioSheet.exercicio)
                      }
                    />
                  ) : (
                    <Botao
                      texto="✓ Concluir exercício"
                      carregando={
                        concluindo === exercicioSheet.exercicio.cod_exercicio
                      }
                      aoTocar={() =>
                        confirmarConclusao(exercicioSheet.exercicio)
                      }
                    />
                  )}
                  <Botao
                    texto="Fechar"
                    variante="secundario"
                    aoTocar={() => setExercicioSheet(null)}
                  />
                </View>
              </ScrollView>
            </View>
          ) : null}
        </View>
      </Modal>

      <Modal
        visible={treinoAtual !== null}
        animationType="slide"
        onRequestClose={() => (dialogo ? setDialogo(null) : setTreinoAberto(null))}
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

              <Dialogo
                dados={dialogo}
                aoFechar={() => setDialogo(null)}
                carregando={concluindo !== null}
              />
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
  dias: { gap: spacing.xs, paddingRight: spacing.md, paddingVertical: 2 },
  dia: {
    width: 64,
    alignItems: 'center',
    gap: 1,
    paddingVertical: spacing.sm,
    paddingHorizontal: 4,
    borderRadius: radius.md,
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
  },
  diaAtivo: { backgroundColor: colors.accent, borderColor: colors.accent },
  diaSemana: {
    color: colors.muted,
    fontSize: 11,
    fontWeight: '900',
    textTransform: 'uppercase',
    letterSpacing: 0.6,
  },
  diaNumero: { color: colors.text, fontSize: 22, fontWeight: '900', lineHeight: 24 },
  diaMes: { color: colors.muted, fontSize: 11, fontWeight: '700' },
  diaTextoAtivo: { color: colors.onAccent },
  diaPercentual: {
    marginTop: 4,
    backgroundColor: colors.surfaceAlt,
    borderRadius: 999,
    paddingHorizontal: 7,
    paddingVertical: 2,
  },
  diaPercentualFeito: { backgroundColor: colors.success },
  diaPercentualTexto: { color: colors.text, fontSize: 11, fontWeight: '900' },
  dicaDias: {
    color: colors.mutedFraco,
    fontSize: 12,
    fontWeight: '700',
    textAlign: 'center',
  },
  pagerTreinos: { flexGrow: 0 },
  treinoHero: { minHeight: 252, justifyContent: 'space-between' },
  treinoHeroTopo: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  treinoData: {
    color: colors.accent,
    fontSize: 12,
    fontWeight: '900',
    letterSpacing: 0.8,
    textTransform: 'uppercase',
  },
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
  },
  buscaIcone: { color: colors.accent, fontSize: 22, fontWeight: '900' },
  busca: { flex: 1, color: colors.text, fontSize: 16 },
  limpar: { color: colors.muted, fontSize: 16, fontWeight: '800' },
  filtros: { gap: spacing.xs, paddingTop: spacing.sm, paddingRight: spacing.md },
  feitoTexto: { color: colors.success, fontSize: 12, fontWeight: '900' },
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
    width: 42,
    height: 42,
    borderRadius: 21,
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
  timerCard: { alignItems: 'stretch', gap: spacing.sm },
  timerTopo: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  timerTitulo: { color: colors.text, fontSize: 17, fontWeight: '800' },
  timerNumero: {
    color: colors.text,
    fontSize: 64,
    fontWeight: '900',
    textAlign: 'center',
    letterSpacing: 2,
  },
  timerChips: { flexDirection: 'row', justifyContent: 'center', gap: spacing.xs },
  timerAcoes: { flexDirection: 'row', gap: spacing.sm },
  timerAcaoPrincipal: { flex: 2 },
  timerAcao: { flex: 1 },
  musculo: { color: colors.accent, fontSize: 13, fontWeight: '900' },
  graficoTitulo: { color: colors.text, fontSize: 17, fontWeight: '800' },
  graficoLegenda: { color: colors.mutedFraco, fontSize: 12 },
  sheetFundo: {
    flex: 1,
    backgroundColor: 'rgba(5,5,7,0.78)',
    justifyContent: 'flex-end',
  },
  sheetToqueFundo: { flex: 1 },
  sheet: {
    maxHeight: '88%',
    backgroundColor: colors.surfaceViva,
    borderColor: colors.accentEscuro,
    borderWidth: 1,
    borderTopLeftRadius: radius.xl,
    borderTopRightRadius: radius.xl,
    paddingTop: spacing.sm,
  },
  sheetAlca: {
    alignSelf: 'center',
    width: 48,
    height: 5,
    borderRadius: 3,
    backgroundColor: colors.border,
    marginBottom: spacing.sm,
  },
  sheetConteudo: {
    paddingHorizontal: spacing.md,
    paddingBottom: spacing.lg,
    gap: spacing.md,
  },
});
