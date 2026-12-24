"""Compatibilidade (Fase 2): a area do dono vive em
``aluno.dominios.plataforma``. Este modulo so reexporta os
nomes historicos; nenhuma regra mora aqui.
"""

from .dominios.plataforma.academias import (  # noqa: F401
    academia_convite,
    academia_criar,
    academia_editar,
    academia_implantacao,
    academia_modulo,
    academia_revogar_admin,
    academia_status,
    academias_csv,
)
from .dominios.plataforma.base_dono import (  # noqa: F401
    CONVITE_DIAS,
    TRIAL_DIAS,
    _plataforma_disponivel,
)
from .dominios.plataforma.views_dono import (  # noqa: F401
    dono_dashboard,
    dono_dois_fatores,
    dono_login,
    dono_logout,
)
