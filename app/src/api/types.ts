export interface AlunoResumo {
  cod_aluno: number;
  nome: string;
  academia_nome: string;
}

export interface Aluno extends AlunoResumo {
  nome_instrutor: string | null;
  status: string;
  /** Meu cadastro: contato do proprio aluno. */
  email?: string | null;
  telefone?: string | null;
  /** Documento mascarado no servidor (so 2 ultimos digitos). */
  documento_mascarado?: string;
  data_nascimento?: string | null;
  /** Data de cadastro ja formatada (dd/mm/aaaa) pelo servidor. */
  data_cadastro?: string | null;
  /** Foto de perfil (rota do app ou https legada); vazio = iniciais. */
  foto_url?: string | null;
}

export interface Tokens {
  access_token: string;
  refresh_token: string;
  expira_em_segundos: number;
}

export interface LoginResposta extends Tokens {
  papel: PapelApp;
  usuario: UsuarioResumo;
  aluno: UsuarioResumo;
  instrutor: UsuarioResumo;
}

export interface Plano {
  nome: string | null;
  valor_mensalidade: number | string | null;
  valor_fmt: string | null;
  /** Dia de vencimento do aluno, resolvido no servidor. */
  dia_vencimento?: number | null;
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
  exercicios?: ExercicioTreino[];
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

/** Ciencia de privacidade/termos (checkbox do Meu cadastro). */
export interface Ciencia {
  dada: boolean;
  data: string | null;
  versao: string | null;
  versao_atual: string;
}

/**
 * Meu cadastro no formato do modal web, campos de cada papel.
 * CPF vem mascarado: campo vazio mantem o atual.
 */
export interface Cadastro {
  nome: string;
  sobrenome: string;
  documento_mascarado: string;
  data_nascimento: string | null;
  sexo: string;
  num_confef: string;
  funcao: string;
  telefone: string;
  email: string;
  faltantes: string[];
  faltantes_rotulos: string[];
  estado: string;
  estado_label: string;
  campos_pendentes: string[];
  pendentes_validacao: string[];
  divergencia: string;
  ciencia: Ciencia;
}

export interface SolicitacaoExclusao {
  id: number;
  status: string;
  status_label: string;
  criado_em: string | null;
  prazo_resposta: string | null;
  prazo_vencido: boolean;
  decisao_motivo: string;
}

export interface PendenciaAluno {
  cod_aluno: number;
  nome: string;
  estado: string;
  estado_label: string;
  campos_pendentes: string[];
  divergencia: string;
}

/** Tela Conferencia: exportar, excluir e pendencias. */
export interface ConferenciaResposta {
  papel: PapelApp;
  cadastro: Cadastro;
  solicitacoes: SolicitacaoExclusao[];
  prazo_solicitacao_dias: number;
  lgpd_disponivel: boolean;
  versao_textos: string;
  fila?: PendenciaAluno[];
  fila_disponivel?: boolean;
}

export interface EuResposta {
  aluno: Aluno;
  cadastro?: Cadastro;
  plano: Plano;
  kpis: Kpis;
  treino_hoje: TreinoHoje | null;
  treino_hoje_eh_hoje?: boolean;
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
  conclusao: boolean | number | string | null;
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
  expira_em?: string | null;
  metodo?: string;
}

/** Metodos ativos da academia (gateway), para Pix|Cartao|Boleto. */
export interface MetodosPagamento {
  pix_manual: boolean;
  cartao_recorrente: boolean;
  cartao_parcelado?: boolean;
  boleto_hibrido: boolean;
}

/** Gateway da academia; public_key so existe no Mercado Pago. */
export interface CartaoConfig {
  gateway: string;
  rotulo: string;
  public_key: string;
  ambiente?: string;
}

export interface CartaoResposta {
  assinatura_id?: number;
  cobranca_id?: number;
  status?: string;
  proxima_cobranca?: string | null;
  parcelas?: number;
  expira_em?: string | null;
  /** Checkout hospedado dos demais gateways. */
  url?: string;
  mensagem?: string;
}

/** Cartao recorrente salvo: so bandeira/final, nunca o numero. */
export interface CartaoSalvo {
  assinatura_id: number;
  bandeira: string;
  final: string;
  status: string;
  proxima_cobranca: string | null;
  dia_vencimento?: number;
  valor?: number | string | null;
  valor_fmt?: string | null;
}

export interface BoletoPendente {
  cobranca_id: number;
  status: string;
  valor: number | string | null;
  valor_fmt: string | null;
  vencimento: string | null;
  /** Linha digitavel do boleto. */
  codigo_barras: string;
  boleto_url: string;
  qr_code?: string;
  qr_code_base64?: string;
  criado_em?: string | null;
  expira_em?: string | null;
}

export interface BoletoResposta {
  cobranca_id: number;
  status: string;
  boleto_url: string;
  codigo_barras: string;
  qr_code?: string;
  qr_code_base64?: string;
  vencimento?: string | null;
  expira_em?: string | null;
  mensagem?: string;
}

export interface EnderecoBoleto {
  cep: string;
  rua: string;
  numero: string;
  bairro: string;
  cidade: string;
  uf: string;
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
  expira_em?: string | null;
  [chave: string]: unknown;
}

export interface PagamentosResposta {
  plano: Plano;
  status?: string;
  pagamentos: Pagamento[];
  pix_pendente: PixPendente | null;
  metodos?: MetodosPagamento;
  cartao_config?: CartaoConfig;
  cartao_salvo?: CartaoSalvo | null;
  boleto_pendente?: BoletoPendente | null;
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
  expira_em?: string | null;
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

/** Identidade do app por papel: aluno ou instrutor. */
export type PapelApp = 'aluno' | 'instrutor' | 'admin';
export interface UsuarioResumo {
  papel: PapelApp;
  cod_aluno: number | null;
  cod_instrutor: number | null;
  cod_admin?: number | null;
  nome: string;
  academia_nome: string;
  foto_url?: string | null;
}

export interface AvaliacaoBase {
  altura: number | null;
  meta: number | null;
  observacoes: string;
}

/** Aluno na visao do instrutor: sem documento, sem financeiro. */
export interface AlunoDoInstrutor {
  cod_aluno: number;
  nome: string;
  status: string;
  email: string | null;
  telefone: string | null;
  objetivo: string | null;
  foto_url: string | null;
  treino_validade: string;
  avaliacao_base: AvaliacaoBase | null;
}

export interface AulaExperimental {
  id: number;
  nome: string;
  email: string;
  telefone: string;
  tipo_label: string;
  data_br: string;
  hora_curta: string;
  objetivo: string;
  observacoes: string;
  status_key: string;
  status_label: string;
  plano_nome: string;
}

export interface InstrutorEu {
  papel: PapelApp;
  cadastro?: Cadastro;
  instrutor: UsuarioResumo & {
    cod_instrutor: number;
    email: string | null;
    telefone: string | null;
    status: string;
    funcao: string | null;
    data_admissao: string | null;
  };
}

export interface ContagemValidade {
  vigente: number;
  vencendo: number;
  vencido: number;
  sem_validade: number;
  total_alunos: number;
  tendencia_7d?: { vencendo: number; vencido: number };
}

export interface InstrutorInicio {
  instrutor: UsuarioResumo & { cod_instrutor: number };
  kpis: {
    alunos_total: number;
    alunos_ativos: number;
    alunos_inativos: number;
    treinos_total: number;
    avaliacoes_total: number;
    avaliacoes_mes: number;
    notificacoes_nao_lidas: number;
  };
  alunos_status: { labels: string[]; valores: number[] };
  treinos_semana: { labels: string[]; valores: number[]; fonte: string };
  kpi_validade: {
    treinos: ContagemValidade;
    avaliacoes: ContagemValidade;
    evolucao: {
      alunos_com_historico: number;
      alunos_com_avaliacao: number;
      total_avaliacoes: number;
      variacao_peso_media: number | null;
    };
  };
  pendencias_treino: Record<string, unknown>;
  kpi_aulas: Record<string, number | null>;
  kpi_conferencia: {
    pendente: number;
    aguardando_ok: number;
    divergencia: number;
    total: number;
    disponivel: boolean;
    tendencia_7d?: {
      pendente: number;
      aguardando_ok: number;
      divergencia: number;
    };
  };
  alunos: AlunoDoInstrutor[];
  agenda: AulaExperimental[];
  agenda_disponivel: boolean;
  notificacoes: NotificacoesResposta;
  erro?: string;
}

export interface AlunoDetalheInstrutor {
  aluno: AlunoDoInstrutor;
  treinos: Treino[];
  avaliacoes: AvaliacoesResposta;
}

export interface ExercicioMontado {
  nome_exercicio: string;
  serie: number;
  repeticoes: number;
  intervalo: string;
  carga: number | null;
}


/** Aluno na visao do admin (gestao da propria academia). */
export interface AlunoAdmin {
  cod_aluno: number;
  nome: string;
  sobrenome: string;
  nome_completo: string;
  email: string | null;
  telefone: string | null;
  documento: string | null;
  status: string;
  Cod_instrutor: number | null;
  nome_instrutor: string | null;
  Cod_plano: number | null;
  plano_nome: string | null;
  dia_vencimento: number | null;
  dia_vencimento_efetivo: number | null;
  data_nascimento: string | null;
  sexo: string | null;
  foto_url: string | null;
  convite_status: string;
}

export interface InstrutorAdmin {
  cod_instrutor: number;
  nome: string;
  sobrenome: string;
  nome_completo: string;
  email: string | null;
  telefone: string | null;
  num_confef: string | null;
  funcao: string | null;
  /** null = desconhecido, nunca conta como ativo. */
  status: boolean | null;
  total_alunos: number;
  total_avaliacoes: number;
  foto_url: string | null;
  convite_status: string;
}

export interface PlanoAdmin {
  id: number;
  nome: string;
  valor_mensal: number | string | null;
  valor_mensal_fmt: string | null;
  matricula: number | string | null;
  matricula_fmt: string | null;
}

export interface AulaAdmin extends AulaExperimental {
  data_aula: string;
  nome_instrutor: string;
  cod_instrutor: number | null;
  cod_plano_interesse: number | null;
  cod_aluno_convertido: number | null;
  pode_converter: boolean;
}

export interface RecorrenciaAdmin {
  assinatura_id: number;
  aluno_nome: string;
  status: string;
  status_label: string;
  valor_fmt: string | null;
  proxima_cobranca: string | null;
  dia_vencimento: number | null;
}

export interface FinanceiroAdmin {
  gateway: string;
  gateway_rotulo: string;
  configurado: boolean;
  token_configurado: boolean;
  assinatura_webhook_configurada: boolean;
  public_key: string;
  chave_pix: string;
  nome_recebedor: string;
  cidade_recebedor: string;
  oauth_conectado: boolean;
  oauth_disponivel: boolean;
  urls_webhook: {
    nome: string; rotulo: string; atual: boolean; url: string;
  }[];
  metodos: {
    nome: string; rotulo: string; descricao: string; ativo: boolean;
  }[];
  recorrencias: RecorrenciaAdmin[];
  inadimplencia: {
    cobrancas: {
      id: number; aluno_nome: string; valor_fmt: string | null;
      vencimento: string | null; status: string;
    }[];
    assinaturas: RecorrenciaAdmin[];
  };
}

export interface AcessoAdmin {
  aguarda_0025: boolean;
  ativo: boolean;
  modo: string;
  modos: {
    nome: string; rotulo: string; descricao: string; atual: boolean;
  }[];
  catraca_host: string;
  catraca_porta: number | string;
  rele_pulso_ms: number;
  rele_canal: number;
  sincronizacao_url: string;
  bloquear_inadimplente: boolean;
  carencia_dias: number;
  permitir_experimental: boolean;
  anti_passback: boolean;
  offline: string;
  conector_configurado: boolean;
  conector_visto_em: string | null;
  url_conector: string;
  ultimos_acessos: {
    id: number; nome: string; identificador: string;
    direcao: string; liberado: boolean; motivo: string;
    criado_em: string | null;
  }[];
}

export interface AssinaturaAdmin {
  plano_saas: string;
  status: string;
  valor_mensal_fmt: string | null;
  dia_vencimento: number | null;
  periodo_fim: string | null;
  trial_termina_em: string | null;
  em_trial: boolean;
  rotulo_validade: string;
  validade_em: string | null;
  cobranca_pendente: {
    id: number; valor_fmt: string | null;
    vencimento: string | null;
  } | null;
  capacidade_alunos: number | null;
}

export interface AdminInicio {
  papel: PapelApp;
  admin: UsuarioResumo & {
    usuario: string;
    email: string;
    telefone: string;
    papel_label: string;
    admin_desde: string | null;
    somente_leitura: boolean;
    plano_saas: string | null;
    status_academia: string | null;
    status_academia_label: string;
  };
  kpis: {
    alunos_ativos: number;
    total_alunos: number;
    total_inativos: number;
    instrutores: number;
    faturamento_aprovado: number | string;
    faturamento_aprovado_fmt: string;
    qtd_aprovados: number;
    mensalidades_pendentes: number | string;
    mensalidades_pendentes_fmt: string;
    qtd_pendentes: number;
    kpi_aulas: Record<string, number | null>;
    kpi_validade: {
      treinos: ContagemValidade;
      avaliacoes: ContagemValidade;
    };
    notificacoes_nao_lidas: number;
  };
  alunos: AlunoAdmin[];
  instrutores: InstrutorAdmin[];
  planos: PlanoAdmin[];
  agenda: AulaAdmin[];
  agenda_disponivel: boolean;
  pagamentos_recentes: {
    aluno_nome: string; valor_fmt: string | null;
    status: string; criado_em: string | null; metodo: string;
  }[];
  financeiro: FinanceiroAdmin | null;
  acesso: AcessoAdmin | null;
  assinatura: AssinaturaAdmin | null;
  vencimento_padrao_dia: number | null;
  notificacoes: NotificacoesResposta;
  graficos: {
    faturamento_meses: { labels: string[]; valores: number[] };
    alunos_status: { labels: string[]; valores: number[] };
    alunos_plano: { labels: string[]; valores: number[] };
    aulas_status: { labels: string[]; valores: number[] };
  };
  erros: Record<string, string>;
}

export interface AdminEu {
  papel: PapelApp;
  admin: UsuarioResumo & { somente_leitura: boolean };
}

export interface AcaoAdminResposta {
  ok: boolean;
  mensagem: string;
  dados: { nivel?: string; convite?: string; aviso_email?: string };
}

export interface PreviaImportacaoAdmin {
  ok: boolean;
  mensagem: string;
  token_previa: string;
  previa: {
    resumo: {
      linhas?: number; novos?: number; ja_existentes?: number;
      erros?: number; pendencias?: number;
    };
    erros: {
      linha: number | null; tipo: string; campo: string;
      mensagem: string; nome?: string;
    }[];
    pendencias: {
      linha: number | null; tipo: string; campo: string;
      mensagem: string; nome?: string;
    }[];
  };
}
