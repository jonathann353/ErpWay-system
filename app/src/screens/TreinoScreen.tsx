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
import {
  cargasDoTreino,
  diaFuturo,
  filtrarExerciciosDoDia,
  percentualDoDia,
  treinoExibicaoDoDia,
  treinoParaDia,
} from '../lib/derivados';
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


const MESES_LONGOS = [
  'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho',
  'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro',
];
const DIAS_LONGOS = [
  'domingo', 'segunda-feira', 'terça-feira', 'quarta-feira',
  'quinta-feira', 'sexta-feira', 'sábado',
];

function meioDia(data: Date): Date {
  const copia = new Date(data);
  copia.setHours(12, 0, 0, 0);
  return copia;
}

function somarDias(data: Date, dias: number): Date {
  const copia = meioDia(data);
  copia.setDate(copia.getDate() + dias);
  return copia;
}

function diferencaDias(de: Date, ate: Date): number {
  return Math.round(
    (meioDia(ate).getTime() - meioDia(de).getTime()) / 86400000,
  );
}

function mesmoDia(a: Date, b: Date): boolean {
  return diferencaDias(a, b) === 0;
}

/** Segunda-feira da semana do dia (a faixa vai de seg a sab). */
function segundaDaSemana(dia: Date): Date {
  const deslocamento = (meioDia(dia).getDay() + 6) % 7;
  return somarDias(dia, -deslocamento);
}

function parseData(bruto: string | null | undefined): Date | null {
  if (!bruto) return null;
  const data = new Date(bruto.length === 10 ? `${bruto}T12:00:00` : bruto);
  return Number.isNaN(data.getTime()) ? null : meioDia(data);
}

/** Card indicativo de dia sem treino, conforme a distancia de hoje. */
function estadoSemTreino(dia: Date): { titulo: string; texto: string } {
  const distancia = diferencaDias(new Date(), dia);
  if (distancia > 15) {
    return {
      titulo: 'Treinos não lançados',
      texto:
        'Os treinos desta data ainda não foram lançados. ' +
        'Quando seu instrutor montar o próximo treino, ele aparece aqui.',
    };
  }
  if (distancia < -15) {
    return {
      titulo: 'Treinos expiraram',
      texto:
        'Os treinos desta data já expiraram e não estão mais ' +
        'disponíveis para consulta.',
    };
  }
  return {
    titulo: 'Sem treino neste dia',
    texto:
      'Nenhum treino foi lançado para esta data. Toque em outro dia ' +
      'ou abra o calendário para consultar outra data.',
  };
}

