"""Pre-checagem somente leitura para aplicar as migrations da Fase 1.

Classifica o alias ``erp`` sem gravar nada e sem mostrar segredo ou
dado pessoal. A sequencia antiga (``--fake-initial`` para tudo) so e
segura num subconjunto dos cenarios: ela registra apenas as
migrations *iniciais* cujas tabelas existem e executa de verdade as
seguintes dos apps internos. Se os registros internos estiverem
ausentes/parciais mas o schema ja for o atual, isso quebra no meio
(ex.: ``contenttypes.0002`` tenta remover a coluna ``name``, que ja
nao existe) depois de ja ter criado as tabelas da plataforma.

Cenarios liberados por esta pre-checagem:

- ``pronto_aluno``: registros internos completos, ``aluno`` sem
  registro e sem tabelas ``plataforma_*`` -> aplicar so o app
  ``aluno`` no alias ``erp`` (0001 e no-op; 0002/0003 criam).
- ``pronto_registrar_internas``: nenhum registro em
  ``django_migrations``, tabelas internas ja no schema atual e sem
  ``plataforma_*`` -> registrar (``--fake``) os apps internos nesta
  ordem e so depois aplicar ``aluno``.
- ``pronto_0004``: 0001-0003 aplicadas, tabelas base presentes e
  so a ``0004`` (vinculo do responsavel) pendente -> aplicar so o
  app ``aluno`` no alias ``erp`` cria a tabela nova.
- ``pronto_0005``: 0001-0004 aplicadas, 6 de 7 tabelas
  ``plataforma_*`` presentes e so a ``0005`` (convite de
  aluno/instrutor, B02) pendente -> aplicar so o app ``aluno``
  no alias ``erp`` aplica a 0005 e a 0006 em sequencia.
- ``pronto_0006``: 0001-0005 aplicadas, tabelas presentes e so
  a ``0006`` (academia_id no dominio, B01) pendente.
- ``pronto_0007``: 0001-0006 aplicadas e so a ``0007`` (dois
  fatores do dono, B07) pendente.
- ``pronto_0008``: 0001-0007 aplicadas e so a ``0008``
  (importador/onboarding) pendente.
- ``pronto_0009``: 0001-0008 aplicadas e so a ``0009``
  (consentimento/solicitacao LGPD, Fase 6) pendente.
- ``pronto_0010``: 0001-0009 aplicadas e so a ``0010``
  (sobrenome do instrutor) pendente.
- ``pronto_0011``: 0001-0010 aplicadas e ``0011``/``0012``
  pendentes (validade da avaliacao e funil da aula).
- ``pronto_0012``: 0001-0011 aplicadas e so a ``0012``
  (conversao da aula experimental) pendente.
- ``pronto_0013``: 0001-0012 aplicadas e so a ``0013``
  (foto de perfil e logo da academia) pendente.
- ``pronto_0014``: 0001-0013 aplicadas e ``0014``-``0016``
  pendentes (sessoes, anti-reuso TOTP, dispositivo/integridade).
- ``pronto_0015``: 0001-0014 aplicadas e ``0015``/``0016``
  pendentes.
- ``pronto_0016``: 0001-0015 aplicadas e so a ``0016``
  (dispositivo confiavel e integridade multi-tenant) pendente.
- ``pronto_0022``: 0001-0021 aplicadas, 20 de 21 tabelas
  ``plataforma_*`` e so a ``0022`` (aparelhos de push) pendente.
- ``pronto_0023``: 0001-0022 aplicadas, 21 de 21 tabelas e so
  a ``0023`` (dia de vencimento do aluno) pendente.
- ``pronto_0024``: 0001-0023 aplicadas, 21 de 23 tabelas e so
  a ``0024`` (push do admin) e a ``0025`` pendentes.
- ``pronto_0025``: 0001-0024 aplicadas, 21 de 23 tabelas e so
  a ``0025`` (acesso/catracas) pendente.
- ``ja_aplicadas``: tudo registrado e tabelas/colunas presentes.

Qualquer outro estado (registros parciais/inconsistentes, tabelas da
plataforma pela metade, schema interno divergente) e ``parar``:
backup e revisao manual antes de qualquer ``migrate``.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.db.migrations.loader import MigrationLoader

APPS_INTERNOS = ("admin", "auth", "contenttypes", "sessions")
ORDEM_REGISTRO_INTERNO = ("contenttypes", "auth", "admin", "sessions")
MIGRATIONS_ALUNO = (
    "0001_baseline_fase1",
    "0002_plataforma_router_models",
    "0003_area_do_dono",
    "0004_vinculo_academia",
    "0005_convite_primeiro_acesso",
    "0006_isolamento_academia",
    "0007_dois_fatores_dono",
    "0008_importacao_onboarding",
    "0009_lgpd_consentimento_solicitacao",
    "0010_sobrenome_instrutor",
    "0011_validade_avaliacao",
    "0012_conversao_aula_experimental",
    "0013_foto_logo_imagens",
    "0014_sessoes_postgresql",
    "0015_totp_sem_reuso",
    "0016_pacote7_dispositivo_integridade",
    "0017_cobranca_saas",
    "0018_residuos_homologacao",
    "0019_gateway_academia",
    "0020_modalidades_pagamento",
    "0021_oauth_mercadopago",
    "0022_aparelho_push",
    "0023_dia_vencimento_aluno",
    "0024_push_admin",
    "0025_acesso_catracas",
)
MIGRATIONS_ATE_0003 = MIGRATIONS_ALUNO[:3]
MIGRATIONS_ATE_0004 = MIGRATIONS_ALUNO[:4]
MIGRATIONS_ATE_0005 = MIGRATIONS_ALUNO[:5]
MIGRATIONS_ATE_0006 = MIGRATIONS_ALUNO[:6]
MIGRATIONS_ATE_0007 = MIGRATIONS_ALUNO[:7]
MIGRATIONS_ATE_0008 = MIGRATIONS_ALUNO[:8]
MIGRATIONS_ATE_0009 = MIGRATIONS_ALUNO[:9]
MIGRATIONS_ATE_0010 = MIGRATIONS_ALUNO[:10]
MIGRATIONS_ATE_0011 = MIGRATIONS_ALUNO[:11]
MIGRATIONS_ATE_0012 = MIGRATIONS_ALUNO[:12]
MIGRATIONS_ATE_0013 = MIGRATIONS_ALUNO[:13]
MIGRATIONS_ATE_0014 = MIGRATIONS_ALUNO[:14]
MIGRATIONS_ATE_0015 = MIGRATIONS_ALUNO[:15]
MIGRATIONS_ATE_0016 = MIGRATIONS_ALUNO[:16]
MIGRATIONS_ATE_0017 = MIGRATIONS_ALUNO[:17]
MIGRATIONS_ATE_0018 = MIGRATIONS_ALUNO[:18]
MIGRATIONS_ATE_0019 = MIGRATIONS_ALUNO[:19]
MIGRATIONS_ATE_0020 = MIGRATIONS_ALUNO[:20]
MIGRATIONS_ATE_0021 = MIGRATIONS_ALUNO[:21]
MIGRATIONS_ATE_0022 = MIGRATIONS_ALUNO[:22]
MIGRATIONS_ATE_0023 = MIGRATIONS_ALUNO[:23]
MIGRATIONS_ATE_0024 = MIGRATIONS_ALUNO[:24]
TABELAS_VIVAS = (
    "aluno", "instrutor", "treino", "exercicio", "avaliacao_fisica",
    "planos", "pagamentos", "auth_user", "aulas_experimentais",
    "notificacoes",
)
TABELAS_INTERNAS = (
    "auth_group", "auth_group_permissions", "auth_permission",
    "auth_user", "auth_user_groups", "auth_user_user_permissions",
    "django_admin_log", "django_content_type", "django_session",
)
TABELAS_PLATAFORMA = (
    "plataforma_academia",
    "plataforma_configuracao_academia",
    "plataforma_modulo_academia",
    "plataforma_convite_academia",
    "plataforma_auditoria",
    "plataforma_vinculo_academia",
    "plataforma_convite_primeiro_acesso",
    "plataforma_dois_fatores_dono",
    "plataforma_lote_importacao",
    "plataforma_item_importacao",
    "plataforma_conferencia_cadastro",
    "plataforma_consentimento_titular",
    "plataforma_solicitacao_titular",
    "plataforma_imagem",
    "plataforma_dispositivo_confiavel",
    "plataforma_assinatura_saas",
    "plataforma_cobranca_saas",
    "plataforma_gateway_academia",
    "plataforma_assinatura_aluno",
    "plataforma_cobranca_aluno",
    "plataforma_aparelho_push",
    "plataforma_acesso_academia",
    "plataforma_registro_acesso",
)
TABELAS_BASE = TABELAS_PLATAFORMA[:5]
TABELA_VINCULO = TABELAS_PLATAFORMA[5]
TABELA_PRIMEIRO_ACESSO = TABELAS_PLATAFORMA[6]
TABELAS_ATE_0004 = TABELAS_PLATAFORMA[:6]
TABELAS_ATE_0006 = TABELAS_PLATAFORMA[:7]
TABELA_DOIS_FATORES = TABELAS_PLATAFORMA[7]
TABELAS_ATE_0007 = TABELAS_PLATAFORMA[:8]
TABELAS_0008 = TABELAS_PLATAFORMA[8:11]
TABELAS_0009 = TABELAS_PLATAFORMA[11:13]
TABELA_IMAGEM = TABELAS_PLATAFORMA[13]
TABELA_DISPOSITIVO = TABELAS_PLATAFORMA[14]
TABELA_APARELHO_PUSH = TABELAS_PLATAFORMA[20]
TABELAS_ATE_0013 = TABELAS_PLATAFORMA[:14]
TABELAS_ATE_0016 = TABELAS_PLATAFORMA[:15]
TABELAS_0017 = TABELAS_PLATAFORMA[15:17]
TABELAS_ATE_0012 = TABELAS_PLATAFORMA[:13]
TABELAS_ATE_0008 = TABELAS_PLATAFORMA[:11]
TABELAS_DOMINIO_TENANT = (
    "aluno", "instrutor", "planos", "pagamentos", "notificacoes",
    "aulas_experimentais", "treino", "exercicio",
    "avaliacao_fisica",
)
COLUNAS_0003 = {
    "plataforma_academia": {
        "nome_responsavel", "status_anterior", "trial_termina_em",
        "implantacao_dados_conferidos", "implantacao_config_revisada",
    },
    "plataforma_convite_academia": {"enviado_em"},
}
# Schema interno atual esperado antes de registrar qualquer --fake:
# (tabela, coluna) -> tamanho maximo (None = so existir).
COLUNAS_INTERNAS_ATUAIS = {
    ("django_content_type", "app_label"): 100,
    ("django_content_type", "model"): 100,
    ("auth_user", "username"): 150,
    ("auth_user", "email"): 254,
    ("auth_user", "first_name"): 150,
    ("auth_user", "last_name"): 150,
    ("auth_permission", "name"): 255,
    ("auth_group", "name"): 150,
}


def classificar(registros, tabelas, colunas, migrations_internas):
    """Retorna (cenario, motivos). Funcao pura, provada por testes.

    ``registros``: set de (app, nome) em django_migrations.
    ``tabelas``: set de tabelas existentes.
    ``colunas``: {tabela: {coluna: tamanho_ou_None}}.
    ``migrations_internas``: set de (app, nome) dos apps internos.
    """
    motivos = []
    internas_registradas = registros & migrations_internas
    aluno_registradas = {
        nome for app, nome in registros if app == "aluno"}
    dois_fatores_existe = TABELA_DOIS_FATORES in tabelas
    tabelas_0008_existentes = {
        t for t in TABELAS_0008 if t in tabelas}
    tabelas_0009_existentes = {
        t for t in TABELAS_0009 if t in tabelas}
    plataforma_existentes = {
        t for t in TABELAS_PLATAFORMA if t in tabelas}
    base_existentes = {t for t in TABELAS_BASE if t in tabelas}
    vinculo_existe = TABELA_VINCULO in tabelas
    primeiro_acesso_existe = TABELA_PRIMEIRO_ACESSO in tabelas
    ate_0004_existentes = {
        t for t in TABELAS_ATE_0004 if t in tabelas}

    faltando_vivas = [t for t in TABELAS_VIVAS if t not in tabelas]
    if faltando_vivas:
        motivos.append(
            "tabelas vivas ausentes: " + ", ".join(faltando_vivas))
    faltando_internas = [t for t in TABELAS_INTERNAS if t not in tabelas]
    if faltando_internas:
        motivos.append(
            "tabelas internas ausentes: " + ", ".join(faltando_internas))

    # Schema interno precisa ser o atual para qualquer --fake ser
    # honesto; coluna name em django_content_type = schema antigo.
    if "name" in colunas.get("django_content_type", {}):
        motivos.append(
            "django_content_type ainda tem a coluna name (schema "
            "anterior a contenttypes.0002); nao registrar --fake")
    for (tabela, coluna), tamanho in COLUNAS_INTERNAS_ATUAIS.items():
        atual = colunas.get(tabela, {}).get(coluna, "ausente")
        if atual == "ausente":
            motivos.append(f"coluna ausente: {tabela}.{coluna}")
        elif atual is not None and tamanho is not None and atual != tamanho:
            motivos.append(
                f"tamanho divergente: {tabela}.{coluna}={atual} "
                f"(esperado {tamanho})")

    if base_existentes and len(base_existentes) != len(TABELAS_BASE):
        motivos.append(
            "tabelas plataforma_* pela metade: "
            + ", ".join(sorted(base_existentes)))
    if aluno_registradas and aluno_registradas not in (
            set(MIGRATIONS_ALUNO), set(MIGRATIONS_ATE_0024),
            set(MIGRATIONS_ATE_0023),
            set(MIGRATIONS_ATE_0022),
            set(MIGRATIONS_ATE_0021),
            set(MIGRATIONS_ATE_0020),
            set(MIGRATIONS_ATE_0019),
            set(MIGRATIONS_ATE_0018),
            set(MIGRATIONS_ATE_0017),
            set(MIGRATIONS_ATE_0016),
            set(MIGRATIONS_ATE_0015),
            set(MIGRATIONS_ATE_0014), set(MIGRATIONS_ATE_0013),
            set(MIGRATIONS_ATE_0012),
            set(MIGRATIONS_ATE_0011),
            set(MIGRATIONS_ATE_0010), set(MIGRATIONS_ATE_0009),
            set(MIGRATIONS_ATE_0008), set(MIGRATIONS_ATE_0007),
            set(MIGRATIONS_ATE_0006), set(MIGRATIONS_ATE_0005),
            set(MIGRATIONS_ATE_0004), set(MIGRATIONS_ATE_0003)):
        motivos.append(
            "registros aluno parciais: "
            + ", ".join(sorted(aluno_registradas)))

    if motivos:
        return "parar", motivos

    if TABELA_IMAGEM in tabelas and aluno_registradas not in (
            set(MIGRATIONS_ALUNO), set(MIGRATIONS_ATE_0024),
            set(MIGRATIONS_ATE_0023),
            set(MIGRATIONS_ATE_0022),
            set(MIGRATIONS_ATE_0021),
            set(MIGRATIONS_ATE_0020),
            set(MIGRATIONS_ATE_0019),
            set(MIGRATIONS_ATE_0018),
            set(MIGRATIONS_ATE_0017),
            set(MIGRATIONS_ATE_0016),
            set(MIGRATIONS_ATE_0015),
            set(MIGRATIONS_ATE_0014), set(MIGRATIONS_ATE_0013)):
        return "parar", [
            "plataforma_imagem ja existe sem a 0013 registrada; "
            "revisao manual antes de aplicar"]

    if TABELA_APARELHO_PUSH in tabelas and aluno_registradas not in (
            set(MIGRATIONS_ALUNO), set(MIGRATIONS_ATE_0024),
            set(MIGRATIONS_ATE_0023),
            set(MIGRATIONS_ATE_0022)):
        return "parar", [
            "plataforma_aparelho_push ja existe sem a 0022 "
            "registrada; revisao manual antes de aplicar"]

    if aluno_registradas == set(MIGRATIONS_ALUNO):
        if len(plataforma_existentes) != len(TABELAS_PLATAFORMA):
            return "parar", [
                "aluno registrado como aplicado, mas tabelas "
                "plataforma_* ausentes (registro sem tabela)"]
        for tabela, esperadas in COLUNAS_0003.items():
            faltando = esperadas - set(colunas.get(tabela, {}))
            if faltando:
                return "parar", [
                    f"colunas da 0003 ausentes em {tabela}: "
                    + ", ".join(sorted(faltando))]
        if internas_registradas != migrations_internas:
            return "parar", [
                "aluno aplicado, mas registros internos incompletos"]
        sem_tenant = [
            t for t in TABELAS_DOMINIO_TENANT
            if "academia_id" not in colunas.get(t, {})]
        if sem_tenant:
            return "parar", [
                "0006 registrada, mas academia_id ausente em: "
                + ", ".join(sem_tenant)]
        if "academia_id" not in colunas.get(
                TABELA_PRIMEIRO_ACESSO, {}):
            return "parar", [
                "0006 registrada, mas convite de primeiro acesso "
                "sem academia_id"]
        if "sobrenome" not in colunas.get("instrutor", {}):
            return "parar", [
                "0010 registrada, mas instrutor sem sobrenome"]
        if "validade_ate" not in colunas.get("avaliacao_fisica", {}):
            return "parar", [
                "0011 registrada, mas avaliacao_fisica sem "
                "validade_ate"]
        if "cod_aluno_convertido" not in colunas.get(
                "aulas_experimentais", {}):
            return "parar", [
                "0012 registrada, mas aulas_experimentais sem "
                "cod_aluno_convertido"]
        if "dados" not in colunas.get(TABELA_IMAGEM, {}):
            return "parar", [
                "0013 registrada, mas plataforma_imagem sem "
                "a coluna dados"]
        if "django_session" not in tabelas:
            return "parar", [
                "0014 registrada, mas django_session ausente "
                "no alias erp"]
        if "ultimo_passo_totp" not in colunas.get(
                TABELA_DOIS_FATORES, {}):
            return "parar", [
                "0015 registrada, mas plataforma_dois_fatores_dono "
                "sem ultimo_passo_totp"]
        if "oauth_refresh_token_cifrado" not in colunas.get(
                "plataforma_gateway_academia", {}):
            return "parar", [
                "0021 registrada, mas plataforma_gateway_academia "
                "sem oauth_refresh_token_cifrado"]
        if "token" not in colunas.get(TABELA_APARELHO_PUSH, {}):
            return "parar", [
                "0022 registrada, mas plataforma_aparelho_push "
                "sem a coluna token"]
        if "dia_vencimento" not in colunas.get("aluno", {}):
            return "parar", [
                "0023 registrada, mas aluno sem dia_vencimento"]
        if "chave_conector_hash" not in colunas.get(
                "plataforma_acesso_academia", {}):
            return "parar", [
                "0025 registrada, mas plataforma_acesso_academia "
                "sem chave_conector_hash"]
        if "liberado" not in colunas.get(
                "plataforma_registro_acesso", {}):
            return "parar", [
                "0025 registrada, mas plataforma_registro_acesso "
                "sem a coluna liberado"]
        if "familia_hash" not in colunas.get(TABELA_DISPOSITIVO, {}):
            return "parar", [
                "0016 registrada, mas plataforma_dispositivo_"
                "confiavel sem familia_hash"]
        return "ja_aplicadas", []

    if aluno_registradas == set(MIGRATIONS_ATE_0024):
        if len(plataforma_existentes) != len(TABELAS_PLATAFORMA) - 2:
            return "parar", [
                "0001-0024 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0025"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0024 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0025", []

    if aluno_registradas == set(MIGRATIONS_ATE_0023):
        if len(plataforma_existentes) != len(TABELAS_PLATAFORMA) - 2:
            return "parar", [
                "0001-0023 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0024"]
        if "dia_vencimento" not in colunas.get("aluno", {}):
            return "parar", [
                "0023 registrada, mas aluno sem dia_vencimento"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0023 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0024", []

    if aluno_registradas == set(MIGRATIONS_ATE_0022):
        if len(plataforma_existentes) != len(TABELAS_PLATAFORMA) - 2:
            return "parar", [
                "0001-0022 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0023"]
        if "dia_vencimento" in colunas.get("aluno", {}):
            return "parar", [
                "aluno.dia_vencimento ja existe sem a 0023 "
                "registrada; revisao manual antes de aplicar"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0022 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0023", []

    if aluno_registradas == set(MIGRATIONS_ATE_0021):
        if len(plataforma_existentes) != len(TABELAS_PLATAFORMA) - 3 \
                or TABELA_APARELHO_PUSH in tabelas:
            return "parar", [
                "0001-0021 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0022"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0021 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0022", []

    if aluno_registradas == set(MIGRATIONS_ATE_0020):
        if len(plataforma_existentes) != len(TABELAS_PLATAFORMA) - 3:
            return "parar", [
                "0001-0020 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0021"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0020 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0021", []

    if aluno_registradas == set(MIGRATIONS_ATE_0019):
        if len(plataforma_existentes) != len(TABELAS_PLATAFORMA) - 5:
            return "parar", [
                "0001-0019 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0020"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0019 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0020", []

    if aluno_registradas == set(MIGRATIONS_ATE_0018):
        if len(plataforma_existentes) != len(TABELAS_PLATAFORMA) - 6:
            return "parar", [
                "0001-0018 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0019"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0018 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0019", []

    if aluno_registradas == set(MIGRATIONS_ATE_0017):
        if len(plataforma_existentes) != len(TABELAS_PLATAFORMA) - 6:
            return "parar", [
                "0001-0017 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0018"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0017 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0018", []

    if aluno_registradas == set(MIGRATIONS_ATE_0016):
        if {t for t in TABELAS_ATE_0016 if t in tabelas} != \
                set(TABELAS_ATE_0016) or any(
                    t in tabelas for t in TABELAS_0017):
            return "parar", [
                "0001-0016 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0017"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0016 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0017", []

    if aluno_registradas == set(MIGRATIONS_ATE_0015):
        if {t for t in TABELAS_ATE_0013 if t in tabelas} != \
                set(TABELAS_ATE_0013) or TABELA_DISPOSITIVO in tabelas:
            return "parar", [
                "0001-0015 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0016"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0015 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0016", []

    if aluno_registradas == set(MIGRATIONS_ATE_0014):
        if {t for t in TABELAS_ATE_0013 if t in tabelas} != \
                set(TABELAS_ATE_0013) or TABELA_DISPOSITIVO in tabelas:
            return "parar", [
                "0001-0014 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0015"]
        if "ultimo_passo_totp" in colunas.get(TABELA_DOIS_FATORES, {}):
            return "parar", [
                "ultimo_passo_totp ja existe sem a 0015 registrada; "
                "revisao manual antes de aplicar"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0014 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0015", []

    if aluno_registradas == set(MIGRATIONS_ATE_0013):
        if {t for t in TABELAS_ATE_0013 if t in tabelas} != \
                set(TABELAS_ATE_0013) or TABELA_DISPOSITIVO in tabelas:
            return "parar", [
                "0001-0013 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0014"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0013 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0014", []

    if aluno_registradas == set(MIGRATIONS_ATE_0012):
        if {t for t in TABELAS_ATE_0012 if t in tabelas} != \
                set(TABELAS_ATE_0012) or TABELA_IMAGEM in tabelas:
            return "parar", [
                "0001-0012 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0013"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0012 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0013", []

    if aluno_registradas == set(MIGRATIONS_ATE_0011):
        if {t for t in TABELAS_ATE_0012 if t in tabelas} != \
                set(TABELAS_ATE_0012) or TABELA_IMAGEM in tabelas:
            return "parar", [
                "0001-0011 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0012"]
        if "cod_aluno_convertido" in colunas.get(
                "aulas_experimentais", {}):
            return "parar", [
                "aulas_experimentais ja tem cod_aluno_convertido "
                "sem a 0012 registrada; revisao manual antes de "
                "aplicar"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0011 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0012", []

    if aluno_registradas == set(MIGRATIONS_ATE_0010):
        if {t for t in TABELAS_ATE_0012 if t in tabelas} != \
                set(TABELAS_ATE_0012) or TABELA_IMAGEM in tabelas:
            return "parar", [
                "0001-0010 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0011"]
        if "validade_ate" in colunas.get("avaliacao_fisica", {}):
            return "parar", [
                "avaliacao_fisica ja tem validade_ate sem a 0011 "
                "registrada; revisao manual antes de aplicar"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0010 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0011", []

    if aluno_registradas == set(MIGRATIONS_ATE_0009):
        if {t for t in TABELAS_ATE_0012 if t in tabelas} != \
                set(TABELAS_ATE_0012) or TABELA_IMAGEM in tabelas:
            return "parar", [
                "0001-0009 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0010"]
        if "sobrenome" in colunas.get("instrutor", {}):
            return "parar", [
                "instrutor ja tem sobrenome sem a 0010 registrada; "
                "revisao manual antes de aplicar"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0009 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0010", []

    if aluno_registradas == set(MIGRATIONS_ATE_0008):
        if {t for t in TABELAS_ATE_0008 if t in tabelas} != \
                set(TABELAS_ATE_0008) \
                or tabelas_0009_existentes:
            return "parar", [
                "0001-0008 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0009"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0008 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0009", []

    if aluno_registradas == set(MIGRATIONS_ATE_0007):
        if {t for t in TABELAS_ATE_0007 if t in tabelas} != \
                set(TABELAS_ATE_0007) or tabelas_0008_existentes \
                or tabelas_0009_existentes:
            return "parar", [
                "0001-0007 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0008"]
        sem_tenant = [
            t for t in TABELAS_DOMINIO_TENANT
            if "academia_id" not in colunas.get(t, {})]
        if sem_tenant:
            return "parar", [
                "0006 registrada, mas academia_id ausente em: "
                + ", ".join(sem_tenant)]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0007 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0008", []

    if aluno_registradas == set(MIGRATIONS_ATE_0006):
        if {t for t in TABELAS_ATE_0006 if t in tabelas} != \
                set(TABELAS_ATE_0006) or dois_fatores_existe \
                or tabelas_0008_existentes \
                or tabelas_0009_existentes:
            return "parar", [
                "0001-0006 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0007"]
        sem_tenant = [
            t for t in TABELAS_DOMINIO_TENANT
            if "academia_id" not in colunas.get(t, {})]
        if sem_tenant:
            return "parar", [
                "0006 registrada, mas academia_id ausente em: "
                + ", ".join(sem_tenant)]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0006 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0007", []

    if aluno_registradas == set(MIGRATIONS_ATE_0005):
        if {t for t in TABELAS_ATE_0006 if t in tabelas} != \
                set(TABELAS_ATE_0006) or dois_fatores_existe:
            return "parar", [
                "0001-0005 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0006"]
        com_tenant = [
            t for t in TABELAS_DOMINIO_TENANT
            if "academia_id" in colunas.get(t, {})]
        if com_tenant:
            return "parar", [
                "academia_id ja existe sem registro da 0006 em: "
                + ", ".join(com_tenant)
                + "; aplicacao parcial, revisar com backup"]
        if "academia_id" in colunas.get(TABELA_PRIMEIRO_ACESSO, {}):
            return "parar", [
                "convite de primeiro acesso ja tem academia_id "
                "sem registro da 0006; aplicacao parcial"]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0005 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0006", []

    if aluno_registradas == set(MIGRATIONS_ATE_0004):
        if len(ate_0004_existentes) != len(TABELAS_ATE_0004) \
                or primeiro_acesso_existe \
                or tabelas_0008_existentes \
                or tabelas_0009_existentes:
            return "parar", [
                "0001-0004 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0005"]
        for tabela, esperadas in COLUNAS_0003.items():
            faltando = esperadas - set(colunas.get(tabela, {}))
            if faltando:
                return "parar", [
                    f"colunas da 0003 ausentes em {tabela}: "
                    + ", ".join(sorted(faltando))]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0004 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0005", []

    if aluno_registradas == set(MIGRATIONS_ATE_0003):
        if len(base_existentes) != len(TABELAS_BASE) or vinculo_existe \
                or tabelas_0008_existentes \
                or tabelas_0009_existentes:
            return "parar", [
                "0001-0003 registradas, mas tabelas plataforma_* "
                "divergentes do esperado para aplicar a 0004"]
        for tabela, esperadas in COLUNAS_0003.items():
            faltando = esperadas - set(colunas.get(tabela, {}))
            if faltando:
                return "parar", [
                    f"colunas da 0003 ausentes em {tabela}: "
                    + ", ".join(sorted(faltando))]
        if internas_registradas != migrations_internas:
            return "parar", [
                "0001-0003 aplicadas, mas registros internos "
                "incompletos"]
        return "pronto_0004", []

    if plataforma_existentes:
        return "parar", [
            "tabelas plataforma_* existem sem registro completo do "
            "app aluno; nao reaplicar por cima"]

    if internas_registradas == migrations_internas:
        return "pronto_aluno", []
    if not registros:
        return "pronto_registrar_internas", []
    return "parar", [
        "registros internos parciais/inconsistentes: "
        f"{len(internas_registradas)} de {len(migrations_internas)}; "
        "--fake-initial executaria migrations internas nao-iniciais "
        "sobre schema atual e quebraria no meio"]


def coletar_estado():
    """Le (somente leitura) o alias erp e classifica o cenario.

    Retorna dict com cenario, motivos, registros, tabelas e as
    migrations do app aluno ainda pendentes, na ordem do disco.
    Reusado pelo ritual automatizado (ritual_migrations) para a
    pre e a pos-checagem serem exatamente a mesma classificacao.
    Nao mostra segredo nem dado pessoal.
    """
    if "erp" not in settings.DATABASES:
        raise CommandError(
            "Alias erp nao configurado: preencha ERP_DB_HOST, "
            "ERP_DB_NAME, ERP_DB_USER e ERP_DB_PASSWORD no .env "
            "local. Nada foi lido nem gravado.")
    conexao = connections["erp"]
    try:
        with conexao.cursor() as cursor:
            if conexao.vendor == "postgresql":
                cursor.execute("SET TRANSACTION READ ONLY")
            tabelas = set(conexao.introspection.table_names(cursor))
            colunas = {}
            for tabela in tabelas:
                descricao = conexao.introspection.get_table_description(
                    cursor, tabela)
                colunas[tabela] = {
                    campo.name: campo.internal_size
                    for campo in descricao
                }
            registros = set()
            if "django_migrations" in tabelas:
                cursor.execute(
                    "SELECT app, name FROM django_migrations")
                registros = {
                    (app, nome) for app, nome in cursor.fetchall()}
        loader = MigrationLoader(conexao, load=False)
        loader.load_disk()
        migrations_internas = {
            chave for chave in loader.disk_migrations
            if chave[0] in APPS_INTERNOS
        }
        migrations_aluno_disco = sorted(
            nome for app, nome in loader.disk_migrations
            if app == "aluno")
    except CommandError:
        raise
    except Exception as exc:
        raise CommandError(
            "Falha na pre-checagem somente leitura "
            f"({exc.__class__.__name__}). Confira o .env local e "
            "rode validar_conexao_orm. Nada foi gravado."
        ) from exc
    finally:
        conexao.close()
    cenario, motivos = classificar(
        registros, tabelas, colunas, migrations_internas)
    aplicadas = {nome for app, nome in registros if app == "aluno"}
    pendentes = [
        nome for nome in migrations_aluno_disco
        if nome not in aplicadas]
    return {
        "cenario": cenario,
        "motivos": motivos,
        "registros": registros,
        "tabelas": tabelas,
        "colunas": colunas,
        "pendentes": pendentes,
        "migrations_aluno_disco": migrations_aluno_disco,
        "tabelas_plataforma_presentes": sum(
            t in tabelas for t in TABELAS_PLATAFORMA),
        "tabelas_plataforma_total": len(TABELAS_PLATAFORMA),
    }


class Command(BaseCommand):
    help = (
        "Pre-checagem somente leitura das migrations da Fase 1 no "
        "alias erp: classifica o cenario e diz o proximo comando "
        "seguro, sem gravar nada."
    )

    def handle(self, *args, **options):
        estado = coletar_estado()
        cenario = estado["cenario"]
        motivos = estado["motivos"]
        registros = estado["registros"]
        tabelas = estado["tabelas"]
        self.stdout.write(f"Cenario: {cenario}")
        self.stdout.write(
            f"Registros em django_migrations: {len(registros)}; "
            f"tabelas plataforma_*: "
            f"{estado['tabelas_plataforma_presentes']} de "
            f"{estado['tabelas_plataforma_total']}.")
        if cenario == "parar":
            for motivo in motivos:
                self.stdout.write(self.style.ERROR(f"PARAR: {motivo}"))
            raise CommandError(
                "Pre-checagem mandou parar. Nao rode migrate; faca o "
                "backup e revise o cenario com o roteiro em "
                "docs/fase1/aplicar-migrations.md.")
        if cenario == "ja_aplicadas":
            self.stdout.write(self.style.SUCCESS(
                "Migrations ja aplicadas; nenhum migrate necessario. "
                "Valide /dono/ e as telas da academia."))
        elif cenario in ("pronto_aluno", "pronto_0004", "pronto_0005",
                         "pronto_0006", "pronto_0007",
                         "pronto_0008", "pronto_0009",
                         "pronto_0010", "pronto_0011", "pronto_0012",
                         "pronto_0013", "pronto_0014", "pronto_0015",
                         "pronto_0016", "pronto_0017",
                         "pronto_0018", "pronto_0019",
                         "pronto_0020", "pronto_0021", "pronto_0022",
                         "pronto_0023", "pronto_0024",
                         "pronto_0025"):
            self.stdout.write(self.style.SUCCESS(
                "Registros internos completos. Apos backup conferido "
                "e plano conferido, o comando de aplicacao e: "
                "python manage.py migrate aluno --database=erp"))
        else:
            ordem = ", ".join(ORDEM_REGISTRO_INTERNO)
            self.stdout.write(self.style.SUCCESS(
                "Sem registros e schema interno atual. Apos backup "
                "conferido, registrar as internas com --fake nesta "
                f"ordem ({ordem}) e so depois: "
                "python manage.py migrate aluno --database=erp"))
