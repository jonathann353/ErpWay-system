"""Testes B01+B03+B05: isolamento, revogacao e fallback.

Duas academias completas com dados espelho no SQLite efemero,
Supabase/API falsos: nenhum teste toca banco real nem servico
externo. A matriz prova que a academia A nao le, edita, exclui,
cobra, notifica, relata nem convida dados da academia B.
"""

from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from aluno import views

from .dominios.core import escritas_orm

from .dominios.core import leituras_orm

from .dominios.core import tenant
from aluno.dominios.core import base
from aluno.models_espelho import (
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
from aluno.models_plataforma import (
    Academia,
    AuditoriaPlataforma,
    ConvitePrimeiroAcesso,
    VinculoAcademia,
)

class FakeQuery:
    """Supabase falso que filtra eq/in_/limit de verdade."""

    def __init__(self, linhas):
        self.linhas = [dict(linha) for linha in linhas]
        self._limite = None

    def select(self, *args, **kwargs):
        return self

    def insert(self, payload):
        self.linhas = [payload]
        return self

    def update(self, payload):
        return self

    def delete(self):
        return self

    def eq(self, coluna, valor):
        self.linhas = [
            linha for linha in self.linhas
            if str(linha.get(coluna)) == str(valor)]
        return self

    def in_(self, coluna, valores):
        valores = {str(v) for v in valores}
        self.linhas = [
            linha for linha in self.linhas
            if str(linha.get(coluna)) in valores]
        return self

    def is_(self, coluna, valor):
        if valor == "null":
            self.linhas = [
                linha for linha in self.linhas
                if linha.get(coluna) is None]
        return self

    def order(self, *args, **kwargs):
        return self

    def range(self, inicio, fim):
        self.linhas = self.linhas[inicio:fim + 1]
        return self

    def limit(self, quantidade):
        self._limite = quantidade
        return self

    def execute(self):
        from types import SimpleNamespace
        linhas = self.linhas
        if self._limite is not None:
            linhas = linhas[:self._limite]
        return SimpleNamespace(data=linhas)


class FakeSupabase:
    def __init__(self, dados_por_tabela=None):
        self.dados_por_tabela = dados_por_tabela or {}

    def table(self, nome):
        return FakeQuery(self.dados_por_tabela.get(nome, []))


MODELOS = (
    InstrutorEspelho, PlanoEspelho, AlunoEspelho,
    AulaExperimentalEspelho, AvaliacaoFisicaEspelho,
    TreinoEspelho, ExercicioEspelho, PagamentoEspelho,
    NotificacaoEspelho,
)
DONO = override_settings(
    PLATFORM_OWNER_USERNAMES=("jonathan-dono",))


class DuasAcademiasBase(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with connection.schema_editor() as editor:
            for modelo in MODELOS:
                editor.create_model(modelo)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as editor:
            for modelo in reversed(MODELOS):
                editor.delete_model(modelo)
        super().tearDownClass()

    def tearDown(self):
        with connection.cursor() as cursor:
            for tabela in (
                    "exercicio", "treino", "avaliacao_fisica",
                    "pagamentos", "notificacoes",
                    "aulas_experimentais", "aluno", "instrutor",
                    "planos"):
                cursor.execute(f"DELETE FROM {tabela}")
        super().tearDown()

    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.academia_a = Academia.objects.create(
            nome="Academia A", slug="academia-a",
            email_responsavel="a@exemplo.com",
            status=Academia.Status.ATIVA)
        self.academia_b = Academia.objects.create(
            nome="Academia B", slug="academia-b",
            email_responsavel="b@exemplo.com",
            status=Academia.Status.ATIVA)
        self.admin_a = User.objects.create_user(
            "admin-a", password="x")
        self.admin_b = User.objects.create_user(
            "admin-b", password="x")
        VinculoAcademia.objects.create(
            academia=self.academia_a, usuario=self.admin_a,
            papel="admin", ativo=True)
        VinculoAcademia.objects.create(
            academia=self.academia_b, usuario=self.admin_b,
            papel="admin", ativo=True)
        self.dados = {}
        for rotulo, academia in (("a", self.academia_a),
                                 ("b", self.academia_b)):
            instrutor = InstrutorEspelho.objects.create(
                nome=f"Igor {rotulo.upper()}", num_confef="1",
                telefone="51", funcao="Musculação",
                email=f"igor{rotulo}@exemplo.com", status=True,
                academia_id=academia.pk)
            plano = PlanoEspelho.objects.create(
                slug=f"plano-{rotulo}", nome=f"Plano {rotulo}",
                duracao_meses=1, valor_mensal=100,
                academia_id=academia.pk)
            aluno = AlunoEspelho.objects.create(
                nome=f"Maria{rotulo.upper()}", sobrenome="Silva",
                documento=f"doc{rotulo}",
                email=f"maria{rotulo}@exemplo.com",
                telefone="51",
                cod_instrutor_id=instrutor.cod_instrutor,
                cod_plano_id=plano.pk, status="true",
                academia_id=academia.pk)
            treino = TreinoEspelho.objects.create(
                tipo_treino="Peito", cod_aluno_id=aluno.cod_aluno,
                cod_instrutor_id=instrutor.cod_instrutor,
                criado_em="2026-12-23T10:00:00Z",
                academia_id=academia.pk)
            exercicio = ExercicioEspelho.objects.create(
                serie=3, repeticao=10, exercicio="Supino",
                cod_treino_id=treino.cod_treino, concluido=True,
                academia_id=academia.pk)
            pagamento = PagamentoEspelho.objects.create(
                aluno_id=aluno.cod_aluno,
                email=aluno.email, valor=100, status="approved",
                mp_payment_id=f"mp-{rotulo}",
                academia_id=academia.pk)
            NotificacaoEspelho.objects.create(
                destinatario_papel="admin", tipo="teste",
                titulo=f"Aviso {rotulo}", mensagem="oi",
                criado_em="2026-12-23T10:00:00Z",
                academia_id=academia.pk)
            self.dados[rotulo] = {
                "academia": academia, "instrutor": instrutor,
                "plano": plano, "aluno": aluno, "treino": treino,
                "exercicio": exercicio, "pagamento": pagamento,
            }
        self.legado = AlunoEspelho.objects.create(
            nome="Legado", documento="doclegado",
            email="legado@exemplo.com", telefone="51",
            cod_instrutor_id=(
                self.dados["a"]["instrutor"].cod_instrutor),
            status="true", academia_id=None)
        self.entrar(self.admin_a, self.academia_a)

    def entrar(self, usuario, academia, client=None):
        client = client or self.client
        session = client.session
        session["user_id"] = usuario.pk
        session["username"] = usuario.username
        session["papel"] = "admin"
        session["academia_id"] = academia.pk
        session["academia_nome"] = academia.nome
        session.save()
        client.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)
        return client

    def linhas(self, rotulo):
        d = self.dados[rotulo]
        return {
            "aluno": [{
                "cod_aluno": d["aluno"].cod_aluno,
                "nome": d["aluno"].nome, "sobrenome": "Silva",
                "email": d["aluno"].email, "status": "true",
                "Cod_instrutor": d["instrutor"].cod_instrutor,
                "Cod_plano": d["plano"].pk,
                "academia_id": d["academia"].pk}],
            "instrutor": [{
                "cod_instrutor": d["instrutor"].cod_instrutor,
                "nome": d["instrutor"].nome,
                "email": d["instrutor"].email, "status": True,
                "academia_id": d["academia"].pk}],
            "planos": [{
                "id": d["plano"].pk, "nome": d["plano"].nome,
                "valor_mensal": 100,
                "academia_id": d["academia"].pk}],
            "pagamentos": [{
                "aluno": d["aluno"].cod_aluno, "valor": 100,
                "status": "approved",
                "mp_payment_id": f"mp-{rotulo}",
                "criado_em": "2026-12-23T10:00:00Z",
                "academia_id": d["academia"].pk}],
            "avaliacao_fisica": [],
            "aulas_experimentais": [],
            "notificacoes": [{
                "id": 1 if rotulo == "a" else 2,
                "destinatario_papel": "admin",
                "destinatario_codigo": None, "tipo": "teste",
                "titulo": f"Aviso {rotulo}", "mensagem": "oi",
                "lida": False,
                "criado_em": "2026-12-23T10:00:00Z",
                "academia_id": d["academia"].pk}],
        }

    def fake_tudo(self):
        dados = {}
        for rotulo in ("a", "b"):
            for tabela, linhas in self.linhas(rotulo).items():
                dados.setdefault(tabela, []).extend(linhas)
        dados["aluno"].append({
            "cod_aluno": self.legado.cod_aluno, "nome": "Legado",
            "email": "legado@exemplo.com", "status": "true",
            "Cod_instrutor": (
                self.dados["a"]["instrutor"].cod_instrutor),
            "academia_id": None})
        return FakeSupabase(dados)

    def api_dados(self, url, chave="dados", vazio_404=False):
        if "listar/aluno" in url:
            return (self.linhas("a")["aluno"]
                    + self.linhas("b")["aluno"])
        if "listar/instrutor" in url:
            return (self.linhas("a")["instrutor"]
                    + self.linhas("b")["instrutor"])
        return []


class IsolamentoTests(DuasAcademiasBase):
    def test_dashboard_so_mostra_a_propria_academia(self):
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(base, "_api_dados",
                             side_effect=self.api_dados):
            resposta = self.client.get(reverse("dashboard"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "MariaA")
        self.assertNotContains(resposta, "MariaB")
        self.assertNotContains(resposta, "Legado")
        self.assertEqual(resposta.context["total_alunos"], 1)
        self.assertEqual(
            float(resposta.context["faturamento_aprovado"]), 100)

    def test_relatorio_csv_so_da_propria(self):
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(base, "_api_dados",
                             side_effect=self.api_dados):
            resposta = self.client.get(reverse("relatorio_csv"))
        corpo = resposta.content.decode()
        self.assertIn("MariaA", corpo)
        self.assertNotIn("MariaB", corpo)
        self.assertIn("mp-a", corpo)
        self.assertNotIn("mp-b", corpo)

    def test_editar_e_excluir_de_outra_academia_403(self):
        aluno_b = self.dados["b"]["aluno"]
        instrutor_b = self.dados["b"]["instrutor"]
        with patch.object(base, "supabase", self.fake_tudo()):
            r1 = self.client.post(
                reverse("editar_aluno", args=[aluno_b.cod_aluno]),
                {"nome": "Invadido"})
            r2 = self.client.post(
                reverse("excluir_aluno", args=[aluno_b.cod_aluno]))
            r3 = self.client.post(
                reverse("editar_instrutor",
                        args=[instrutor_b.cod_instrutor]),
                {"nome": "Invadido"})
            r4 = self.client.post(
                reverse("excluir_instrutor",
                        args=[instrutor_b.cod_instrutor]))
        for resposta in (r1, r2, r3, r4):
            self.assertEqual(resposta.status_code, 403)
        aluno_b.refresh_from_db()
        self.assertEqual(aluno_b.nome, "MariaB")

    def test_relacao_cruzada_recusada_no_cadastro(self):
        with patch.object(base, "supabase", self.fake_tudo()):
            resposta = self.client.post(
                reverse("cadastrar_aluno"), {
                    "nome": "Novo", "email": "novo@exemplo.com",
                    "Cod_instrutor": (
                        self.dados["b"]["instrutor"]
                        .cod_instrutor),
                    "plano": self.dados["a"]["plano"].pk})
        self.assertEqual(resposta.status_code, 302)
        self.assertFalse(AlunoEspelho.objects.filter(
            email="novo@exemplo.com").exists())

    def test_notificacoes_so_da_propria(self):
        with patch.object(base, "supabase", self.fake_tudo()):
            resposta = self.client.get(reverse("notificacoes"))
        titulos = [n["titulo"]
                   for n in resposta.json()["itens"]]
        self.assertEqual(titulos, ["Aviso a"])

    def test_convite_de_outra_academia_recusado(self):
        aluno_b = self.dados["b"]["aluno"]
        with patch.object(base, "supabase", self.fake_tudo()):
            self.client.post(
                reverse("enviar_convite_primeiro_acesso",
                        args=["aluno", aluno_b.cod_aluno]), {})
        self.assertFalse(ConvitePrimeiroAcesso.objects.filter(
            cod_registro=aluno_b.cod_aluno).exists())

    def test_escrita_carimba_tenant_e_fallback_nao_vaza(self):
        with tenant.escopo(self.academia_a.pk):
            capturado = {}
            escritas_orm.criar_aluno({
                "nome": "Novo", "email": "novo@exemplo.com",
                "Cod_instrutor": (
                    self.dados["a"]["instrutor"].cod_instrutor),
                "academia_id": self.academia_b.pk,
            }, lambda dados: capturado.update(dados))
            self.assertEqual(
                capturado["academia_id"], self.academia_a.pk)
            linhas = leituras_orm.alunos(
                lambda: self.linhas("a")["aluno"]
                + self.linhas("b")["aluno"])
            self.assertEqual(
                [linha["nome"] for linha in linhas], ["MariaA"])
            # Linha sem academia_id nao prova tenant: fecha.
            self.assertEqual(
                leituras_orm.alunos(lambda: [{"nome": "Sem"}]), [])

    def test_exercicio_concluido_nunca_desmarca_no_fallback(self):
        exercicio_b = self.dados["b"]["exercicio"]
        with tenant.escopo(self.academia_a.pk):
            linhas = leituras_orm.exercicio_por_id(
                exercicio_b.cod_exercicio,
                lambda: {"cod_exercicio": exercicio_b.cod_exercicio,
                         "concluido": True,
                         "academia_id": self.academia_b.pk})
            self.assertEqual(linhas, {})

    def test_backfill_dry_run_aplicacao_e_idempotencia(self):
        saida = StringIO()
        call_command(
            "backfill_academia_legado",
            academia_id=self.academia_a.pk, stdout=saida)
        self.assertIn("Dry-run", saida.getvalue())
        self.legado.refresh_from_db()
        self.assertIsNone(self.legado.academia_id)
        call_command(
            "backfill_academia_legado",
            academia_id=self.academia_a.pk, aplicar=True,
            stdout=StringIO())
        self.legado.refresh_from_db()
        self.assertEqual(self.legado.academia_id,
                         self.academia_a.pk)
        saida = StringIO()
        call_command(
            "backfill_academia_legado",
            academia_id=self.academia_a.pk, aplicar=True,
            stdout=saida)
        self.assertIn("0 registro(s)", saida.getvalue())


@DONO
class RevogacaoTests(DuasAcademiasBase):
    def entrar_dono(self):
        User = get_user_model()
        dono = User.objects.create_user(
            "jonathan-dono", password="x")
        client = Client()
        session = client.session
        session["user_id"] = dono.pk
        session["username"] = dono.username
        session["papel"] = "dono_plataforma"
        session.save()
        client.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)
        return client

    def test_revogacao_manual_derruba_sessao(self):
        dono = self.entrar_dono()
        resposta = dono.post(reverse(
            "dono_academia_revogar_admin",
            args=[self.academia_a.pk]))
        self.assertEqual(resposta.status_code, 302)
        self.assertFalse(VinculoAcademia.objects.get(
            academia=self.academia_a,
            usuario=self.admin_a).ativo)
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="admin_revogado",
            academia=self.academia_a).exists())
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(base, "_api_dados",
                             side_effect=self.api_dados):
            resposta = self.client.get(reverse("dashboard"))
        self.assertEqual(resposta.status_code, 403)
        self.assertContains(
            resposta, "revogado", status_code=403)

    def test_trocar_responsavel_revoga_admin_anterior(self):
        dono = self.entrar_dono()
        resposta = dono.post(
            reverse("dono_academia_editar",
                    args=[self.academia_a.pk]), {
                "nome": "Academia A", "slug": "academia-a",
                "documento": "", "nome_responsavel": "Novo Resp",
                "email_responsavel": "novo@exemplo.com",
                "telefone": "", "plano_saas": "Profissional",
                "vencimento": "aniversario_matricula",
                "vencimento_dia_fixo": "",
                "assinaturas": "principal_e_adicionais",
                "cobranca": "consolidada", "cadastro": "convite",
                "matricula_cobrada": "1",
                "tolerancia_atraso_dias": "5",
                "bloqueio_acesso_dias": "15",
            })
        self.assertEqual(resposta.status_code, 302)
        self.assertFalse(VinculoAcademia.objects.get(
            academia=self.academia_a,
            usuario=self.admin_a).ativo)

    def test_conta_desativada_cai_na_hora(self):
        self.admin_a.is_active = False
        self.admin_a.save(update_fields=["is_active"])
        resposta = self.client.get(reverse("dashboard"))
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/")


