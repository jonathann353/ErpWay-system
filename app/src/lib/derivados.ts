import type { Treino } from '../api/types';

/**
 * Derivacoes honestas para os cards da previa aprovada.
 *
 * A previa mostra numeros de exemplo; aqui nada e transplantado:
 * cada valor sai dos treinos/avaliacoes reais que a API ja
 * entrega (api.inicio). Quando o sistema nao tem o dado, a
 * funcao devolve null/vazio e a tela omite ou adapta o card.
 */

export function dataDoTreino(treino: Treino): Date | null {
  const bruto = treino.data_inicio;
  if (!bruto) return null;
  const data = new Date(bruto.length === 10 ? `${bruto}T12:00:00` : bruto);
  return Number.isNaN(data.getTime()) ? null : data;
}

export function treinoConcluido(treino: Treino): boolean {
  if (treino.conclusao === true || treino.conclusao === 'true') return true;
  return (
    treino.exercicios.length > 0 &&
    treino.exercicios.every((e) => e.concluido)
  );
}

export function percentualDoTreino(treino: Treino): number {
  const total = treino.exercicios.length;
  if (total === 0) return 0;
  return Math.round(
    (treino.exercicios.filter((e) => e.concluido).length / total) * 100,
  );
}

/** Segunda-feira da semana de `referencia` (00:00 local). */
export function inicioDaSemana(referencia = new Date()): Date {
  const data = new Date(referencia);
  data.setHours(0, 0, 0, 0);
  const deslocamento = (data.getDay() + 6) % 7; // seg=0 ... dom=6
  data.setDate(data.getDate() - deslocamento);
  return data;
}

export interface DiaSemana {
  rotulo: string;
  /** Treinos marcados para o dia (data_inicio). */
  total: number;
  /** Desses, quantos estao concluidos. */
  concluidos: number;
  /** 0..100 para a altura da barra; null = sem treino no dia. */
  percentual: number | null;
  hoje: boolean;
}

const ROTULOS_SEMANA = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'];

/**
 * Frequencia da semana derivada dos treinos por data_inicio:
 * barra cheia = treino(s) do dia concluidos; parcial = parte
 * dos exercicios feitos; vazia = treino marcado e nao feito.
 * Dia sem treino marcado nao inventa presenca: percentual null.
 */
export function frequenciaDaSemana(
  treinos: Treino[],
  referencia = new Date(),
): DiaSemana[] {
  const segunda = inicioDaSemana(referencia);
  const hoje = new Date(referencia);
  hoje.setHours(0, 0, 0, 0);
  return ROTULOS_SEMANA.map((rotulo, i) => {
    const dia = new Date(segunda);
    dia.setDate(segunda.getDate() + i);
    const doDia = treinos.filter((treino) => {
      const data = dataDoTreino(treino);
      if (!data) return false;
      const copia = new Date(data);
      copia.setHours(0, 0, 0, 0);
      return copia.getTime() === dia.getTime();
    });
    const exercicios = doDia.flatMap((t) => t.exercicios);
    const feitos = exercicios.filter((e) => e.concluido).length;
    return {
      rotulo,
      total: doDia.length,
      concluidos: doDia.filter(treinoConcluido).length,
      percentual:
        doDia.length === 0
          ? null
          : exercicios.length === 0
            ? doDia.some(treinoConcluido)
              ? 100
              : 0
            : Math.round((feitos / exercicios.length) * 100),
      hoje: dia.getTime() === hoje.getTime(),
    };
  });
}

export interface MetaSemanal {
  concluidos: number;
  total: number;
  percentual: number;
  /** true quando a meta e a semana atual; false = plano inteiro. */
  daSemana: boolean;
}

/**
 * Meta com anel: treinos concluidos/total da semana atual.
 * Semana sem treino marcado cai para o plano inteiro (rotulo
 * muda na tela), nunca para um numero da previa.
 */
export function metaSemanal(
  treinos: Treino[],
  referencia = new Date(),
): MetaSemanal | null {
  if (treinos.length === 0) return null;
  const segunda = inicioDaSemana(referencia).getTime();
  const fim = segunda + 7 * 24 * 60 * 60 * 1000;
  const daSemana = treinos.filter((treino) => {
    const data = dataDoTreino(treino);
    if (!data) return false;
    const t = data.getTime();
    return t >= segunda && t < fim;
  });
  const base = daSemana.length > 0 ? daSemana : treinos;
  const concluidos = base.filter(treinoConcluido).length;
  return {
    concluidos,
    total: base.length,
    percentual: Math.round((concluidos / base.length) * 100),
    daSemana: daSemana.length > 0,
  };
}

