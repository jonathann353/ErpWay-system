"""Models espelho das tabelas vivas de dominio do ERP.

Fonte: DDL real exportado em 2026-12-22 (24 tabelas, somente schema).
Todos os models usam ``managed = False``: o Django nao cria, altera nem
apaga estas tabelas. Leituras e escritas ERP-only ja passam por
eles via ``aluno/leituras_orm.py`` e ``aluno/escritas_orm.py`` no
alias ``erp``; leituras e escritas das tabelas compartilhadas
tambem ja passam por eles
(``docs/fase1/leituras-compartilhadas-orm.md`` e
``docs/fase1/escritas-compartilhadas-orm.md``).

``auth_user`` nao ganha model espelho para nao conflitar com
``django.contrib.auth``. A coluna extra ``possui_pagamento`` dessa
tabela esta registrada na comparacao do DDL e sera tratada quando a
autenticacao migrar para o ORM.
"""

from django.conf import settings
from django.db import models


class TenantMixin(models.Model):
    """Coluna de tenant do dominio (B01, migration 0006).

    Nullable na transicao: registro legado nasce nulo e so entra
    numa academia pelo backfill explicito. FK de verdade para
    plataforma_academia e criada pela migration no PostgreSQL;
    aqui e inteiro para o espelho nao acoplar os dois mundos.
    """

    academia_id = models.BigIntegerField(blank=True, null=True)

    class Meta:
        abstract = True


class InstrutorEspelho(TenantMixin):
    cod_instrutor = models.AutoField(primary_key=True)
    nome = models.CharField(max_length=100)
    # Coluna nasce na migration 0010; antes dela o codigo nao
    # seleciona nem grava este campo (degradacao honesta).
    sobrenome = models.TextField(blank=True, null=True)
    num_confef = models.CharField(max_length=100)
    telefone = models.CharField(max_length=100)
    funcao = models.CharField(max_length=100)
    data_admissao = models.DateField(blank=True, null=True)
    status = models.BooleanField(blank=True, null=True)
    email = models.TextField(blank=True, null=True)
    # Importacao futura: origem rastreavel, unico por academia.
    codigo_origem = models.CharField(max_length=80, blank=True, null=True)
    lote_importacao_id = models.BigIntegerField(blank=True, null=True)
    id_auth = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        models.DO_NOTHING,
        db_column="ID_auth",
        blank=True,
        null=True,
        related_name="instrutores_espelho",
    )

    class Meta:
        managed = False
        db_table = "instrutor"
        constraints = [
            models.UniqueConstraint(
                fields=["num_confef", "nome", "telefone"],
                name="instrutor_num_confef_nome_telefone_key",
            ),
        ]


class PlanoEspelho(TenantMixin):
    id = models.AutoField(primary_key=True)
    slug = models.TextField(unique=True)
    nome = models.TextField()
    duracao_meses = models.IntegerField()
    # numeric sem precisao/escala no DDL.
    valor_mensal = models.DecimalField(max_digits=65535, decimal_places=65535)
    matricula = models.DecimalField(
        max_digits=65535, decimal_places=65535, blank=True, null=True, default=0
    )
    condicoes = models.TextField(blank=True, null=True)
    criado_em = models.DateTimeField(blank=True, null=True)
    atualizado_em = models.DateTimeField(blank=True, null=True)
    # Importacao futura: origem rastreavel, unico por academia.
    codigo_origem = models.CharField(max_length=80, blank=True, null=True)
    lote_importacao_id = models.BigIntegerField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "planos"