class PreChecagem0006Tests(DuasAcademiasBase):
    def test_pronto_0006_e_parcial_para(self):
        from aluno.management.commands.preparar_migrations_fase1 import (
            COLUNAS_0003, COLUNAS_INTERNAS_ATUAIS,
            MIGRATIONS_ATE_0005, TABELAS_INTERNAS,
            TABELAS_PLATAFORMA, TABELAS_VIVAS, classificar)

        tabelas = (set(TABELAS_VIVAS) | set(TABELAS_INTERNAS)
                   | set(TABELAS_PLATAFORMA)
                   - {"plataforma_dois_fatores_dono"})
        colunas = {}
        for (tabela, coluna), tamanho in \
                COLUNAS_INTERNAS_ATUAIS.items():
            colunas.setdefault(tabela, {})[coluna] = tamanho
        for tabela, nomes in COLUNAS_0003.items():
            colunas[tabela] = {nome: None for nome in nomes}
        internas = {
            ("admin", "0001_initial"), ("auth", "0001_initial"),
            ("contenttypes", "0001_initial"),
            ("contenttypes", "0002_remove_content_type_name"),
            ("sessions", "0001_initial"),
        }
        registros = set(internas) | {
            ("aluno", nome) for nome in MIGRATIONS_ATE_0005}
        cenario, _ = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual(cenario, "pronto_0006")
        colunas.setdefault("aluno", {})["academia_id"] = None
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual(cenario, "parar")
        self.assertTrue(any("parcial" in m for m in motivos))