/** Treinos concluidos no mes de `referencia` vs mes anterior. */
export function treinosDoMes(
  treinos: Treino[],
  referencia = new Date(),
): { atual: number; anterior: number; delta: number } {
  const noMes = (ano: number, mes: number) =>
    treinos.filter((treino) => {
      const data = dataDoTreino(treino);
      return (
        data !== null &&
        treinoConcluido(treino) &&
        data.getFullYear() === ano &&
        data.getMonth() === mes
      );
    }).length;
  const atual = noMes(referencia.getFullYear(), referencia.getMonth());
  const anteriorData = new Date(
    referencia.getFullYear(),
    referencia.getMonth() - 1,
    1,
  );
  const anterior = noMes(
    anteriorData.getFullYear(),
    anteriorData.getMonth(),
  );
  return { atual, anterior, delta: atual - anterior };
}

export function numeroReal(
  valor: number | string | null | undefined,
): number | null {
  if (valor === null || valor === undefined || valor === '') return null;
  const numero = Number(String(valor).replace(',', '.'));
  return Number.isFinite(numero) ? numero : null;
}

/** Maior carga numerica entre os exercicios do plano. */
export function maiorCarga(treinos: Treino[]): number | null {
  const cargas = treinos
    .flatMap((t) => t.exercicios)
    .map((e) => numeroReal(e.carga))
    .filter((c): c is number => c !== null && c > 0);
  return cargas.length > 0 ? Math.max(...cargas) : null;
}

/**
 * Cargas dos exercicios de um treino, na ordem da lista, para
 * o grafico de linha de carga. Exercicio sem carga numerica
 * vira null (buraco honesto), nao zero inventado.
 */
export function cargasDoTreino(treino: Treino): {
  labels: string[];
  valores: (number | null)[];
} {
  return {
    labels: treino.exercicios.map((_, i) => String(i + 1)),
    valores: treino.exercicios.map((e) => numeroReal(e.carga)),
  };
}

/** Duracao estimada real: soma dos intervalos entre series. */
export function duracaoEstimadaMin(treino: Treino): number | null {
  let segundos = 0;
  let algum = false;
  for (const exercicio of treino.exercicios) {
    const series = numeroReal(exercicio.serie) ?? 1;
    const intervalo = numeroReal(
      String(exercicio.intervalo ?? '').replace(/[^0-9.,]/g, ''),
    );
    if (intervalo !== null && intervalo > 0) {
      segundos += intervalo * Math.max(1, series);
      algum = true;
    }
  }
  if (!algum) return null;
  return Math.max(1, Math.round(segundos / 60));
}

export interface Conquista {
  marco: number;
  titulo: string;
  atingida: boolean;
}

/** Marcos reais de treinos concluidos; nao atingido fica apagado. */
export function conquistas(treinosConcluidos: number): Conquista[] {
  return [1, 10, 25, 50].map((marco) => ({
    marco,
    titulo:
      marco === 1 ? 'Primeiro treino' : `${marco} treinos concluídos`,
    atingida: treinosConcluidos >= marco,
  }));
}

/** Dias ate uma data ISO (negativo = venceu). Null sem data real. */
export function diasAte(
  iso: string | null | undefined,
  referencia = new Date(),
): number | null {
  if (!iso) return null;
  const data = new Date(iso.length === 10 ? `${iso}T12:00:00` : iso);
  if (Number.isNaN(data.getTime())) return null;
  const hoje = new Date(referencia);
  hoje.setHours(12, 0, 0, 0);
  return Math.round((data.getTime() - hoje.getTime()) / 86400000);
}

export function formatarDelta(
  valor: number | null,
  unidade = '',
  casas = 0,
): string | null {
  if (valor === null || !Number.isFinite(valor)) return null;
  const texto = Math.abs(valor)
    .toFixed(casas)
    .replace('.', ',');
  if (valor === 0) return `0${unidade}`;
  return `${valor > 0 ? '+' : '−'}${texto}${unidade}`;
}

function meioDia(data: Date): Date {
  const copia = new Date(data);
  copia.setHours(12, 0, 0, 0);
  return copia;
}

function parseDataTreino(
  bruto: string | null | undefined,
): Date | null {
  if (!bruto) return null;
  const data = new Date(bruto.length === 10 ? `${bruto}T12:00:00` : bruto);
  return Number.isNaN(data.getTime()) ? null : meioDia(data);
}