class AlunoEspelho(TenantMixin):
    cod_aluno = models.AutoField(primary_key=True)
    nome = models.CharField(max_length=100)
    documento = models.CharField(max_length=14, blank=True, null=True, unique=True)
    email = models.CharField(max_length=100, unique=True)
    telefone = models.CharField(max_length=20, blank=True, null=True)
    # No DDL as duas FKs abaixo sao smallint; o Django deriva o tipo da
    # PK referenciada (integer). A divergencia esta documentada e deve
    # ser resolvida na migracao para o banco novo, nao escondida aqui.
    cod_instrutor = models.ForeignKey(
        InstrutorEspelho,
        models.DO_NOTHING,
        db_column="Cod_instrutor",
        related_name="alunos_espelho",
    )
    foto = models.CharField(max_length=500, blank=True, null=True)
    # varchar sem limite e sem check: texto livre, nao booleano.
    status = models.TextField(blank=True, null=True)
    data_nascimento = models.DateField(blank=True, null=True)
    sexo = models.TextField(blank=True, null=True)
    cod_plano = models.ForeignKey(
        PlanoEspelho,
        models.DO_NOTHING,
        db_column="Cod_plano",
        blank=True,
        null=True,
        related_name="alunos_espelho",
    )
    observacoes = models.TextField(blank=True, null=True)
    # Dia de vencimento proprio (migration 0023), junto do plano
    # no cadastro do admin. Nulo = padrao da academia
    # (aniversario da matricula ou dia fixo). Antes da 0023 o
    # codigo nao seleciona nem grava a coluna.
    dia_vencimento = models.PositiveSmallIntegerField(
        blank=True, null=True)
    # Sem FK no DDL: vinculo manual com auth_user.id, por convencao.
    id_auth = models.IntegerField(db_column="ID_auth", blank=True, null=True)
    sobrenome = models.TextField(blank=True, null=True)
    # Importacao futura: origem rastreavel, unico por academia.
    codigo_origem = models.CharField(max_length=80, blank=True, null=True)
    lote_importacao_id = models.BigIntegerField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "aluno"


class AulaExperimentalEspelho(TenantMixin):
    id = models.BigAutoField(primary_key=True)
    nome = models.TextField()
    email = models.TextField(blank=True, null=True)
    telefone = models.TextField(blank=True, null=True)
    tipo = models.TextField(default="visitante")
    # Sem FKs no DDL para plano de interesse nem instrutor.
    cod_plano_interesse = models.BigIntegerField(blank=True, null=True)
    cod_instrutor = models.BigIntegerField()
    data_aula = models.DateField()
    hora_aula = models.TimeField()
    objetivo = models.TextField(blank=True, null=True)
    observacoes = models.TextField(blank=True, null=True)
    # Funil da aula: agendada -> compareceu/faltou/cancelada
    # -> convertida. Correcao de presenca/falta e auditada.
    status = models.TextField(default="agendada")
    criado_em = models.DateTimeField()
    # Colunas da migration 0012; antes dela o codigo nao
    # seleciona nem grava estes campos (presenca funciona pelo
    # status, conversao aguarda a migration com aviso honesto).
    cod_aluno_convertido = models.BigIntegerField(
        blank=True, null=True)
    presenca_registrada_em = models.DateTimeField(
        blank=True, null=True)
    presenca_registrada_por = models.TextField(
        blank=True, null=True)
    convertida_em = models.DateTimeField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "aulas_experimentais"


class AvaliacaoFisicaEspelho(TenantMixin):
    id = models.AutoField(primary_key=True)
    cod_aluno = models.ForeignKey(
        AlunoEspelho,
        models.CASCADE,
        db_column="cod_aluno",
        related_name="avaliacoes_espelho",
    )
    cod_instrutor = models.ForeignKey(
        InstrutorEspelho,
        models.SET_NULL,
        db_column="cod_instrutor",
        blank=True,
        null=True,
        related_name="avaliacoes_espelho",
    )
    data_avaliacao = models.DateField()
    peso = models.DecimalField(max_digits=5, decimal_places=2)
    altura = models.DecimalField(max_digits=4, decimal_places=2)
    # Recalculado pelo trigger trg_calcular_imc no banco.
    imc = models.DecimalField(
        max_digits=5, decimal_places=2, blank=True, null=True
    )
    observacoes = models.TextField(blank=True, null=True)
    # Validade da avaliacao (migration 0011): ate quando ela vale
    # antes da proxima. Legado sem validade = pendente definir.
    validade_ate = models.DateField(blank=True, null=True)
    meta = models.DecimalField(
        max_digits=65535, decimal_places=65535, blank=True, null=True
    )

    class Meta:
        managed = False
        db_table = "avaliacao_fisica"


