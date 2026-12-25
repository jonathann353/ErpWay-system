"""Escritas ORM por dominio, com fallback seguro sem duplicar.

Fachada de compatibilidade dos nomes historicos; codigo novo
importa do submodulo do dominio. Regra do fallback: sem alias
`erp` ou sem conexao antes de escrever, caminho anterior; falha
de insercao apos comecar nao repete (duplicaria); atualizacao
idempotente pode cair para o caminho anterior.
"""

from .base import _conexao_disponivel, _escrever, _carimbar, _exigir_tenant, _decimal, _texto, _opcional, _inteiro  # noqa: F401
from .academia import salvar_plano, agendar_aula_experimental, atualizar_aula_experimental, _status_aluno_texto, _preparar_aluno, criar_aluno, _preparar_edicao, atualizar_aluno, _preparar_instrutor, criar_instrutor, atualizar_instrutor, excluir_ou_inativar  # noqa: F401
from .notificacoes import gravar_notificacoes, marcar_notificacoes_lidas  # noqa: F401
from .pagamentos import registrar_pagamento, atualizar_status_pagamento, _linha_pagamento_dict, registrar_intencao_pix, concluir_intencao_pix, liberar_intencao_pix  # noqa: F401
from .contas import atualizar_senha_usuario, criar_usuario  # noqa: F401
from .treinos import criar_treino, criar_exercicios, salvar_avaliacao, marcar_exercicio_concluido, sincronizar_conclusao_treino, atualizar_exercicio  # noqa: F401
from .base import (  # noqa: F401
    AlunoEspelho, AulaExperimentalEspelho, AvaliacaoFisicaEspelho,
    ExercicioEspelho, InstrutorEspelho, NotificacaoEspelho,
    PagamentoEspelho, PlanoEspelho, TreinoEspelho, get_user_model,
    orm_configurado,
)

__all__ = ['_conexao_disponivel', '_escrever', '_carimbar', '_exigir_tenant', '_decimal', '_texto', '_opcional', '_inteiro', 'salvar_plano', 'agendar_aula_experimental', 'atualizar_aula_experimental', '_status_aluno_texto', '_preparar_aluno', 'criar_aluno', '_preparar_edicao', 'atualizar_aluno', '_preparar_instrutor', 'criar_instrutor', 'atualizar_instrutor', 'excluir_ou_inativar', 'gravar_notificacoes', 'marcar_notificacoes_lidas', 'registrar_pagamento', 'atualizar_status_pagamento', '_linha_pagamento_dict', 'registrar_intencao_pix', 'concluir_intencao_pix', 'liberar_intencao_pix', 'atualizar_senha_usuario', 'criar_usuario', 'criar_treino', 'criar_exercicios', 'salvar_avaliacao', 'marcar_exercicio_concluido', 'sincronizar_conclusao_treino', 'atualizar_exercicio']
