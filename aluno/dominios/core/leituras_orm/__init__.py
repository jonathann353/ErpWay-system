"""Leituras pelo ORM com fallback, divididas por dominio (Fase 3).

Fachada de compatibilidade: os nomes historicos continuam
importaveis daqui; a implementacao mora em base/academia/
pagamentos/contas/treinos.
"""

from ....models_espelho import (  # noqa: F401
    AlunoEspelho, AulaExperimentalEspelho, AvaliacaoFisicaEspelho,
    ExercicioEspelho, InstrutorEspelho, NotificacaoEspelho,
    PagamentoEspelho, PlanoEspelho, TreinoEspelho,
)
from .base import (  # noqa: F401
    ALIAS_ERP,
    _campo_filtro,
    _coluna_tenant_cache,
    _consultar,
    _filtrar_resultado_fallback,
    _filtrar_tenant,
    _ler,
    _normalizar,
    _normalizar_linha,
    _valores,
    coluna_sobrenome_instrutor_existe,
    coluna_validade_avaliacao_existe,
    coluna_conversao_aula_existe,
    coluna_dia_vencimento_aluno_existe,
    marcar_sobrenome_instrutor_ausente,
    coluna_tenant_existe,
    logger,
    orm_configurado,
)
from .academia import (  # noqa: F401
    planos, plano_por_id, aulas_experimentais, aula_experimental_por_id, alunos, instrutores, aluno_por_id, alunos_do_instrutor, linha_compartilhada, linhas_compartilhadas_por_ids, codigos_alunos_do_plano,
)
from .pagamentos import (  # noqa: F401
    pagamentos_dashboard, pagamentos_do_aluno, pagamentos_recentes, pagamento_por_mp_payment_id,
)
from .contas import (  # noqa: F401
    notificacoes_do_destinatario, usuario_por_username, codigo_por_id_auth, registro_por_id_auth, registros_por_id_auth,
)
from .treinos import (  # noqa: F401
    treinos_do_aluno, exercicios_dos_treinos, treinos_do_aluno_com_exercicios, avaliacoes_do_aluno, primeiras_avaliacoes_dos_alunos, avaliacoes_cod_instrutor, treinos_do_instrutor, avaliacoes_do_instrutor, ultimos_treinos_dos_alunos, exercicio_por_id, exercicios_do_treino, contagem_treinos_instrutor, contagem_avaliacoes_instrutor, treinos_validade, avaliacoes_validade,
)