/** Dia ainda nao chegou (comparacao por dia, nao por hora). */
export function diaFuturo(dia: Date, referencia = new Date()): boolean {
  return meioDia(dia).getTime() > meioDia(referencia).getTime();
}

/**
 * Treino marcado para o dia.
 *
 * A validade (inicio ate data_final) NAO espalha o treino pelos
 * outros dias, nem futuros nem passados: fora de hoje, um dia so
 * tem treino se um treino foi lancado exatamente para aquele dia
 * (data_inicio = dia; no futuro, programado). Sem isso, o dia
 * nao tem treino marcado - a tela mostra so o card indicativo
 * (sem treino / treinos nao lancados / treinos expiraram), sem
 * contador, timer, filtros, exercicio ou grafico do treino de
 * hoje vazando para amanha ou para ontem.
 *
 * Hoje mantem o treino vigente: o lancado mais recente cujo
 * periodo cobre o dia de hoje. E assim que o treino de hoje
 * continua certo sem virar treino de todo dia.
 */
export function treinoParaDia(
  treinos: Treino[],
  dia: Date,
  referencia = new Date(),
): Treino | null {
  const alvo = meioDia(dia).getTime();
  const hoje = alvo === meioDia(referencia).getTime();
  let escolhido: Treino | null = null;
  let inicioEscolhido = -Infinity;
  for (const treino of treinos) {
    const inicio = parseDataTreino(treino.data_inicio);
    if (!inicio) continue;
    if (!hoje) {
      // Passado ou futuro: so o treino lancado para esse dia exato.
      if (inicio.getTime() !== alvo) continue;
    } else {
      if (inicio.getTime() > alvo) continue;
      const fim = parseDataTreino(treino.data_final);
      if (fim && fim.getTime() < alvo) continue;
    }
    if (inicio.getTime() >= inicioEscolhido) {
      escolhido = treino;
      inicioEscolhido = inicio.getTime();
    }
  }
  return escolhido;
}

/**
 * Treino como deve aparecer naquele dia. Dia futuro nunca nasce
 * concluido: o treino esta programado, entao os exercicios dele
 * aparecem pendentes naquele dia, mesmo que o plano ja tenha sido
 * concluido hoje. Hoje e o dia lancado no passado mostram o
 * progresso real.
 */
export function treinoExibicaoDoDia(
  treino: Treino,
  dia: Date,
  referencia = new Date(),
): Treino {
  if (!diaFuturo(dia, referencia)) return treino;
  return {
    ...treino,
    conclusao: false,
    exercicios: treino.exercicios.map((exercicio) => ({
      ...exercicio,
      concluido: false,
    })),
  };
}

/**
 * Percentual do card daquele dia: null sem treino lancado para
 * o dia (passado ou futuro), 0 em dia futuro programado,
 * progresso real hoje/no dia lancado.
 */
export function percentualDoDia(
  treinos: Treino[],
  dia: Date,
  referencia = new Date(),
): number | null {
  const treino = treinoParaDia(treinos, dia, referencia);
  if (!treino) return null;
  if (diaFuturo(dia, referencia)) return 0;
  return percentualDoTreino(treino);
}

export type FiltroExerciciosDia = 'todos' | 'pendentes' | 'concluidos';

function semAcentoBusca(texto: string): string {
  return texto
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();
}

/**
 * Busca e filtros valem somente para os exercicios do treino
 * daquele dia selecionado (semana ou calendario). Sem treino no
 * dia devolve vazio: a tela mostra so o card indicativo
 * (Treinos nao lancados/expiraram), sem busca, filtro ou lista.
 */
export function filtrarExerciciosDoDia(
  treinoDoDia: Treino | null,
  busca: string,
  filtro: FiltroExerciciosDia,
): { exercicio: Treino['exercicios'][number]; indiceOriginal: number }[] {
  if (!treinoDoDia) return [];
  const termo = semAcentoBusca(busca.trim());
  return treinoDoDia.exercicios
    .map((exercicio, indiceOriginal) => ({ exercicio, indiceOriginal }))
    .filter(({ exercicio }) => {
      if (filtro === 'pendentes' && exercicio.concluido) return false;
      if (filtro === 'concluidos' && !exercicio.concluido) return false;
      if (!termo) return true;
      return semAcentoBusca(
        `${exercicio.nome_exercicio} ${exercicio.observacao ?? ''}`,
      ).includes(termo);
    });
}