class TreinoEspelho(TenantMixin):
    cod_treino = models.AutoField(primary_key=True)
    tipo_treino = models.CharField(max_length=100)
    cod_aluno = models.ForeignKey(
        AlunoEspelho,
        models.RESTRICT,
        db_column="cod_aluno",
        related_name="treinos_espelho",
    )
    cod_instrutor = models.ForeignKey(
        InstrutorEspelho,
        models.RESTRICT,
        db_column="cod_instrutor",
        related_name="treinos_espelho",
    )
    objetivo = models.TextField(blank=True, null=True)
    observacoes = models.TextField(blank=True, null=True)
    data_inicio = models.DateField(blank=True, null=True)
    data_final = models.DateField(blank=True, null=True)
    conclusao = models.BooleanField(blank=True, null=True)
    dia_semana = models.TextField(blank=True, null=True)
    criado_em = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "treino"
        indexes = [
            models.Index(
                fields=["cod_instrutor", "-criado_em"],
                name="treino_instrutor_criado_em_idx",
            ),
        ]


class ExercicioEspelho(TenantMixin):
    cod_exercicio = models.AutoField(primary_key=True)
    serie = models.IntegerField()
    repeticao = models.IntegerField(blank=True, null=True)
    exercicio = models.TextField(blank=True, null=True)
    intervalo = models.TextField(blank=True, null=True)
    cod_treino = models.ForeignKey(
        TreinoEspelho,
        models.DO_NOTHING,
        db_column="cod_treino",
        blank=True,
        null=True,
        related_name="exercicios_espelho",
    )
    concluido = models.BooleanField(blank=True, null=True, default=False)
    carga = models.FloatField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "exercicio"


class PagamentoEspelho(TenantMixin):
    id = models.BigAutoField(primary_key=True)
    aluno = models.ForeignKey(
        AlunoEspelho,
        models.DO_NOTHING,
        db_column="aluno",
        related_name="pagamentos_espelho",
    )
    email = models.TextField()
    valor = models.DecimalField(max_digits=65535, decimal_places=65535)
    status = models.TextField(blank=True, null=True, default="pending")
    mp_payment_id = models.TextField(unique=True)
    qr_code = models.TextField(blank=True, null=True)
    qr_code_base64 = models.TextField(blank=True, null=True)
    criado_em = models.DateTimeField(blank=True, null=True)
    atualizado_em = models.DateTimeField(blank=True, null=True)
    data_pagamento = models.DateTimeField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "pagamentos"


class NotificacaoEspelho(TenantMixin):
    id = models.BigAutoField(primary_key=True)
    destinatario_papel = models.TextField()
    destinatario_codigo = models.BigIntegerField(blank=True, null=True)
    tipo = models.TextField()
    titulo = models.TextField()
    mensagem = models.TextField()
    ator_papel = models.TextField(blank=True, null=True)
    ator_codigo = models.BigIntegerField(blank=True, null=True)
    ator_nome = models.TextField(blank=True, null=True)
    entidade = models.TextField(blank=True, null=True)
    entidade_codigo = models.BigIntegerField(blank=True, null=True)
    lida = models.BooleanField(default=False)
    lida_em = models.DateTimeField(blank=True, null=True)
    criado_em = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "notificacoes"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    destinatario_papel__in=["admin", "instrutor", "aluno"]
                ),
                name="notificacoes_destinatario_papel_check",
            ),
        ]
        indexes = [
            models.Index(
                fields=["destinatario_papel", "destinatario_codigo", "-id"],
                name="notificacoes_destinatario_idx",
            ),
            models.Index(
                fields=["destinatario_papel", "destinatario_codigo", "lida"],
                name="notificacoes_nao_lidas_idx",
            ),
        ]


MODELS_ESPELHO = (
    InstrutorEspelho,
    PlanoEspelho,
    AlunoEspelho,
    AulaExperimentalEspelho,
    AvaliacaoFisicaEspelho,
    TreinoEspelho,
    ExercicioEspelho,
    PagamentoEspelho,
    NotificacaoEspelho,
)
