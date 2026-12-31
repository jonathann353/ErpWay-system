"""Models novos da plataforma multi-tenant (Fase 1).

Sao as primeiras tabelas ``managed=True`` do produto: academia,
configuracao/politicas, modulos (feature flags), convite de primeiro
acesso, vinculo usuario-academia e trilha de auditoria. Elas nascem
nas migrations ``0002``/``0003``/``0004``, roteadas para o alias
``erp`` por ``erpway/database_router.py`` -- nunca no SQLite local.

A area do dono da plataforma (``aluno/views_dono.py``) usa estes
models; sem as tabelas aplicadas, a tela degrada com aviso honesto.
O convite so e enviado por e-mail quando a tabela de vinculo
(migration ``0004``) ja existe, para o link nunca apontar para um
aceite que ainda nao consegue gravar.
O desenho segue
``docs/fase1/fundacao-multi-tenant.md`` e as constantes de
``aluno/plataforma.py`` continuam sendo a fonte dos padroes: um
sistema so, variacao por configuracao/flag, cadastro por convite,
dono da plataforma cadastra a academia e ativa os modulos, e o
responsavel pelo contrato entra pelo convite e administra a
propria academia. Cobranca da assinatura do sistema nao entra aqui.
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from .dominios.plataforma import plataforma


class DaAcademiaQuerySet(models.QuerySet):
    """Consulta ja filtrada pela academia: isolamento na origem."""

    def da_academia(self, academia_id):
        if academia_id is None:
            return self.none()
        return self.filter(academia_id=academia_id)


class Academia(models.Model):
    """Uma academia cliente da plataforma (tenant)."""

    class Status(models.TextChoices):
        TRIAL = "trial", "Trial"
        ATIVA = "ativa", "Ativa"
        SUSPENSA = "suspensa", "Suspensa"
        CANCELADA = "cancelada", "Cancelada"

    nome = models.CharField(max_length=160)
    slug = models.SlugField(max_length=80, unique=True)
    documento = models.CharField(max_length=20, blank=True)
    # Responsavel pelo contrato: quem recebe o convite e assume a
    # administracao da academia. Nome e e-mail editaveis na area do
    # dono; trocar qualquer um invalida o convite vigente.
    nome_responsavel = models.CharField(max_length=160, blank=True)
    email_responsavel = models.EmailField()
    telefone = models.CharField(max_length=30, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.TRIAL)
    # Status anterior a suspensao/cancelamento, para reativar voltar
    # ao que era (trial ou ativa) em vez de chutar um estado.
    status_anterior = models.CharField(
        max_length=20, choices=Status.choices, blank=True)
    trial_termina_em = models.DateTimeField(null=True, blank=True)
    # Checklist de implantacao: itens manuais marcados pelo dono.
    # Os demais itens derivam de modulos/convite reais.
    implantacao_dados_conferidos = models.BooleanField(default=False)
    implantacao_config_revisada = models.BooleanField(default=False)
    # Nome do plano do SaaS contratado; preco/cobranca sao etapa
    # comercial posterior, nao deste pacote.
    plano_saas = models.CharField(max_length=60, blank=True)
    criada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="academias_criadas")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "plataforma_academia"
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        self.email_responsavel = self.email_responsavel.strip().lower()
        super().save(*args, **kwargs)

    @property
    def operante(self):
        return self.status in {self.Status.TRIAL, self.Status.ATIVA}

    def trial_vencido_em(self, agora=None):
        """B04: trial expira pela data, sem depender de job."""
        return (
            self.status == self.Status.TRIAL
            and self.trial_termina_em is not None
            and self.trial_termina_em <= (agora or timezone.now()))

    @property
    def trial_vencido(self):
        return self.trial_vencido_em()

    @property
    def somente_leitura(self):
        """Trial vencido ou mensalidade do sistema vencida alem
        da carencia: le, nao opera (decisao de Jonathan)."""
        if self.trial_vencido:
            return True
        assinatura = self.assinatura_saas_segura()
        return bool(assinatura and assinatura.somente_leitura)

    def assinatura_saas_segura(self):
        """Assinatura SaaS ou None; pre-0017 devolve None.

        Sem a tabela, nenhuma tela quebra e nenhuma academia e
        bloqueada por uma cobranca que ainda nao existe.
        """
        if not self.pk:
            return None
        if hasattr(self, "_assinatura_saas_cache"):
            return self._assinatura_saas_cache
        from django.db import DatabaseError, transaction

        alias = self._state.db or "default"
        try:
            with transaction.atomic(using=alias):
                assinatura = (AssinaturaSaaS.objects.using(alias)
                              .filter(academia_id=self.pk).first())
        except DatabaseError:
            assinatura = None
        self._assinatura_saas_cache = assinatura
        return assinatura

    @property
    def status_efetivo_rotulo(self):
        if self.trial_vencido:
            return "Trial vencido (somente leitura)"
        return dict(self.Status.choices).get(self.status, self.status)

    @property
    def limite_alunos_ativos(self):
        return plataforma.limite_alunos_ativos(self.plano_saas)

    def uso_alunos_ativos(self):
        """Alunos ativos reais do dominio, ou None se nao der p/ ler.

        Antes da migration 0006 a coluna academia_id nao existe no
        banco real: devolve None (uso nao conferivel), nunca numero
        inventado. Status ativo segue a normalizacao das telas.
        """
        from django.db import DatabaseError, transaction

        from .models_espelho import AlunoEspelho

        alias = self._state.db or "default"
        try:
            with transaction.atomic(using=alias):
                return (AlunoEspelho.objects.using(alias)
                        .filter(academia_id=self.pk,
                                status__in=[
                                    "true", "True", "TRUE", "t", "1",
                                    "ativo", "Ativo", "ATIVA", "ativa"])
                        .count())
        except DatabaseError:
            return None

    def configuracao_efetiva(self):
        """Politicas da academia sobre os padroes da plataforma."""
        try:
            config = self.configuracao
        except ConfiguracaoAcademia.DoesNotExist:
            return plataforma.configuracao_academia()
        return plataforma.configuracao_academia({
            "vencimento": config.vencimento,
            "vencimento_dia_fixo": config.vencimento_dia_fixo,
            "assinaturas": config.assinaturas,
            "cobranca": config.cobranca,
            "cadastro": config.cadastro,
            "matricula_cobrada": config.matricula_cobrada,
            "tolerancia_atraso_dias": config.tolerancia_atraso_dias,
            "bloqueio_acesso_dias": config.bloqueio_acesso_dias,
        })

    def modulos_efetivos(self):
        """Flags da academia sobre os padroes (so o provado ligado)."""
        sobreposicoes = {
            modulo.modulo: modulo.ativo
            for modulo in self.modulos.all()
        }
        return plataforma.modulos_academia(sobreposicoes)

    def modulo_ativo(self, nome):
        return plataforma.modulo_ativo(self.modulos_efetivos(), nome)


class ConfiguracaoAcademia(models.Model):
    """Politicas de trabalho de uma academia (sem fork de codigo)."""

    class Vencimento(models.TextChoices):
        ANIVERSARIO = "aniversario_matricula", "Aniversario da matricula"
        DIA_FIXO = "dia_fixo", "Dia fixo do mes"

    class Assinaturas(models.TextChoices):
        PRINCIPAL_E_ADICIONAIS = (
            "principal_e_adicionais", "Principal e adicionais")
        UNICA = "assinatura_unica", "Assinatura unica"

    class Cobranca(models.TextChoices):
        CONSOLIDADA = "consolidada", "Consolidada"
        SEPARADA = "separada", "Separada"

    class Cadastro(models.TextChoices):
        CONVITE = "convite", "Por convite"
        ABERTO = "aberto", "Aberto"

    academia = models.OneToOneField(
        Academia, on_delete=models.CASCADE, related_name="configuracao")
    vencimento = models.CharField(
        max_length=30, choices=Vencimento.choices,
        default=Vencimento.ANIVERSARIO)
    vencimento_dia_fixo = models.PositiveSmallIntegerField(
        null=True, blank=True)
    assinaturas = models.CharField(
        max_length=30, choices=Assinaturas.choices,
        default=Assinaturas.PRINCIPAL_E_ADICIONAIS)
    cobranca = models.CharField(
        max_length=20, choices=Cobranca.choices,
        default=Cobranca.CONSOLIDADA)
    cadastro = models.CharField(
        max_length=20, choices=Cadastro.choices, default=Cadastro.CONVITE)
    matricula_cobrada = models.BooleanField(default=False)
    tolerancia_atraso_dias = models.PositiveSmallIntegerField(default=5)
    bloqueio_acesso_dias = models.PositiveSmallIntegerField(
        null=True, blank=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_configuracao_academia"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(vencimento_dia_fixo__isnull=True)
                    | models.Q(vencimento_dia_fixo__gte=1,
                               vencimento_dia_fixo__lte=31)
                ),
                name="config_dia_fixo_entre_1_e_31",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(vencimento="dia_fixo")
                    | models.Q(vencimento_dia_fixo__isnull=False)
                ),
                name="config_dia_fixo_exige_dia",
            ),
        ]

    def __str__(self):
        return f"Configuracao de {self.academia}"


class ModuloAcademia(models.Model):
    """Feature flag de um modulo/metodo para uma academia.

    Sem linha para o modulo, vale o padrao de
    ``plataforma.MODULOS_PADRAO``: Pix manual, aulas experimentais,
    notificacoes e relatorios ligados; os demais metodos de
    pagamento desligados ate serem validados e ativados pelo dono
    da plataforma no perfil da academia, sem interromper as outras.
    """

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE, related_name="modulos")
    modulo = models.CharField(
        max_length=40,
        choices=[(nome, nome) for nome in plataforma.MODULOS_PADRAO])
    ativo = models.BooleanField(default=False)
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="modulos_atualizados")
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_modulo_academia"
        ordering = ["academia_id", "modulo"]
        constraints = [
            models.UniqueConstraint(
                fields=["academia", "modulo"],
                name="modulo_unico_por_academia"),
        ]

    def __str__(self):
        estado = "ativo" if self.ativo else "desligado"
        return f"{self.modulo} ({estado}) em {self.academia}"


def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class ConviteAcademia(models.Model):
    """Convite de primeiro acesso a uma academia.

    O token cru so existe no link enviado por e-mail; no banco fica
    apenas o hash. Convite tem prazo, papel definido e uso unico:
    aceitar consome o convite. E o caminho do responsavel pelo
    contrato (papel owner/admin) e, depois, de instrutor/aluno --
    substituindo o cadastro publico que hoje cria conta orfa.
    """

    class Status(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        ACEITO = "aceito", "Aceito"
        REVOGADO = "revogado", "Revogado"
        EXPIRADO = "expirado", "Expirado"

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE, related_name="convites")
    email = models.EmailField()
    papel = models.CharField(
        max_length=20,
        choices=[(papel, papel) for papel in plataforma.PAPEIS],
        default="admin")
    token_hash = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDENTE)
    expira_em = models.DateTimeField()
    # Quando o e-mail com o link saiu de verdade. Nulo enquanto o
    # envio nao esta configurado: a tela mostra "envio pendente" em
    # vez de fingir que o responsavel ja recebeu.
    enviado_em = models.DateTimeField(null=True, blank=True)
    aceito_em = models.DateTimeField(null=True, blank=True)
    aceito_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="convites_aceitos")
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="convites_criados")
    criado_em = models.DateTimeField(auto_now_add=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_convite_academia"
        ordering = ["-criado_em"]
        indexes = [
            models.Index(fields=["academia", "email"],
                         name="convite_academia_email_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["academia", "email", "papel"],
                condition=models.Q(status="pendente"),
                name="convite_pendente_unico"),
        ]

    def __str__(self):
        return f"Convite {self.papel} para {self.email} ({self.status})"

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    @classmethod
    def emitir(cls, academia, email, papel="admin", dias_validade=7,
               criado_por=None):
        """Cria o convite e devolve ``(convite, token_cru)``.

        O token cru vai somente no link do e-mail; nunca e gravado.
        """
        token = secrets.token_urlsafe(32)
        convite = cls.objects.create(
            academia=academia,
            email=email,
            papel=papel,
            token_hash=_hash_token(token),
            expira_em=timezone.now() + timedelta(days=dias_validade),
            criado_por=criado_por,
        )
        return convite, token

    @classmethod
    def por_token(cls, token):
        if not token:
            return None
        return cls.objects.filter(token_hash=_hash_token(token)).first()

    def esta_valido(self, agora=None):
        agora = agora or timezone.now()
        return self.status == self.Status.PENDENTE and self.expira_em > agora

    def aceitar(self, usuario, agora=None):
        agora = agora or timezone.now()
        if not self.esta_valido(agora):
            raise ValueError("convite invalido, expirado ou ja utilizado")
        self.status = self.Status.ACEITO
        self.aceito_em = agora
        self.aceito_por = usuario
        self.save(update_fields=["status", "aceito_em", "aceito_por"])
        return self

    def revogar(self):
        if self.status == self.Status.PENDENTE:
            self.status = self.Status.REVOGADO
            self.save(update_fields=["status"])
        return self


class VinculoAcademia(models.Model):
    """Vinculo de uma conta com uma academia, com papel definido.

    Nasce no aceite do convite: o responsavel pelo contrato vira
    ``admin`` daquela academia -- conta comum, sem superusuario,
    sem staff e sem o papel de dono da plataforma. E este vinculo
    que o login da academia reconhece; conta legada sem vinculo
    segue no caminho atual (superusuario/instrutor/aluno) nesta
    etapa. O isolamento dos dados de dominio por academia e o
    pacote seguinte: hoje as tabelas de dominio ainda nao tem
    ``academia_id``.
    """

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE, related_name="vinculos")
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="vinculos_academia")
    papel = models.CharField(
        max_length=20,
        choices=[(papel, papel) for papel in plataforma.PAPEIS],
        default="admin")
    ativo = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_vinculo_academia"
        ordering = ["academia_id", "papel", "usuario_id"]
        indexes = [
            models.Index(fields=["usuario", "ativo"],
                         name="vinculo_usuario_ativo_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["academia", "usuario", "papel"],
                name="vinculo_unico_academia_usuario_papel"),
        ]

    def __str__(self):
        return f"{self.usuario} como {self.papel} em {self.academia}"

    @classmethod
    def ativo_do_usuario(cls, usuario_id, papel="admin", using=None):
        """Vinculo ativo do usuario no papel, ou None.

        Nao captura erro de banco: quem chama decide entre degradar
        para o caminho legado (login) ou fechar a porta (academia
        suspensa). Tabela ainda nao aplicada levanta DatabaseError.
        """
        if not usuario_id:
            return None
        consulta = cls.objects.all()
        if using:
            consulta = consulta.using(using)
        return (consulta.select_related("academia")
                .filter(usuario_id=usuario_id, papel=papel, ativo=True)
                .order_by("criado_em").first())


class AuditoriaPlataforma(models.Model):
    """Trilha de auditoria: quem fez o que, onde e quando.

    Inclui as acoes do dono da plataforma sobre uma academia
    (cadastro, ativacao de modulo, convite, suspensao) e o suporte
    como excecao auditada -- nunca impersonacao silenciosa. Registro
    de auditoria nao se edita nem se apaga pela aplicacao.
    """

    academia = models.ForeignKey(
        Academia, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="auditoria")
    ator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="acoes_auditadas")
    ator_rotulo = models.CharField(max_length=160, blank=True)
    acao = models.CharField(max_length=80)
    entidade = models.CharField(max_length=80, blank=True)
    entidade_id = models.CharField(max_length=80, blank=True)
    detalhes = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_auditoria"
        ordering = ["-criado_em"]
        indexes = [
            models.Index(fields=["academia", "-criado_em"],
                         name="auditoria_academia_data_idx"),
            models.Index(fields=["acao", "-criado_em"],
                         name="auditoria_acao_data_idx"),
        ]

    def __str__(self):
        return f"{self.acao} em {self.criado_em:%d/%m/%Y %H:%M}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("registro de auditoria nao pode ser alterado")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("registro de auditoria nao pode ser apagado")

    @classmethod
    def registrar(cls, acao, academia=None, ator=None, entidade="",
                  entidade_id="", detalhes=None, ip=None, ator_rotulo="",
                  academia_id=None):
        return cls.objects.create(
            academia_id=(academia.pk if academia is not None
                         else academia_id),
            ator=ator,
            ator_rotulo=ator_rotulo or getattr(ator, "username", "") or "",
            acao=acao,
            entidade=entidade,
            entidade_id=str(entidade_id or ""),
            detalhes=detalhes or {},
            ip=ip,
        )


class ConvitePrimeiroAcesso(models.Model):
    """Convite de primeiro acesso de aluno/instrutor (B02).

    Separado do convite do responsavel porque aluno/instrutor
    ainda nao tem ``academia_id`` no dominio (isolamento e o
    pacote B01): o convite aponta para o registro de dominio pelo
    papel + codigo, sem inventar academia. Token cru so no link
    do e-mail; no banco, apenas o hash. Uso unico, prazo de 7
    dias, reenvio revoga o anterior. Aceitar cria a conta e
    vincula ``ID_auth`` somente neste registro -- e-mail igual
    nunca vincula conta existente.
    """

    class Papel(models.TextChoices):
        ALUNO = "aluno", "Aluno"
        INSTRUTOR = "instrutor", "Instrutor"

    class Status(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        ACEITO = "aceito", "Aceito"
        REVOGADO = "revogado", "Revogado"
        EXPIRADO = "expirado", "Expirado"

    # Academia do registro convidado (B01). Nula so no legado
    # ainda sem backfill; convite de academia vinculada carimba.
    academia = models.ForeignKey(
        Academia, null=True, blank=True, on_delete=models.CASCADE,
        related_name="convites_primeiro_acesso")
    papel = models.CharField(max_length=20, choices=Papel.choices)
    cod_registro = models.PositiveIntegerField()
    nome = models.CharField(max_length=160, blank=True)
    email = models.EmailField()
    token_hash = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDENTE)
    expira_em = models.DateTimeField()
    enviado_em = models.DateTimeField(null=True, blank=True)
    aceito_em = models.DateTimeField(null=True, blank=True)
    aceito_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="convites_primeiro_acesso_aceitos")
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="convites_primeiro_acesso_criados")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "plataforma_convite_primeiro_acesso"
        ordering = ["-criado_em"]
        indexes = [
            models.Index(fields=["papel", "cod_registro", "status"],
                         name="convite_pa_registro_idx"),
            models.Index(fields=["email", "status"],
                         name="convite_pa_email_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["papel", "cod_registro"],
                condition=models.Q(status="pendente"),
                name="convite_pa_pendente_unico"),
        ]

    def __str__(self):
        return (f"Convite {self.papel} {self.cod_registro} "
                f"para {self.email} ({self.status})")

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    @classmethod
    def emitir(cls, papel, cod_registro, nome, email,
               dias_validade=7, criado_por=None, academia_id=None):
        """Cria o convite e devolve ``(convite, token_cru)``."""
        token = secrets.token_urlsafe(32)
        convite = cls.objects.create(
            academia_id=academia_id,
            papel=papel,
            cod_registro=cod_registro,
            nome=(nome or "")[:160],
            email=email,
            token_hash=_hash_token(token),
            expira_em=timezone.now() + timedelta(days=dias_validade),
            criado_por=criado_por,
        )
        return convite, token

    @classmethod
    def por_token(cls, token):
        if not token:
            return None
        return cls.objects.filter(token_hash=_hash_token(token)).first()

    def esta_valido(self, agora=None):
        agora = agora or timezone.now()
        return self.status == self.Status.PENDENTE and self.expira_em > agora

    def aceitar(self, usuario, agora=None):
        agora = agora or timezone.now()
        if not self.esta_valido(agora):
            raise ValueError("convite invalido, expirado ou ja utilizado")
        self.status = self.Status.ACEITO
        self.aceito_em = agora
        self.aceito_por = usuario
        self.save(update_fields=["status", "aceito_em", "aceito_por"])
        return self

    def revogar(self):
        if self.status == self.Status.PENDENTE:
            self.status = self.Status.REVOGADO
            self.save(update_fields=["status"])
        return self


class DoisFatoresDono(models.Model):
    """Dois fatores (TOTP) da conta do dono da plataforma (B07).

    Um registro por conta de dono. O segredo TOTP fica cifrado
    com chave do ambiente (``aluno/dois_fatores.py``) e os
    codigos de recuperacao, somente como hash de uso unico.
    Registro inativo e ativacao em andamento (segredo gerado,
    codigo ainda nao confirmado): login nao pede codigo ate
    ``ativo`` virar True. A tabela nasce na migration 0007,
    aplicada em passo separado; sem ela, o login do dono segue
    como antes e a ativacao avisa que aguarda a migration.
    """

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="dois_fatores_dono")
    segredo_cifrado = models.TextField()
    ativo = models.BooleanField(default=False)
    codigos_recuperacao = models.JSONField(default=list, blank=True)
    # M04: ultimo passo TOTP aceito; codigo do mesmo passo (ou
    # anterior) nunca entra de novo. Coluna nasce na 0015; antes
    # dela o anti-reuso degrada para o cache compartilhado.
    ultimo_passo_totp = models.BigIntegerField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    ativado_em = models.DateTimeField(null=True, blank=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "plataforma_dois_fatores_dono"
        ordering = ["usuario_id"]

    def __str__(self):
        estado = "ativo" if self.ativo else "pendente"
        return f"2FA do dono {self.usuario_id} ({estado})"

    @classmethod
    def do_usuario(cls, usuario_id, using=None):
        if not usuario_id:
            return None
        consulta = cls.objects.all()
        if using:
            consulta = consulta.using(using)
        return consulta.filter(usuario_id=usuario_id).first()


class LoteImportacao(models.Model):
    """Lote de importacao assistida de uma academia.

    O arquivo enviado nunca fica guardado: so o hash, as
    contagens e a conferencia pos-importacao. Cada registro
    criado aponta para o lote (``lote_importacao_id`` no
    dominio + ``ItemImportacao`` aqui), o que permite desfazer
    o lote enquanto nada tiver movimentacao propria.
    """

    class Status(models.TextChoices):
        IMPORTADO = "importado", "Importado"
        DESFEITO = "desfeito", "Desfeito"

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE,
        related_name="lotes_importacao")
    ator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="importacoes")
    ator_rotulo = models.CharField(max_length=160, blank=True)
    arquivo_hash = models.CharField(max_length=64)
    nome_arquivo = models.CharField(max_length=180, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices,
        default=Status.IMPORTADO)
    contagens = models.JSONField(default=dict, blank=True)
    conferencia = models.JSONField(default=dict, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    desfeito_em = models.DateTimeField(null=True, blank=True)
    desfeito_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="importacoes_desfeitas")

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_lote_importacao"
        ordering = ["-criado_em"]
        indexes = [
            models.Index(fields=["academia", "-criado_em"],
                         name="lote_imp_academia_idx"),
        ]

    def __str__(self):
        return f"Lote {self.pk} ({self.status}) em {self.academia}"


class ItemImportacao(models.Model):
    """Um registro tocado por um lote de importacao.

    ``acao`` separa o que o lote criou do que ja existia
    (reimportacao idempotente): desfazer so remove o criado.
    ``dados_iniciais`` guarda a situacao financeira de corte
    (proximo vencimento, divida conhecida) sem inventar
    historico de pagamentos.
    """

    class Entidade(models.TextChoices):
        INSTRUTOR = "instrutor", "Instrutor"
        PLANO = "plano", "Plano"
        ALUNO = "aluno", "Aluno"

    class Acao(models.TextChoices):
        CRIADO = "criado", "Criado"
        EXISTENTE = "existente", "Ja existia"

    lote = models.ForeignKey(
        LoteImportacao, on_delete=models.CASCADE,
        related_name="itens")
    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE,
        related_name="itens_importacao")
    entidade = models.CharField(max_length=20, choices=Entidade.choices)
    cod_registro = models.PositiveIntegerField()
    codigo_origem = models.CharField(max_length=80, blank=True)
    acao = models.CharField(max_length=20, choices=Acao.choices)
    dados_iniciais = models.JSONField(default=dict, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_item_importacao"
        ordering = ["lote_id", "entidade", "cod_registro"]
        indexes = [
            models.Index(fields=["academia", "entidade",
                                 "codigo_origem"],
                         name="item_imp_origem_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["lote", "entidade", "cod_registro"],
                name="item_importacao_unico_no_lote"),
        ]

    def __str__(self):
        return (f"{self.entidade} {self.cod_registro} "
                f"({self.acao}) no lote {self.lote_id}")


class ConferenciaCadastro(models.Model):
    """Fila de conferencia do onboarding (aluno/instrutor).

    Estados: pendente -> completado (pelo proprio aluno/
    instrutor no primeiro acesso) -> ok_instrutor (instrutor
    confere aluno dele, plano e treino) -> validado (admin).
    Divergencia sinalizada pelo instrutor volta para correcao;
    admin nao valida sinalizado sem resolver/devolver. Dado
    sensivel novo (CPF, telefone, e-mail) fica pendente aqui
    ate a validacao do admin, com rastro de autor e data.
    """

    class Papel(models.TextChoices):
        ALUNO = "aluno", "Aluno"
        INSTRUTOR = "instrutor", "Instrutor"

    class Estado(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        COMPLETADO = "completado", "Completado"
        OK_INSTRUTOR = "ok_instrutor", "OK do instrutor"
        SINALIZADO = "sinalizado", "Divergencia sinalizada"
        VALIDADO = "validado", "Validado"

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE,
        related_name="conferencias_cadastro")
    papel = models.CharField(max_length=20, choices=Papel.choices)
    cod_registro = models.PositiveIntegerField()
    estado = models.CharField(
        max_length=20, choices=Estado.choices,
        default=Estado.PENDENTE)
    campos_pendentes = models.JSONField(default=list, blank=True)
    divergencia = models.TextField(blank=True)
    # Sensivel aguardando validacao do admin: nao sobrescreve o
    # dado confirmado ate o admin validar.
    documento_pendente = models.CharField(
        max_length=20, blank=True)
    telefone_pendente = models.CharField(max_length=30, blank=True)
    email_pendente = models.EmailField(blank=True)
    completado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="cadastros_completados")
    completado_em = models.DateTimeField(null=True, blank=True)
    ok_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="cadastros_ok")
    ok_em = models.DateTimeField(null=True, blank=True)
    validado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="cadastros_validados")
    validado_em = models.DateTimeField(null=True, blank=True)
    lembrete_adiado_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_conferencia_cadastro"
        ordering = ["estado", "papel", "cod_registro"]
        indexes = [
            models.Index(fields=["academia", "estado"],
                         name="conf_academia_estado_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["academia", "papel", "cod_registro"],
                name="conferencia_unica_por_registro"),
        ]

    def __str__(self):
        return (f"Conferencia {self.papel} {self.cod_registro} "
                f"({self.estado})")


class ConsentimentoTitular(models.Model):
    """Ciencia/consentimento registrado (Fase 6, LGPD).

    Nasce no aceite de convite e no onboarding, com versao dos
    textos, origem, ator e data. Nao e consentimento de
    marketing: nenhuma comunicacao promocional nasce daqui.
    Registro nao se edita pela aplicacao; revogar/renovar cria
    um registro novo, preservando a prova do anterior.
    """

    class Origem(models.TextChoices):
        CONVITE_RESPONSAVEL = (
            "convite_responsavel", "Convite do responsavel")
        CONVITE_PRIMEIRO_ACESSO = (
            "convite_primeiro_acesso", "Convite de primeiro acesso")
        ONBOARDING = "onboarding", "Completar cadastro"

    academia = models.ForeignKey(
        Academia, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="consentimentos")
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="consentimentos")
    ator_rotulo = models.CharField(max_length=160, blank=True)
    papel = models.CharField(max_length=20, blank=True)
    cod_registro = models.PositiveIntegerField(
        null=True, blank=True)
    tipo = models.CharField(
        max_length=40, default="privacidade_termos")
    versao = models.CharField(max_length=40)
    aceito = models.BooleanField(default=True)
    origem = models.CharField(
        max_length=40, choices=Origem.choices)
    criado_em = models.DateTimeField(auto_now_add=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_consentimento_titular"
        ordering = ["-criado_em"]
        indexes = [
            models.Index(fields=["academia", "-criado_em"],
                         name="consent_academia_idx"),
            models.Index(fields=["usuario", "-criado_em"],
                         name="consent_usuario_idx"),
        ]

    def __str__(self):
        return (f"Consentimento {self.tipo} v{self.versao} "
                f"({self.origem})")


class SolicitacaoTitular(models.Model):
    """Pedido do titular: exclusao/anonimizacao (Fase 6).

    O pedido nao apaga nada sozinho: fica pendente para o admin
    da academia decidir. Aprovado, o sistema anonimiza os
    identificadores e preserva o historico financeiro e a
    trilha de auditoria que precisam ser retidos. Recusado,
    fica o motivo registrado para o titular consultar.
    """

    class Tipo(models.TextChoices):
        EXCLUSAO = (
            "exclusao_anonimizacao", "Exclusao/anonimizacao")

    class Status(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        APROVADA = "aprovada", "Aprovada"
        RECUSADA = "recusada", "Recusada"
        CONCLUIDA = "concluida", "Concluida"

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE,
        related_name="solicitacoes_titular")
    solicitante = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="solicitacoes_titular")
    papel = models.CharField(max_length=20)
    cod_registro = models.PositiveIntegerField()
    tipo = models.CharField(
        max_length=40, choices=Tipo.choices,
        default=Tipo.EXCLUSAO)
    status = models.CharField(
        max_length=20, choices=Status.choices,
        default=Status.PENDENTE)
    motivo = models.TextField(blank=True)
    decisao_motivo = models.TextField(blank=True)
    decidido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="solicitacoes_titular_decididas")
    decidido_em = models.DateTimeField(null=True, blank=True)
    concluido_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_solicitacao_titular"
        ordering = ["status", "-criado_em"]
        indexes = [
            models.Index(fields=["academia", "status"],
                         name="solicit_academia_status_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["academia", "papel", "cod_registro", "tipo"],
                condition=models.Q(status="pendente"),
                name="solicitacao_titular_pendente_unica"),
        ]

    def __str__(self):
        return (f"Solicitacao {self.tipo} {self.papel} "
                f"{self.cod_registro} ({self.status})")


class ImagemArmazenada(models.Model):
    """Foto de perfil e logo da academia (migration 0013).

    Tabela separada de proposito: os bytes otimizados (foto
    quadrada JPEG, logo PNG com transparencia) ficam fora das
    tabelas de dominio, entao nenhuma leitura de lista carrega
    bytea e nenhuma consulta existente quebra antes da 0013 --
    sem a tabela, foto/logo apenas nao aparecem e o upload e
    recusado com aviso honesto. Uma imagem por dono: logo da
    academia, foto do aluno/instrutor (``cod_registro``) ou foto
    do admin/responsavel (``cod_registro`` = id da conta, sempre
    dentro da academia do vinculo). Servir e sempre por rota
    autenticada com isolamento de tenant; exportacao LGPD leva
    so metadados, nunca os bytes.
    """

    class Tipo(models.TextChoices):
        LOGO = "logo_academia", "Logo da academia"
        FOTO_ALUNO = "foto_aluno", "Foto do aluno"
        FOTO_INSTRUTOR = "foto_instrutor", "Foto do instrutor"
        FOTO_ADMIN = "foto_admin", "Foto do admin/responsavel"

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE, related_name="imagens")
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    cod_registro = models.PositiveIntegerField(null=True, blank=True)
    dados = models.BinaryField()
    mime = models.CharField(max_length=40)
    largura = models.PositiveIntegerField()
    altura = models.PositiveIntegerField()
    tamanho_bytes = models.PositiveIntegerField()
    hash_sha256 = models.CharField(max_length=64)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_imagem"
        ordering = ["academia_id", "tipo", "cod_registro"]
        constraints = [
            models.UniqueConstraint(
                fields=["academia", "tipo"],
                condition=models.Q(tipo="logo_academia"),
                name="imagem_logo_unica_por_academia"),
            models.UniqueConstraint(
                fields=["academia", "tipo", "cod_registro"],
                condition=models.Q(cod_registro__isnull=False),
                name="imagem_foto_unica_por_registro"),
        ]

    def __str__(self):
        return (f"{self.tipo} da academia {self.academia_id} "
                f"({self.tamanho_bytes} bytes)")


class DispositivoConfiavel(models.Model):
    """Vínculo minimizado sessão-dispositivo (Pacote 7).

    Só hashes HMAC do identificador do aparelho, do fingerprint
    grosseiro (navegador/sistema/idioma) e da rede aproximada;
    nunca User-Agent bruto, IP preciso ou token do cookie. A
    geração da família detecta reuso de cookie antigo após
    rotação: geração menor revoga a família inteira. Expira e é
    expurgado pela retenção LGPD.
    """

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="dispositivos_confiaveis")
    academia = models.ForeignKey(
        Academia, null=True, blank=True, on_delete=models.CASCADE,
        related_name="dispositivos_confiaveis")
    papel = models.CharField(max_length=20)
    familia_hash = models.CharField(max_length=64, unique=True)
    geracao = models.PositiveIntegerField(default=1)
    dispositivo_hash = models.CharField(max_length=64)
    fingerprint_hash = models.CharField(max_length=64)
    rede_hash = models.CharField(max_length=64, blank=True)
    rotulo = models.CharField(max_length=80, blank=True)
    ultimo_step_up_em = models.DateTimeField(null=True, blank=True)
    ultimo_uso_em = models.DateTimeField(auto_now=True)
    revogado_em = models.DateTimeField(null=True, blank=True)
    expira_em = models.DateTimeField()
    criado_em = models.DateTimeField(auto_now_add=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_dispositivo_confiavel"
        ordering = ["-ultimo_uso_em"]
        indexes = [
            models.Index(fields=["usuario", "papel", "-ultimo_uso_em"],
                         name="dispositivo_usuario_idx"),
            models.Index(fields=["academia", "-ultimo_uso_em"],
                         name="dispositivo_academia_idx"),
            models.Index(fields=["expira_em"],
                         name="dispositivo_expira_idx"),
        ]

    def __str__(self):
        return f"Dispositivo {self.rotulo or self.papel} ({self.papel})"


class AssinaturaSaaS(models.Model):
    """Assinatura do sistema cobrada da academia (migration 0017).

    Uma por academia. O valor nasce da tabela do plano
    (``plataforma.PRECOS_PLANO_SAAS``) e o dono pode ajustar por
    academia. ``periodo_termina_em`` e ate quando a mensalidade
    esta paga; vencido alem da carencia, a academia entra em
    somente leitura, igual ao trial vencido.
    """

    class Status(models.TextChoices):
        ATIVA = "ativa", "Ativa"
        CANCELADA = "cancelada", "Cancelada"

    academia = models.OneToOneField(
        Academia, on_delete=models.CASCADE,
        related_name="assinatura_saas")
    plano_saas = models.CharField(max_length=60)
    valor_mensal = models.DecimalField(max_digits=10, decimal_places=2)
    valor_implantacao = models.DecimalField(
        max_digits=10, decimal_places=2, default=0)
    implantacao_paga_em = models.DateTimeField(null=True, blank=True)
    dia_vencimento = models.PositiveSmallIntegerField(default=10)
    periodo_termina_em = models.DateTimeField(null=True, blank=True)
    carencia_dias = models.PositiveSmallIntegerField(
        default=plataforma.CARENCIA_COBRANCA_SAAS_DIAS)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ATIVA)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_assinatura_saas"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(dia_vencimento__gte=1,
                                   dia_vencimento__lte=28),
                name="assinatura_saas_dia_vencimento"),
            models.CheckConstraint(
                condition=models.Q(valor_mensal__gt=0),
                name="assinatura_saas_valor_positivo"),
            models.CheckConstraint(
                condition=models.Q(valor_implantacao__gte=0),
                name="assinatura_saas_implantacao_nao_negativa"),
        ]

    def __str__(self):
        return f"Assinatura {self.plano_saas} de {self.academia}"

    def em_carencia_em(self, agora=None):
        agora = agora or timezone.now()
        return bool(
            self.status == self.Status.ATIVA
            and self.periodo_termina_em is not None
            and self.periodo_termina_em < agora
            <= self.periodo_termina_em
            + timedelta(days=self.carencia_dias))

    def somente_leitura_em(self, agora=None):
        agora = agora or timezone.now()
        return bool(
            self.status == self.Status.ATIVA
            and self.periodo_termina_em is not None
            and agora > self.periodo_termina_em
            + timedelta(days=self.carencia_dias))

    @property
    def somente_leitura(self):
        return self.somente_leitura_em()

    @property
    def situacao_rotulo(self):
        if self.status == self.Status.CANCELADA:
            return "Cancelada"
        if self.periodo_termina_em is None:
            return "Sem período pago"
        if self.somente_leitura:
            return "Vencida (somente leitura)"
        if self.em_carencia_em():
            return "Em carência"
        return "Em dia"


class CobrancaSaaS(models.Model):
    """Uma cobrança da assinatura: mensalidade ou implantação.

    A referência externa é determinística e única; o webhook do
    Mercado Pago confirma pelo provedor e a baixa é idempotente:
    repetir a confirmação não estende o período duas vezes.
    """

    class Tipo(models.TextChoices):
        MENSALIDADE = "mensalidade", "Mensalidade"
        IMPLANTACAO = "implantacao", "Implantação"

    class Status(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        PAGA = "paga", "Paga"
        CANCELADA = "cancelada", "Cancelada"
        EXPIRADA = "expirada", "Expirada"

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE,
        related_name="cobrancas_saas")
    assinatura = models.ForeignKey(
        AssinaturaSaaS, on_delete=models.CASCADE,
        related_name="cobrancas")
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    competencia = models.CharField(max_length=6, blank=True)
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    vencimento = models.DateField()
    periodo_inicio = models.DateTimeField(null=True, blank=True)
    periodo_fim = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices,
        default=Status.PENDENTE)
    referencia_externa = models.CharField(max_length=80, unique=True)
    mp_payment_id = models.CharField(
        max_length=80, null=True, blank=True, unique=True)
    qr_code = models.TextField(blank=True)
    qr_code_base64 = models.TextField(blank=True)
    pago_em = models.DateTimeField(null=True, blank=True)
    baixa_manual_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="baixas_saas")
    baixa_manual_motivo = models.CharField(max_length=300, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_cobranca_saas"
        ordering = ["-criado_em"]
        indexes = [
            models.Index(fields=["academia", "status"],
                         name="cobranca_saas_acad_status_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(valor__gt=0),
                name="cobranca_saas_valor_positivo"),
            models.UniqueConstraint(
                fields=["assinatura", "tipo", "competencia"],
                condition=models.Q(status="pendente"),
                name="cobranca_saas_pendente_unica"),
        ]

    def __str__(self):
        return (f"Cobrança {self.tipo} {self.competencia} "
                f"de {self.academia} ({self.status})")


class GatewayAcademia(models.Model):
    """Gateway de pagamento da propria academia (migration 0019).

    Regra de negocio: mensalidade do aluno e cobrada na conta da
    academia, nunca na da Gestao Way; a assinatura SaaS do sistema
    segue separada. Credenciais ficam cifradas (mesma chave do
    2FA do dono) e nunca voltam para a tela. Metodos novos nascem
    desligados: ligar a flag nao inventa integracao aprovada.
    """

    class Gateway(models.TextChoices):
        MERCADO_PAGO = "mercadopago", "Mercado Pago"
        ASAAS = "asaas", "Asaas"
        PAGBANK = "pagbank", "PagBank"
        PAGARME = "pagarme", "Pagar.me"
        STRIPE = "stripe", "Stripe"
        BANCO_DIRETO = "banco_direto", "Banco direto (Pix)"

    class Ambiente(models.TextChoices):
        TESTE = "teste", "Teste"
        PRODUCAO = "producao", "Produção"

    academia = models.OneToOneField(
        Academia, on_delete=models.CASCADE,
        related_name="gateway_pagamento")
    gateway = models.CharField(
        max_length=30, choices=Gateway.choices,
        default=Gateway.MERCADO_PAGO)
    ambiente = models.CharField(
        max_length=20, choices=Ambiente.choices,
        default=Ambiente.TESTE)
    access_token_cifrado = models.TextField(blank=True)
    public_key = models.CharField(max_length=200, blank=True)
    webhook_secret_cifrado = models.TextField(blank=True)
    pix_manual = models.BooleanField(default=True)
    pix_automatico = models.BooleanField(default=False)
    cartao_recorrente = models.BooleanField(default=False)
    boleto_hibrido = models.BooleanField(default=False)
    cartao_parcelado = models.BooleanField(default=False)
    baixa_manual = models.BooleanField(default=False)
    # Pix Automatico (API Pix do Banco Central): o Mercado Pago
    # nao oferece o metodo em Assinaturas, entao a academia
    # conecta o PSP dela (banco/PSP com /rec e /cobr). Token
    # cifrado, nunca devolvido a tela; certificado mTLS, quando o
    # PSP exige, fica no servidor (variavel de ambiente), nao aqui.
    pix_automatico_psp_url = models.URLField(blank=True)
    pix_automatico_chave = models.CharField(max_length=140, blank=True)
    pix_automatico_token_cifrado = models.TextField(blank=True)
    # Conexao autorizada OAuth (0021): a academia autoriza a
    # aplicacao WayGym no Mercado Pago; access/refresh tokens
    # dela ficam cifrados e nunca voltam para a tela. Origem
    # "manual" e a alternativa avancada de colar a chave.
    class OrigemConexao(models.TextChoices):
        MANUAL = "manual", "Chave colada"
        OAUTH = "oauth", "Conexao autorizada"

    origem_conexao = models.CharField(
        max_length=20, choices=OrigemConexao.choices,
        default=OrigemConexao.MANUAL)
    oauth_refresh_token_cifrado = models.TextField(blank=True)
    oauth_user_id = models.CharField(max_length=80, blank=True)
    oauth_scope = models.CharField(max_length=300, blank=True)
    oauth_status = models.CharField(max_length=30, blank=True)
    oauth_conectado_em = models.DateTimeField(null=True, blank=True)
    oauth_expira_em = models.DateTimeField(null=True, blank=True)
    # Multi-gateway (0021): conta conectada (Stripe acct_...),
    # chave Pix e recebedor do banco direto.
    conta_externa_id = models.CharField(max_length=120, blank=True)
    chave_pix = models.CharField(max_length=140, blank=True)
    nome_recebedor = models.CharField(max_length=80, blank=True)
    cidade_recebedor = models.CharField(max_length=60, blank=True)
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="gateways_atualizados")
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_gateway_academia"

    def __str__(self):
        return f"Gateway {self.gateway} de {self.academia}"

    @property
    def configurado(self):
        return bool(self.access_token_cifrado)


class AssinaturaAluno(models.Model):
    """Recorrência da mensalidade autorizada pelo aluno (0020).

    Fluxo padrão de mercado: aluno escolhe o método, autoriza uma
    vez (cartão tokenizado no Mercado Pago ou Pix Automático no
    app do banco), o provedor cobra no vencimento e retenta em
    falha. Nenhum dado de cartão mora aqui: só o id da assinatura
    no provedor (preapproval/idRec) e o estado espelhado.
    """

    class Metodo(models.TextChoices):
        CARTAO_RECORRENTE = "cartao_recorrente", "Cartão recorrente"
        PIX_AUTOMATICO = "pix_automatico", "Pix Automático"

    class Status(models.TextChoices):
        PENDENTE_AUTORIZACAO = (
            "pendente_autorizacao", "Aguardando autorização")
        ATIVA = "ativa", "Ativa"
        PAUSADA = "pausada", "Pausada"
        INADIMPLENTE = "inadimplente", "Inadimplente"
        CANCELADA = "cancelada", "Cancelada"

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE,
        related_name="assinaturas_alunos")
    cod_aluno = models.BigIntegerField()
    metodo = models.CharField(max_length=30, choices=Metodo.choices)
    status = models.CharField(
        max_length=30, choices=Status.choices,
        default=Status.PENDENTE_AUTORIZACAO)
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    dia_vencimento = models.PositiveSmallIntegerField(default=10)
    provedor_id = models.CharField(
        max_length=120, blank=True, db_index=True)
    referencia_externa = models.CharField(max_length=100, unique=True)
    email_pagador = models.EmailField(blank=True)
    # Cartao salvo mascarado (0021): so bandeira e final, para a
    # tela do aluno reconhecer o cartao. Numero nunca mora aqui.
    cartao_bandeira = models.CharField(max_length=40, blank=True)
    cartao_final = models.CharField(max_length=4, blank=True)
    autorizacao_qr = models.TextField(blank=True)
    proxima_cobranca = models.DateField(null=True, blank=True)
    tentativas_falha = models.PositiveIntegerField(default=0)
    ultima_falha = models.CharField(max_length=300, blank=True)
    cancelada_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_assinatura_aluno"
        ordering = ["-criado_em"]
        indexes = [
            models.Index(fields=["academia", "cod_aluno", "status"],
                         name="assin_aluno_acad_status_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(valor__gt=0),
                name="assin_aluno_valor_positivo"),
            models.UniqueConstraint(
                fields=["academia", "cod_aluno", "metodo"],
                condition=models.Q(status__in=[
                    "pendente_autorizacao", "ativa", "pausada",
                    "inadimplente"]),
                name="assin_aluno_viva_unica"),
        ]

    def __str__(self):
        return (f"Assinatura {self.metodo} aluno {self.cod_aluno} "
                f"({self.status})")


class CobrancaAluno(models.Model):
    """Cobrança de um ciclo da mensalidade (recibo/histórico).

    Nasce do método escolhido (boleto híbrido, cartão parcelado,
    ciclo da recorrência ou baixa manual) e fecha pelo webhook
    conferido no provedor, nunca pelo payload recebido.
    """

    class Metodo(models.TextChoices):
        PIX_MANUAL = "pix_manual", "Pix manual"
        PIX_AUTOMATICO = "pix_automatico", "Pix Automático"
        CARTAO_RECORRENTE = "cartao_recorrente", "Cartão recorrente"
        BOLETO_HIBRIDO = "boleto_hibrido", "Boleto híbrido"
        CARTAO_PARCELADO = "cartao_parcelado", "Cartão parcelado"
        BAIXA_MANUAL = "baixa_manual", "Baixa manual"

    class Status(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        PAGA = "paga", "Paga"
        RECUSADA = "recusada", "Recusada"
        CANCELADA = "cancelada", "Cancelada"
        EXPIRADA = "expirada", "Expirada"
        ESTORNADA = "estornada", "Estornada"

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE,
        related_name="cobrancas_alunos")
    assinatura = models.ForeignKey(
        AssinaturaAluno, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="cobrancas")
    cod_aluno = models.BigIntegerField()
    metodo = models.CharField(max_length=30, choices=Metodo.choices)
    competencia = models.CharField(max_length=6, blank=True)
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    vencimento = models.DateField()
    status = models.CharField(
        max_length=20, choices=Status.choices,
        default=Status.PENDENTE)
    provedor_id = models.CharField(
        max_length=120, null=True, blank=True, unique=True)
    provedor_id_secundario = models.CharField(
        max_length=120, blank=True)
    referencia_externa = models.CharField(max_length=100, unique=True)
    parcelas = models.PositiveSmallIntegerField(default=1)
    boleto_url = models.URLField(blank=True)
    codigo_barras = models.CharField(max_length=80, blank=True)
    qr_code = models.TextField(blank=True)
    qr_code_base64 = models.TextField(blank=True)
    tentativas = models.PositiveIntegerField(default=0)
    ultimo_erro = models.CharField(max_length=300, blank=True)
    pago_em = models.DateTimeField(null=True, blank=True)
    baixa_manual_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="baixas_alunos")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_cobranca_aluno"
        ordering = ["-criado_em"]
        indexes = [
            models.Index(fields=["academia", "status", "vencimento"],
                         name="cobr_aluno_acad_status_idx"),
            models.Index(fields=["academia", "cod_aluno"],
                         name="cobr_aluno_acad_aluno_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(valor__gt=0),
                name="cobr_aluno_valor_positivo"),
        ]

    def __str__(self):
        return (f"Cobrança {self.metodo} aluno {self.cod_aluno} "
                f"{self.competencia} ({self.status})")


class AparelhoPush(models.Model):
    """Aparelho do app que recebe push com o app fechado.

    Token FCM/APNs do aparelho; papel/codigo/academia nascem do
    token de sessao no registro, nunca do corpo do pedido.
    """

    academia_id = models.BigIntegerField(blank=True, null=True)
    papel = models.CharField(max_length=20)
    codigo = models.BigIntegerField()
    plataforma = models.CharField(max_length=20)
    token = models.TextField(unique=True)
    ativo = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    ultimo_uso_em = models.DateTimeField(blank=True, null=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_aparelho_push"
        ordering = ["-atualizado_em"]
        indexes = [
            models.Index(
                fields=["academia_id", "papel", "codigo", "ativo"],
                name="push_destinatario_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(papel__in=["aluno", "instrutor", "admin"]),
                name="push_papel_check"),
            models.CheckConstraint(
                condition=models.Q(
                    plataforma__in=["android", "ios"]),
                name="push_plataforma_check"),
        ]

    def __str__(self):
        return f"Push {self.plataforma} {self.papel} {self.codigo}"


class AcessoAcademia(models.Model):
    """Controle de acesso/catraca da academia (migration 0025).

    Um sistema so, variacao por configuracao: o modo diz como a
    academia ja controla a entrada e manda nos campos da tela
    Acesso (padrao do Financeiro). A chave do conector fica so
    como hash; o valor cru aparece uma vez, ao gerar/trocar.
    """

    class Modo(models.TextChoices):
        REDE = "rede", "Catraca moderna (rede/IP)"
        RELE = "rele", "Catraca antiga (relé na botoeira)"
        SINCRONIZACAO = (
            "sincronizacao", "Sincronizar com o sistema atual")
        RECEPCAO_QR = "recepcao_qr", "Recepção com QR do app"

    class Offline(models.TextChoices):
        ULTIMA_LISTA = (
            "ultima_lista", "Usar a última lista sincronizada")
        LIBERAR = "liberar", "Liberar todo mundo"
        BLOQUEAR = "bloquear", "Bloquear todo mundo"

    academia = models.OneToOneField(
        Academia, on_delete=models.CASCADE,
        related_name="acesso_catraca")
    ativo = models.BooleanField(default=False)
    modo = models.CharField(
        max_length=20, choices=Modo.choices, default=Modo.REDE)
    # Rede/IP: endereco da catraca na rede da academia; o
    # conector local fala com ela, o servidor nunca alcanca o IP.
    catraca_host = models.CharField(max_length=120, blank=True)
    catraca_porta = models.PositiveIntegerField(
        null=True, blank=True)
    # Rele: pulso na botoeira (ms) e canal do rele de rede/USB.
    rele_pulso_ms = models.PositiveIntegerField(default=500)
    rele_canal = models.PositiveSmallIntegerField(default=1)
    # Sincronizacao: para onde o conector empurra a lista de
    # autorizados do sistema que a academia ja usa (opcional;
    # sem URL, o sistema atual consulta a nossa lista).
    sincronizacao_url = models.URLField(blank=True)
    bloquear_inadimplente = models.BooleanField(default=True)
    carencia_dias = models.PositiveSmallIntegerField(default=5)
    permitir_experimental = models.BooleanField(default=True)
    anti_passback = models.BooleanField(default=False)
    offline = models.CharField(
        max_length=20, choices=Offline.choices,
        default=Offline.ULTIMA_LISTA)
    chave_conector_hash = models.CharField(
        max_length=64, blank=True)
    conector_visto_em = models.DateTimeField(null=True, blank=True)
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="acessos_atualizados")
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_acesso_academia"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(carencia_dias__lte=90),
                name="acesso_carencia_ate_90"),
            models.CheckConstraint(
                condition=(
                    models.Q(catraca_porta__isnull=True)
                    | models.Q(catraca_porta__gte=1,
                               catraca_porta__lte=65535)),
                name="acesso_porta_valida"),
            models.CheckConstraint(
                condition=models.Q(
                    rele_pulso_ms__gte=100, rele_pulso_ms__lte=10000),
                name="acesso_pulso_valido"),
        ]

    def __str__(self):
        estado = "ativo" if self.ativo else "desligado"
        return f"Acesso {self.modo} ({estado}) em {self.academia}"

    @property
    def conector_configurado(self):
        return bool(self.chave_conector_hash)


class RegistroAcesso(models.Model):
    """Passagem decidida/registrada na catraca (migration 0025).

    Uma linha por tentativa: liberada ou bloqueada, com o motivo
    que a tela/conector mostrou. Alimenta anti-passback, ultimos
    acessos do admin e a conferencia do dia.
    """

    class Direcao(models.TextChoices):
        ENTRADA = "entrada", "Entrada"
        SAIDA = "saida", "Saída"

    academia = models.ForeignKey(
        Academia, on_delete=models.CASCADE,
        related_name="registros_acesso")
    papel = models.CharField(max_length=20, blank=True)
    codigo = models.BigIntegerField(null=True, blank=True)
    nome = models.CharField(max_length=160, blank=True)
    identificador = models.CharField(max_length=80, blank=True)
    metodo = models.CharField(max_length=30, blank=True)
    direcao = models.CharField(
        max_length=10, choices=Direcao.choices,
        default=Direcao.ENTRADA)
    liberado = models.BooleanField(default=False)
    motivo = models.CharField(max_length=200, blank=True)
    origem = models.CharField(max_length=30, default="conector")
    criado_em = models.DateTimeField(auto_now_add=True)

    objects = DaAcademiaQuerySet.as_manager()

    class Meta:
        db_table = "plataforma_registro_acesso"
        ordering = ["-criado_em", "-id"]
        indexes = [
            models.Index(
                fields=["academia", "-criado_em"],
                name="acesso_acad_data_idx"),
            models.Index(
                fields=["academia", "papel", "codigo", "-criado_em"],
                name="acesso_pessoa_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    direcao__in=["entrada", "saida"]),
                name="acesso_direcao_check"),
        ]

    def __str__(self):
        estado = "liberado" if self.liberado else "bloqueado"
        return f"Acesso {estado} {self.nome or self.identificador}"
