"""Importador assistido: parse, validacao, gravacao e conferencia.

Fachada de compatibilidade: codigo novo pode importar do
submodulo do passo; os nomes historicos seguem aqui.
"""

from .base import ErroImportacao, alias, tabelas_disponiveis, _sem_acento, _chave, _texto, _digitos  # noqa: F401
from .parse import modelo_csv, ler_arquivo, _normalizar_linha, _ler_csv, _ler_xlsx, _decimal, _data, _vencimento, _cpf_valido, _email_valido, _status  # noqa: F401
from .validacao import _existentes, _indice, validar, _duplicado_contra_academia, _email_placeholder, _pendencias_do_item  # noqa: F401
from .gravacao import importar, _dados_iniciais, _resolver_ref, _criar_registro  # noqa: F401
from .conferencia import conferencia_pos_importacao, _movimentacoes, desfazer_lote  # noqa: F401

__all__ = ['ErroImportacao', 'alias', 'tabelas_disponiveis', '_sem_acento', '_chave', '_texto', '_digitos', 'modelo_csv', 'ler_arquivo', '_normalizar_linha', '_ler_csv', '_ler_xlsx', '_decimal', '_data', '_vencimento', '_cpf_valido', '_email_valido', '_status', '_existentes', '_indice', 'validar', '_duplicado_contra_academia', '_email_placeholder', '_pendencias_do_item', 'importar', '_dados_iniciais', '_resolver_ref', '_criar_registro', 'conferencia_pos_importacao', '_movimentacoes', 'desfazer_lote']
from .base import COLUNAS, LINHAS_MAXIMAS, TABELAS_IMPORTACAO, TAMANHO_MAXIMO  # noqa: F401