function dataPorExtenso(dia: Date): string {
  return `${DIAS_LONGOS[dia.getDay()]}, ${dia.getDate()} de ${MESES_LONGOS[dia.getMonth()]} de ${dia.getFullYear()}`;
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


/**
 * Calendario mensal para consultar treino de qualquer dia,
 * meses passados ou futuros. Ponto amarelo marca dia com treino.
 */
function CalendarioTreinos({
  aberto,
  mes,
  aoMudarMes,
  selecionado,
  treinos,
  aoSelecionar,
  aoFechar,
}: {
  aberto: boolean;
  mes: Date;
  aoMudarMes: (mes: Date) => void;
  selecionado: Date;
  treinos: Treino[];
  aoSelecionar: (dia: Date) => void;
  aoFechar: () => void;
}) {
  const primeiro = new Date(mes.getFullYear(), mes.getMonth(), 1, 12);
  const inicioGrade = segundaDaSemana(primeiro);
  const celulas = Array.from({ length: 42 }, (_v, i) =>
    somarDias(inicioGrade, i),
  );
  const titulo = `${MESES_LONGOS[mes.getMonth()]} de ${mes.getFullYear()}`;
  return (
    <Modal
      visible={aberto}
      transparent
      animationType="slide"
      onRequestClose={aoFechar}
    >
      <View style={styles.sheetFundo}>
        <Pressable
          style={styles.sheetToqueFundo}
          onPress={aoFechar}
          accessibilityLabel="Fechar calendário"
        />
        <View style={styles.sheet}>
          <View style={styles.sheetAlca} />
          <View style={styles.sheetConteudo}>
            <View style={styles.calendarioTopo}>
              <Pressable
                style={styles.calendarioNav}
                onPress={() =>
                  aoMudarMes(
                    new Date(mes.getFullYear(), mes.getMonth() - 1, 1, 12),
                  )
                }
                accessibilityLabel="Mês anterior"
              >
                <Text style={styles.calendarioNavTexto}>‹</Text>
              </Pressable>
              <Text style={styles.calendarioTitulo}>{titulo}</Text>
              <Pressable
                style={styles.calendarioNav}
                onPress={() =>
                  aoMudarMes(
                    new Date(mes.getFullYear(), mes.getMonth() + 1, 1, 12),
                  )
                }
                accessibilityLabel="Próximo mês"
              >
                <Text style={styles.calendarioNavTexto}>›</Text>
              </Pressable>
            </View>
            <View style={styles.calendarioSemana}>
              {['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom'].map(
                (dia) => (
                  <Text key={dia} style={styles.calendarioDiaSemana}>
                    {dia}
                  </Text>
                ),
              )}
            </View>
            <View style={styles.calendarioGrade}>
              {celulas.map((dia) => {
                const doMes = dia.getMonth() === mes.getMonth();
                const ativo = mesmoDia(dia, selecionado);
                const hoje = mesmoDia(dia, new Date());
                const treino = treinoParaDia(treinos, dia);
                return (
                  <Pressable
                    key={dia.toISOString()}
                    style={styles.calendarioCelulaToque}
                    onPress={() => aoSelecionar(dia)}
                    accessibilityLabel={`${dataPorExtenso(dia)}${
                      treino ? `, ${treino.tipo_treino}` : ', sem treino'
                    }`}
                  >
                    <View
                      style={[
                        styles.calendarioCelula,
                        hoje && !ativo && styles.calendarioHoje,
                        ativo && styles.calendarioAtivo,
                      ]}
                    >
                      <Text
                        style={[
                          styles.calendarioNumero,
                          !doMes && styles.calendarioForaMes,
                          ativo && styles.diaTextoAtivo,
                        ]}
                      >
                        {dia.getDate()}
                      </Text>
                      <View
                        style={[
                          styles.calendarioPonto,
                          treino
                            ? ativo
                              ? styles.calendarioPontoAtivo
                              : styles.calendarioPontoTreino
                            : styles.calendarioPontoVazio,
                        ]}
                      />
                    </View>
                  </Pressable>
                );
              })}
            </View>
            <Text style={styles.calendarioLegenda}>
              ● dia com treino · toque num dia para ver o treino dele
            </Text>
            <View style={styles.calendarioAcoes}>
              <View style={styles.calendarioAcao}>
                <Botao
                  texto="Hoje"
                  variante="secundario"
                  aoTocar={() => aoSelecionar(new Date())}
                />
              </View>
              <View style={styles.calendarioAcao}>
                <Botao texto="Fechar" aoTocar={aoFechar} />
              </View>
            </View>
          </View>
        </View>
      </View>
    </Modal>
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
  const [playerFuturo, setPlayerFuturo] = useState(false);
  const [indice, setIndice] = useState(0);
  const [descansando, setDescansando] = useState<number | null>(null);
  const [concluindo, setConcluindo] = useState<number | null>(null);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const [busca, setBusca] = useState('');
  const [filtro, setFiltro] = useState<'todos' | 'pendentes' | 'concluidos'>(
    'todos',
  );
  const [diaSelecionado, setDiaSelecionado] = useState<Date>(() =>
    meioDia(new Date()),
  );
  const [calendarioAberto, setCalendarioAberto] = useState(false);
  const [mesCalendario, setMesCalendario] = useState<Date>(() =>
    meioDia(new Date()),
  );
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
  const ordenados = useMemo(
    () =>
      [...(dados?.treinos ?? [])].sort((a, b) => {
        const da = dataDoTreino(a)?.getTime() ?? 0;
        const db = dataDoTreino(b)?.getTime() ?? 0;
        return da - db || a.cod_treino - b.cod_treino;
      }),
    [dados],
  );
  // Semana completa seg-sab do dia selecionado, um card por dia.
  const semana = useMemo(() => {
    const segunda = segundaDaSemana(diaSelecionado);
    return Array.from({ length: 6 }, (_v, i) => somarDias(segunda, i));
  }, [diaSelecionado]);
  const treinoMarcadoDia = treinoParaDia(ordenados, diaSelecionado);
  // Dia futuro: treino programado, nunca concluido. Os cards
  // abaixo correspondem ao dia selecionado, com os exercicios
  // pendentes e 0%; hoje e dia lancado mostram o progresso real.
  const diaSelecionadoFuturo = diaFuturo(diaSelecionado);
  const treinoDia = treinoMarcadoDia
    ? treinoExibicaoDoDia(treinoMarcadoDia, diaSelecionado)
    : null;
  const proximoTreino = ordenados.find((treino) => {
    const inicio = parseData(treino.data_inicio);
    return inicio !== null && inicio.getTime() > meioDia(diaSelecionado).getTime();
  });

  function selecionarDia(dia: Date) {
    if (!mesmoDia(dia, diaSelecionado)) vibrar(12);
    // Busca/filtro sao daquele dia: trocar de dia (semana ou
    // calendario) limpa os dois e fecha folha/player/descanso,
    // para nada do dia anterior vazar para o dia selecionado -
    // em dia sem treino fica so o card indicativo.
    setBusca('');
    setFiltro('todos');
    setExercicioSheet(null);
    setTreinoAberto(null);
    setDescansando(null);
    setDialogo(null);
    setDiaSelecionado(meioDia(dia));
  }

  // Somente os exercicios do treino do dia selecionado.
  const exerciciosVisiveis = useMemo(
    () => filtrarExerciciosDoDia(treinoDia, busca, filtro),
    [treinoDia, busca, filtro],
  );

  const treinoAbertoBruto =
    treinoAberto === null
      ? null
      : (dados?.treinos ?? []).find((t) => t.cod_treino === treinoAberto) ?? null;
  const treinoAtual =
    treinoAbertoBruto && playerFuturo
      ? treinoExibicaoDoDia(treinoAbertoBruto, somarDias(new Date(), 1))
      : treinoAbertoBruto;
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
    setPlayerFuturo(diaSelecionadoFuturo);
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
    if (diaSelecionadoFuturo || playerFuturo) {
      setDialogo({
        titulo: 'Treino programado',
        mensagem:
          'Este treino é de um dia que ainda não chegou. ' +
          'Você poderá concluir os exercícios quando esse dia chegar.',
        icone: '📅',
        somenteOk: true,
        textoConfirmar: 'Entendi',
      });
      return;
    }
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
              treinoDia.validade_status
                ? treinoDia.validade_status
                : treinoDia.data_final
                  ? `Válido até ${formatarData(treinoDia.data_final)}`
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
        <Pressionavel
          aoTocar={() => {
            setMesCalendario(meioDia(diaSelecionado));
            setCalendarioAberto(true);
          }}
          rotulo="Abrir calendário de treinos"
        >
          <View style={styles.botaoCatalogo}>
            <Text style={styles.botaoCalendarioTexto}>📅</Text>
          </View>
        </Pressionavel>
      }
    >
      <>
        {/* Semana completa seg-sab, um card por dia, com a
            porcentagem do treino daquele dia abaixo da data. */}
        <Entrada>
          <View style={styles.semana}>
            {semana.map((dia) => {
              const ativo = mesmoDia(dia, diaSelecionado);
              const treino = treinoParaDia(ordenados, dia);
              const percentual = percentualDoDia(ordenados, dia);
              const futuro = diaFuturo(dia);
              const hoje = mesmoDia(dia, new Date());
              return (
                <Pressable
                  key={dia.toISOString()}
                  style={styles.diaToque}
                  onPress={() => selecionarDia(dia)}
                  accessibilityLabel={`${dataPorExtenso(dia)}${
                    treino
                      ? futuro
                        ? `, ${treino.tipo_treino} programado`
                        : `, ${treino.tipo_treino}, ${percentual}% concluído`
                      : ', sem treino'
                  }`}
                >
                  <View
                    style={[
                      styles.dia,
                      hoje && !ativo && styles.diaHoje,
                      ativo && styles.diaAtivo,
                    ]}
                  >
                    <Text
                      style={[styles.diaSemana, ativo && styles.diaTextoAtivo]}
                    >
                      {DIAS_SEMANA[dia.getDay()]}
                    </Text>
                    <Text
                      style={[styles.diaNumero, ativo && styles.diaTextoAtivo]}
                    >
                      {dia.getDate()}
                    </Text>
                    <Text
                      style={[styles.diaMes, ativo && styles.diaTextoAtivo]}
                    >
                      {MESES[dia.getMonth()]}
                    </Text>
                    <View
                      style={[
                        styles.diaPercentual,
                        percentual === 100 && styles.diaPercentualFeito,
                      ]}
                    >
                      <Text style={styles.diaPercentualTexto}>
                        {percentual === null ? '—' : `${percentual}%`}
                      </Text>
                    </View>
                  </View>
                </Pressable>
              );
            })}
          </View>
          <View style={styles.semanaNav}>
            <Chip
              texto="‹ Semana anterior"
              aoTocar={() => selecionarDia(somarDias(diaSelecionado, -7))}
            />
            <Chip
              texto="Hoje"
              ativo={mesmoDia(diaSelecionado, new Date())}
              aoTocar={() => selecionarDia(new Date())}
            />
            <Chip
              texto="Próxima semana ›"
              aoTocar={() => selecionarDia(somarDias(diaSelecionado, 7))}
            />
          </View>
        </Entrada>

        {/* Dia sem treino: SO o card indicativo. Progresso,
            timer, busca, filtros, exercicios, carga e proximo
            treino vivem todos no outro ramo (com treino). */}
        {!treinoDia ? (
          <Entrada atraso={40}>
            <Card style={styles.semTreino}>
              <Text style={styles.semTreinoIcone}>📅</Text>
              <Text style={styles.semTreinoData}>
                {dataPorExtenso(diaSelecionado)}
              </Text>
              <Text style={styles.semTreinoTitulo}>
                {estadoSemTreino(diaSelecionado).titulo}
              </Text>
              <Text style={[ui.muted, styles.semTreinoTexto]}>
                {estadoSemTreino(diaSelecionado).texto}
              </Text>
              {!mesmoDia(diaSelecionado, new Date()) ? (
                <Botao
                  texto="Voltar para hoje"
                  aoTocar={() => selecionarDia(new Date())}
                />
              ) : null}
              <Botao
                texto="▦ Catálogo de exercícios"
                variante="secundario"
                aoTocar={aoAbrirCatalogo}
              />
            </Card>
          </Entrada>
        ) : (
          <>
            {/* Treino do dia selecionado, como no filtro. */}
            <Card destaque style={styles.treinoHero}>
              <View style={styles.treinoHeroTopo}>
                <View style={styles.treinoHeroTexto}>
                  <Text style={styles.treinoData}>
                    {DIAS_SEMANA[diaSelecionado.getDay()]},{' '}
                    {diaSelecionado.getDate()} de{' '}
                    {MESES[diaSelecionado.getMonth()]}
                  </Text>
                  <Selo
                    texto={
                      diaSelecionadoFuturo
                        ? '📅 Programado'
                        : treinoDia.exercicios.length > 0 &&
                            treinoDia.exercicios.every((e) => e.concluido)
                          ? '✓ Completo'
                          : `Faltam ${treinoDia.exercicios.filter((e) => !e.concluido).length} exercício(s)`
                    }
                    tom={
                      !diaSelecionadoFuturo &&
                      treinoDia.exercicios.length > 0 &&
                      treinoDia.exercicios.every((e) => e.concluido)
                        ? 'verde'
                        : 'amarelo'
                    }
                  />
                  <Text style={styles.treinoTitulo}>
                    {treinoDia.exercicios.filter((e) => e.concluido).length}{' '}
                    de {treinoDia.exercicios.length} exercícios
                  </Text>
                  {treinoDia.objetivo ? (
                    <Text style={ui.muted}>{treinoDia.objetivo}</Text>
                  ) : null}
                  <Text style={styles.validade}>
                    {formatarData(treinoDia.data_inicio)} até{' '}
                    {formatarData(treinoDia.data_final)}
                  </Text>
                </View>
                <AnelProgresso
                  percentual={percentualTreino(treinoDia)}
                  tamanho={96}
                  espessura={10}
                >
                  <Text style={styles.anelValor}>
                    {percentualTreino(treinoDia)}%
                  </Text>
                  <Text style={styles.anelRotulo}>
                    {treinoDia.exercicios.filter((e) => e.concluido).length}/
                    {treinoDia.exercicios.length}
                  </Text>
                </AnelProgresso>
              </View>
              <BarraProgresso
                percentual={percentualTreino(treinoDia)}
                altura={7}
              />
              <Botao
                texto={
                  diaSelecionadoFuturo
                    ? '📅  Ver treino programado'
                    : treinoDia.exercicios.length > 0 &&
                        treinoDia.exercicios.every((e) => e.concluido)
                      ? '✓ Treino concluído'
                      : treinoDia.exercicios.some((e) => e.concluido)
                        ? '▶  Continuar treino'
                        : '▶  Começar treino'
                }
                aoTocar={() => abrirTreino(treinoDia)}
              />
            </Card>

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
                placeholder="Buscar exercício deste dia…"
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
                texto={`Todos (${treinoDia.exercicios.length})`}
                ativo={filtro === 'todos'}
                aoTocar={() => setFiltro('todos')}
              />
              <Chip
                texto={`Pendentes (${treinoDia.exercicios.filter((e) => !e.concluido).length})`}
                ativo={filtro === 'pendentes'}
                aoTocar={() => setFiltro('pendentes')}
              />
              <Chip
                texto={`Concluídos (${treinoDia.exercicios.filter((e) => e.concluido).length})`}
                ativo={filtro === 'concluidos'}
                aoTocar={() => setFiltro('concluidos')}
              />
              <Chip texto="▦ Catálogo" aoTocar={aoAbrirCatalogo} />
            </ScrollView>
          </Entrada>

          <Secao
            titulo={`Exercícios do dia · ${treinoDia.tipo_treino}`}
            acao={`${exerciciosVisiveis.length} de ${treinoDia.exercicios.length}`}
          />
          {exerciciosVisiveis.length === 0 ? (
            <EstadoVazio
              icone="⌕"
              titulo="Nenhum exercício encontrado"
              texto="Nada nos exercícios deste dia bate com a busca ou o filtro. Limpe para ver todos os exercícios do dia."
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
        {cargasDoTreino(treinoDia).valores.some((v) => v !== null) ? (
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

        {proximoTreino ? (
          <Botao
            texto="Ver próximo treino ›"
            variante="secundario"
            aoTocar={() => {
              const inicio = parseData(proximoTreino.data_inicio);
              if (inicio) selecionarDia(inicio);
            }}
          />
        ) : null}
          </>
        )}
      </>

      {treinoAtual === null ? (
        <Dialogo
          dados={dialogo}
          aoFechar={() => setDialogo(null)}
          carregando={concluindo !== null}
        />
      ) : null}

      <CalendarioTreinos
        aberto={calendarioAberto}
        mes={mesCalendario}
        aoMudarMes={setMesCalendario}
        selecionado={diaSelecionado}
        treinos={ordenados}
        aoSelecionar={(dia) => {
          selecionarDia(dia);
          setCalendarioAberto(false);
        }}
        aoFechar={() => setCalendarioAberto(false)}
      />

      <Modal
        visible={treinoDia !== null && exercicioSheet !== null}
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
                      texto={
                        diaSelecionadoFuturo
                          ? '📅 Programado'
                          : '✓ Concluir exercício'
                      }
                      variante={diaSelecionadoFuturo ? 'secundario' : undefined}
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
        visible={treinoDia !== null && treinoAtual !== null}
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
                    {playerFuturo
                      ? 'Treino programado · ainda não chegou o dia'
                      : `${treinoAtual.exercicios.filter((e) => e.concluido).length} de ${treinoAtual.exercicios.length} concluídos`}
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
                      ) : playerFuturo ? (
                        <Botao
                          texto="📅 Programado"
                          variante="secundario"
                          aoTocar={() => confirmarConclusao(exercicioAtual)}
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
  botaoCalendarioTexto: { fontSize: 22 },
  semana: { flexDirection: 'row', gap: spacing.xs },
  diaToque: { flex: 1 },
  diaHoje: { borderColor: colors.accent },
  semanaNav: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    gap: spacing.xs,
    paddingTop: spacing.sm,
  },
  semTreino: { alignItems: 'center', gap: spacing.sm, paddingVertical: spacing.lg },
  semTreinoIcone: { fontSize: 44 },
  semTreinoData: {
    color: colors.accent,
    fontSize: 12,
    fontWeight: '900',
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    textAlign: 'center',
  },
  semTreinoTitulo: { color: colors.text, fontSize: 24, fontWeight: '900', textAlign: 'center' },
  semTreinoTexto: { textAlign: 'center', lineHeight: 21 },
  calendarioTopo: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  calendarioTitulo: {
    color: colors.text,
    fontSize: 20,
    fontWeight: '900',
    textTransform: 'capitalize',
  },
  calendarioNav: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  calendarioNavTexto: { color: colors.accent, fontSize: 28, fontWeight: '300', lineHeight: 30 },
  calendarioSemana: { flexDirection: 'row' },
  calendarioDiaSemana: {
    flex: 1,
    textAlign: 'center',
    color: colors.muted,
    fontSize: 11,
    fontWeight: '900',
    textTransform: 'uppercase',
  },
  calendarioGrade: { flexDirection: 'row', flexWrap: 'wrap' },
  calendarioCelulaToque: { width: '14.2857%', padding: 2 },
  calendarioCelula: {
    height: 52,
    borderRadius: radius.sm,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 3,
    borderColor: 'transparent',
    borderWidth: 1,
  },
  calendarioHoje: { borderColor: colors.accent },
  calendarioAtivo: { backgroundColor: colors.accent, borderColor: colors.accent },
  calendarioNumero: { color: colors.text, fontSize: 16, fontWeight: '800' },
  calendarioForaMes: { color: colors.mutedFraco },
  calendarioPonto: { width: 6, height: 6, borderRadius: 3 },
  calendarioPontoTreino: { backgroundColor: colors.accent },
  calendarioPontoAtivo: { backgroundColor: colors.onAccent },
  calendarioPontoVazio: { backgroundColor: 'transparent' },
  calendarioLegenda: { color: colors.mutedFraco, fontSize: 12, textAlign: 'center' },
  calendarioAcoes: { flexDirection: 'row', gap: spacing.sm },
  calendarioAcao: { flex: 1 },
  dia: {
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
