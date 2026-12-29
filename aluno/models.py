from django.db import models
from django.contrib.auth.models import User


# Models legados sem uso nas telas e sem tabela no DDL real de
# 2026-12-22 (ver docs/fase1/inventario-schema.md). Ficam
# managed=False para a migration baseline nao criar tabelas que o
# banco nao tem; a remocao definitiva e limpeza contada posterior,
# junto do ProdutoAdminForm que ainda os referencia.
class Aula(models.Model):
    aluno = models.ForeignKey(User, on_delete=models.CASCADE, related_name='aulas')
    data_hora = models.DateTimeField()
    duracao_minutos = models.PositiveIntegerField(default=60)
    assunto = models.CharField(max_length=255, blank=True, null=True)
    status = models.CharField(
        max_length=20,
        choices=[('agendada', 'Agendada'), ('cancelada', 'Cancelada'), ('realizada', 'Realizada')],
        default='agendada'
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = 'aluno_aula'

    def __str__(self):
        return f"Aula de {self.aluno.username} em {self.data_hora.strftime('%d/%m/%Y %H:%M')}"


class ProdutoAdmin(models.Model):
    cod_treino = models.IntegerField(unique=True)  # novo campo para usar como identificador
    nome = models.CharField(max_length=100)
    status = models.BooleanField(default=False)

    class Meta:
        managed = False
        db_table = 'aluno_produtoadmin'

    def __str__(self):
        return self.nome

# Models espelho da Fase 1 (managed=False, tabelas reais de dominio).
# Importados aqui para o Django registra-los; leituras e escritas ja
# passam por eles via aluno/leituras_orm.py e aluno/escritas_orm.py.
# A migration 0001 e a baseline desse estado e nao emite DDL
# (docs/fase1/migrations-baseline.md).
from .models_espelho import (  # noqa: E402,F401
    AlunoEspelho,
    AulaExperimentalEspelho,
    AvaliacaoFisicaEspelho,
    ExercicioEspelho,
    InstrutorEspelho,
    NotificacaoEspelho,
    PagamentoEspelho,
    PlanoEspelho,
    TreinoEspelho,
)

# Models novos da plataforma (managed=True, migration 0002 nao
# aplicada): academia, configuracao, modulos/flags, convite e
# auditoria, roteados para o alias erp pelo database router.
from .models_plataforma import (  # noqa: E402,F401
    Academia,
    AuditoriaPlataforma,
    ConferenciaCadastro,
    ConsentimentoTitular,
    ConfiguracaoAcademia,
    ConviteAcademia,
    ConvitePrimeiroAcesso,
    DispositivoConfiavel,
    ImagemArmazenada,
    DoisFatoresDono,
    ItemImportacao,
    LoteImportacao,
    ModuloAcademia,
    SolicitacaoTitular,
    VinculoAcademia,
    AparelhoPush,
)
