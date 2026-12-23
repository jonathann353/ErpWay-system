"""Compatibilidade (Fase 2): ``dois_fatores`` vive em
``aluno.dominios.plataforma.dois_fatores``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.plataforma.dois_fatores import (  # noqa: F401
    PASSO_SEGUNDOS,
    JANELA_PASSOS,
    QTD_CODIGOS_RECUPERACAO,
    chave_configurada,
    _chave,
    gerar_segredo,
    _fluxo,
    cifrar_segredo,
    decifrar_segredo,
    codigo_totp,
    _codigo_do_passo,
    codigo_confere,
    url_otpauth,
    qr_svg_data_uri,
    gerar_codigos_recuperacao,
    hash_codigo_recuperacao,
    _normalizar_recuperacao,
    consumir_codigo_recuperacao,
)
