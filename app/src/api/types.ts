export interface AlunoResumo {
  cod_aluno: number;
  nome: string;
  academia_nome: string;
}

export interface Aluno extends AlunoResumo {
  nome_instrutor: string | null;
  status: string;
}

export interface Tokens {
  access_token: string;
  refresh_token: string;
  expira_em_segundos: number;
}

export interface LoginResposta extends Tokens {
  aluno: AlunoResumo;
}

export interface Plano {
  nome: string | null;
  valor_mensalidade: number | string | null;
  valor_fmt: string | null;
}

export interface Kpis {
  treinos_concluidos: number;
  exercicios_concluidos: number;
  exercicios_total: number;
  progresso_percentual: number;
  dias_restantes_treino: number | null;
  notificacoes_nao_lidas: number;
}

export interface TreinoHoje {
  cod_treino?: number;
  tipo_treino?: string;
  objetivo?: string | null;
  data_inicio?: string | null;
  data_final?: string | null;
  validade_status?: string | null;
  exercicios_total?: number;
  exercicios_concluidos?: number;
  [chave: string]: unknown;
}

export interface AvaliacaoResumo {
  data_avaliacao?: string;
  peso?: number | string | null;
  altura?: number | string | null;
  imc?: number | string | null;
  meta?: string | null;
  validade_ate?: string | null;
  validade_status?: string | null;
  observacoes?: string | null;
  [chave: string]: unknown;
}

export interface PagamentoResumo {
  status: string | null;
  valor_fmt: string | null;
  pix_pendente: PixPendente | null;
}

export interface EuResposta {
  aluno: Aluno;
  plano: Plano;
  kpis: Kpis;
  treino_hoje: TreinoHoje | null;
  ultima_avaliacao: AvaliacaoResumo | null;
  pagamento: PagamentoResumo;
}

export interface ExercicioTreino {
  cod_exercicio: number;
  nome_exercicio: string;
  serie: string | number | null;
  repeticoes: string | number | null;
  carga: string | number | null;
  intervalo: string | number | null;
  observacao: string | null;
  concluido: boolean;
  gif_url: string | null;
  gif_instrucao: string | null;
}

export interface Treino {
  cod_treino: number;
  tipo_treino: string;
  objetivo: string | null;
  data_inicio: string | null;
  data_final: string | null;
  validade_status: string | null;
  conclusao: number | string | null;
  exercicios: ExercicioTreino[];
}

export interface CatalogoExercicio {
  nome: string;
  slug: string;
  grupo: string;
  equipamento: string | null;
  nivel: string | null;
  instrucoes: string | null;
  gif_url: string | null;
}

export interface AvaliacoesResposta {
  avaliacoes: AvaliacaoResumo[];
  grafico: { labels: string[]; pesos: (number | null)[]; imcs: (number | null)[] };
  peso_diferenca: number | string | null;
  imc_diferenca: number | string | null;
}

export interface Notificacao {
  id: number;
  titulo: string;
  mensagem: string;
  tipo: string;
  criado_em: string;
  lida: boolean;
  nova: boolean;
}

export interface Pagamento {
  status: string;
  valor: number | string | null;
  valor_fmt: string | null;
  criado_em: string | null;
  mp_payment_id: string | number | null;
  cobranca_id?: number | null;
  vencimento?: string | null;
}

export interface PixPendente {
  qr_code?: string | null;
  qr_code_base64?: string | null;
  status?: string | null;
  valor?: number | string | null;
  valor_fmt?: string | null;
  mp_payment_id?: string | number | null;
  cobranca_id?: number | null;
  vencimento?: string | null;
  [chave: string]: unknown;
}

export interface PagamentosResposta {
  plano: Plano;
  status?: string;
  pagamentos: Pagamento[];
  pix_pendente: PixPendente | null;
}

export interface PixResposta {
  qr_code: string;
  qr_code_base64: string;
  status: string;
  valor: number | string | null;
  valor_fmt: string | null;
  mp_payment_id: string | number;
  cobranca_id?: number | null;
  vencimento?: string | null;
}

export interface NotificacoesResposta {
  notificacoes: Notificacao[];
  nao_lidas: number;
  ultimo_id?: number;
  disponivel?: boolean;
}

/** Abertura do app numa chamada: alimenta todas as telas. */
export interface InicioResposta {
  eu: EuResposta;
  treinos: Treino[];
  treino_hoje: Treino | null;
  avaliacoes: AvaliacoesResposta;
  pagamentos: PagamentosResposta;
  notificacoes: NotificacoesResposta;
}
