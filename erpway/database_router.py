"""Roteamento das tabelas da plataforma e das sessões para ``erp``.

Sessões (C01) vivem no PostgreSQL ``erp``, compartilhadas entre
workers e sobrevivendo a restart; os models antigos seguem no
alias ``default`` e os models espelho ja usam
``.using("erp")`` explicitamente nas camadas de leitura/escrita.
Este router cuida somente dos models novos da plataforma
(academia, configuracao, modulos/flags, convite e auditoria):

- leitura/escrita vao para ``erp`` quando o alias esta configurado;
- sem o alias, nao inventa destino (retorna ``None`` e o Django usa
  o comportamento padrao), mas a migration dessas tabelas nunca e
  permitida no ``default`` -- tabela de produto nao nasce no SQLite
  local por um ``migrate`` distraido;
- os demais apps nao sao bloqueados no ``erp``: o primeiro
  registro das migrations internas do Django cujas tabelas ja
  existem no PostgreSQL precisa ser possivel (ver
  docs/fase1/aplicar-migrations.md; --fake-initial para tudo foi
  provado inseguro com registros parciais).
"""

from django.conf import settings

MODELS_PLATAFORMA = frozenset({
    "academia",
    "configuracaoacademia",
    "moduloacademia",
    "conviteacademia",
    "conviteprimeiroacesso",
    "vinculoacademia",
    "auditoriaplataforma",
    "doisfatoresdono",
    "loteimportacao",
    "itemimportacao",
    "conferenciacadastro",
    "consentimentotitular",
    "solicitacaotitular",
    "imagemarmazenada",
    "assinaturasaas",
    "cobrancasaas",
    "gatewayacademia",
    "assinaturaaluno",
    "cobrancaaluno",
    "aparelhopush",
})


def _eh_sessao(model):
    return model._meta.app_label == "sessions"


def _eh_model_plataforma(model):
    return (
        model._meta.app_label == "aluno"
        and model._meta.model_name in MODELS_PLATAFORMA
    )


class PlataformaRouter:
    """Mantem as tabelas da plataforma no PostgreSQL (alias erp)."""

    def db_for_read(self, model, **hints):
        if (_eh_model_plataforma(model) or _eh_sessao(model)) \
                and "erp" in settings.DATABASES:
            return "erp"
        return None

    def db_for_write(self, model, **hints):
        if (_eh_model_plataforma(model) or _eh_sessao(model)) \
                and "erp" in settings.DATABASES:
            return "erp"
        return None

    def allow_relation(self, obj1, obj2, **hints):
        # Convite/auditoria apontam para auth_user, que vive no mesmo
        # PostgreSQL; a relacao e legitima mesmo se o usuario tiver
        # sido lido pelo alias default em algum fluxo de login.
        if _eh_model_plataforma(type(obj1)) or _eh_model_plataforma(type(obj2)):
            return True
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label == "aluno" and model_name in MODELS_PLATAFORMA:
            return db == "erp"
        if app_label == "sessions" and "erp" in settings.DATABASES:
            # Sessão só nasce no PostgreSQL; migrate distraído no
            # default não recria a tabela no SQLite efêmero (C01).
            return db == "erp"
        return None
