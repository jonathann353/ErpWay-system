"""Testes da area do dono da plataforma.

Banco de teste efemero (SQLite via erpway.test_settings): nenhum
teste toca banco real, e-mail real ou servico externo. O convite
nunca expoe token cru: so o hash fica gravado.
"""

from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from aluno import views_dono
from aluno.models_plataforma import (
    Academia,
    AuditoriaPlataforma,
    ConfiguracaoAcademia,
    ConviteAcademia,
    ModuloAcademia,
)

DADOS = {
    "nome": "Academia Norte",
    "slug": "",
    "documento": "12.345.678/0001-90",
    "nome_responsavel": "Carla Souza",
    "email_responsavel": "Carla@Exemplo.com",
    "telefone": "(51) 99999-0000",
    "plano_saas": "Profissional",
}
CONFIG = {
    "vencimento": "aniversario_matricula",
    "vencimento_dia_fixo": "",
    "assinaturas": "principal_e_adicionais",
    "cobranca": "consolidada",
    "cadastro": "convite",
    "matricula_cobrada": "1",
    "tolerancia_atraso_dias": "5",
    "bloqueio_acesso_dias": "15",
}


def sessao(client, usuario, papel):
    session = client.session
    session["user_id"] = usuario.pk if usuario else 999
    session["username"] = usuario.username if usuario else "teste"
    session["papel"] = papel
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key


class AreaDoDonoBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.dono = User.objects.create_user(
            "jonathan", password="x", is_superuser=True, is_staff=True)
        cls.admin_academia = User.objects.create_user(
            "admin-academia", password="x", is_staff=True)
        cls.aluno = User.objects.create_user("aluno", password="x")
        cls.instrutor = User.objects.create_user("instrutor", password="x")

    def entrar_como_dono(self):
        sessao(self.client, self.dono, "admin")

    def criar_academia(self, **extra):
        dados = dict(DADOS, **extra)
        resposta = self.client.post(
            reverse("plataforma_academia_criar"), dados)
        self.assertEqual(resposta.status_code, 302)
        return Academia.objects.get(nome=dados["nome"])

    def editar(self, academia, dados=None, config=None):
        payload = dict(DADOS)
        payload.update({
            "nome": academia.nome, "slug": academia.slug,
            "documento": academia.documento,
            "nome_responsavel": academia.nome_responsavel,
            "email_responsavel": academia.email_responsavel,
            "telefone": academia.telefone,
            "plano_saas": academia.plano_saas or "Profissional",
        })
        payload.update(dados or {})
        payload.update(CONFIG)
        payload.update(config or {})
        return self.client.post(
            reverse("plataforma_academia_editar", args=[academia.pk]),
            payload)


class AcessoTests(AreaDoDonoBase):
    def test_anonimo_cai_no_login(self):
        resposta = self.client.get(reverse("plataforma_dono"))
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/")

    def test_aluno_e_instrutor_recebem_403(self):
        for usuario, papel in ((self.aluno, "aluno"),
                               (self.instrutor, "instrutor")):
            sessao(self.client, usuario, papel)
            self.assertEqual(
                self.client.get(reverse("plataforma_dono")).status_code,
                403)

    def test_admin_de_academia_sem_superusuario_recebe_403(self):
        sessao(self.client, self.admin_academia, "admin")
        self.assertEqual(
            self.client.get(reverse("plataforma_dono")).status_code, 403)
        resposta = self.client.post(
            reverse("plataforma_academia_criar"), DADOS)
        self.assertEqual(resposta.status_code, 403)
        self.assertEqual(Academia.objects.count(), 0)

    def test_dono_abre_a_area(self):
        self.entrar_como_dono()
        resposta = self.client.get(reverse("plataforma_dono"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Área do dono")
        self.assertContains(resposta, "bottom-nav")
        self.assertContains(resposta, "© 2026 ERP Way")

    def test_sem_tabelas_degrada_sem_500_e_sem_gravar(self):
        self.entrar_como_dono()
        with patch.object(views_dono, "_plataforma_disponivel",
                          return_value=False):
            resposta = self.client.get(reverse("plataforma_dono"))
            self.assertEqual(resposta.status_code, 200)
            self.assertContains(
                resposta, "ainda não foram aplicadas no banco")
            resposta = self.client.post(
                reverse("plataforma_academia_criar"), DADOS)
            self.assertEqual(resposta.status_code, 302)
        self.assertEqual(Academia.objects.count(), 0)

    def test_escrita_exige_post_e_csrf(self):
        self.entrar_como_dono()
        self.assertEqual(
            self.client.get(
                reverse("plataforma_academia_criar")).status_code, 405)
        cliente_csrf = Client(enforce_csrf_checks=True)
        sessao(cliente_csrf, self.dono, "admin")
        resposta = cliente_csrf.post(
            reverse("plataforma_academia_criar"), DADOS)
        self.assertEqual(resposta.status_code, 403)
        self.assertEqual(Academia.objects.count(), 0)


class CadastroEdicaoTests(AreaDoDonoBase):
    def setUp(self):
        self.entrar_como_dono()

    def test_cadastrar_cria_trial_config_convite_e_auditoria(self):
        academia = self.criar_academia()
        self.assertEqual(academia.status, Academia.Status.TRIAL)
        self.assertEqual(academia.slug, "academia-norte")
        self.assertEqual(academia.documento, "12345678000190")
        self.assertEqual(academia.email_responsavel, "carla@exemplo.com")
        self.assertIsNotNone(academia.trial_termina_em)
        dias = (academia.trial_termina_em - timezone.now()).days
        self.assertIn(dias, (13, 14))
        config = ConfiguracaoAcademia.objects.get(academia=academia)
        self.assertTrue(config.matricula_cobrada)
        self.assertEqual(config.bloqueio_acesso_dias, 15)
        convite = ConviteAcademia.objects.get(academia=academia)
        self.assertEqual(convite.status, ConviteAcademia.Status.PENDENTE)
        self.assertEqual(len(convite.token_hash), 64)
        self.assertIsNone(convite.enviado_em)
        acoes = set(AuditoriaPlataforma.objects.values_list(
            "acao", flat=True))
        self.assertIn("academia_criada", acoes)
        self.assertIn("convite_criado", acoes)
        # Cai na edicao para conferir.
        resposta = self.client.get(reverse("plataforma_dono"))
        self.assertContains(resposta, f"modal-academia-{academia.pk}")

    def test_slug_duplicado_e_recusado_no_cadastro_e_na_edicao(self):
        primeira = self.criar_academia()
        resposta = self.client.post(
            reverse("plataforma_academia_criar"),
            dict(DADOS, nome="Outra", slug=primeira.slug,
                 email_responsavel="outra@exemplo.com"))
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(Academia.objects.count(), 1)
        segunda = self.criar_academia(
            nome="Academia Sul", email_responsavel="sul@exemplo.com")
        self.editar(segunda, {"slug": primeira.slug})
        segunda.refresh_from_db()
        self.assertNotEqual(segunda.slug, primeira.slug)

    def test_editar_reflete_lista_kpis_e_auditoria(self):
        academia = self.criar_academia()
        self.editar(academia, {"nome": "Academia Norte Prime",
                               "plano_saas": "Premium"})
        academia.refresh_from_db()
        self.assertEqual(academia.nome, "Academia Norte Prime")
        resposta = self.client.get(reverse("plataforma_dono"))
        self.assertContains(resposta, "Academia Norte Prime")
        self.assertContains(resposta, "Premium")
        registro = AuditoriaPlataforma.objects.filter(
            acao="academia_editada").first()
        self.assertIn("nome", registro.detalhes["campos"])

    def test_trocar_email_invalida_convite_e_gera_novo(self):
        academia = self.criar_academia()
        antigo = ConviteAcademia.objects.get(academia=academia)
        self.editar(academia,
                    {"email_responsavel": "nova@exemplo.com"})
        antigo.refresh_from_db()
        self.assertEqual(antigo.status, ConviteAcademia.Status.REVOGADO)
        novo = ConviteAcademia.objects.filter(
            academia=academia,
            status=ConviteAcademia.Status.PENDENTE).get()
        self.assertEqual(novo.email, "nova@exemplo.com")
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="responsavel_trocado").exists())

    def test_documento_invalido_nao_grava(self):
        resposta = self.client.post(
            reverse("plataforma_academia_criar"),
            dict(DADOS, documento="123"))
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(Academia.objects.count(), 0)

    def test_configuracao_isolada_entre_duas_academias(self):
        uma = self.criar_academia()
        outra = self.criar_academia(
            nome="Academia Sul", email_responsavel="sul@exemplo.com")
        self.editar(uma, config={
            "vencimento": "dia_fixo", "vencimento_dia_fixo": "10",
            "cobranca": "separada"})
        uma.refresh_from_db()
        outra.refresh_from_db()
        self.assertEqual(
            uma.configuracao_efetiva()["vencimento_dia_fixo"], 10)
        self.assertEqual(
            outra.configuracao_efetiva()["vencimento"],
            "aniversario_matricula")
        self.assertTrue(uma.implantacao_config_revisada)
        self.assertFalse(outra.implantacao_config_revisada)

    def test_dia_fixo_sem_dia_e_recusado(self):
        academia = self.criar_academia()
        self.editar(academia, config={"vencimento": "dia_fixo",
                                      "vencimento_dia_fixo": ""})
        academia.refresh_from_db()
        self.assertEqual(academia.configuracao_efetiva()["vencimento"],
                         "aniversario_matricula")


class ModulosStatusConviteTests(AreaDoDonoBase):
    def setUp(self):
        self.entrar_como_dono()
        self.academia = self.criar_academia()

    def test_modulo_liga_so_naquela_academia(self):
        outra = self.criar_academia(
            nome="Academia Sul", email_responsavel="sul@exemplo.com")
        self.client.post(
            reverse("plataforma_academia_modulo",
                    args=[self.academia.pk, "baixa_manual"]),
            {"ativo": "1"})
        self.academia.refresh_from_db()
        outra.refresh_from_db()
        self.assertTrue(self.academia.modulo_ativo("baixa_manual"))
        self.assertFalse(outra.modulo_ativo("baixa_manual"))
        self.assertTrue(self.academia.modulo_ativo("pix_manual"))
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="modulo_ativado").exists())

    def test_modulo_desconhecido_403(self):
        resposta = self.client.post(
            reverse("plataforma_academia_modulo",
                    args=[self.academia.pk, "modulo_inventado"]),
            {"ativo": "1"})
        self.assertEqual(resposta.status_code, 403)
        self.assertEqual(ModuloAcademia.objects.count(), 0)

    def _status(self, acao, motivo=""):
        return self.client.post(
            reverse("plataforma_academia_status",
                    args=[self.academia.pk]),
            {"acao": acao, "motivo": motivo})

    def test_status_com_motivo_e_reativacao_ao_anterior(self):
        self._status("suspender", "inadimplencia do contrato")
        self.academia.refresh_from_db()
        self.assertEqual(self.academia.status, Academia.Status.SUSPENSA)
        self.assertEqual(self.academia.status_anterior,
                         Academia.Status.TRIAL)
        self._status("reativar")
        self.academia.refresh_from_db()
        self.assertEqual(self.academia.status, Academia.Status.TRIAL)
        self._status("ativar")
        self.academia.refresh_from_db()
        self.assertEqual(self.academia.status, Academia.Status.ATIVA)
        registro = AuditoriaPlataforma.objects.filter(
            acao="status_alterado").order_by("id").first()
        self.assertEqual(registro.detalhes["motivo"],
                         "inadimplencia do contrato")

    def test_suspender_sem_motivo_e_transicao_invalida_recusados(self):
        self._status("suspender", "")
        self.academia.refresh_from_db()
        self.assertEqual(self.academia.status, Academia.Status.TRIAL)
        self._status("reativar")
        self.academia.refresh_from_db()
        self.assertEqual(self.academia.status, Academia.Status.TRIAL)

    def test_cancelar_e_reativar_como_trial(self):
        self._status("cancelar", "contrato encerrado a pedido")
        self.academia.refresh_from_db()
        self.assertEqual(self.academia.status, Academia.Status.CANCELADA)
        self._status("reativar")
        self.academia.refresh_from_db()
        self.assertEqual(self.academia.status, Academia.Status.TRIAL)
        self.assertIsNotNone(self.academia.trial_termina_em)

    def test_convite_reenviar_renova_e_cancelar_revoga(self):
        antigo = ConviteAcademia.objects.get(academia=self.academia)
        self.client.post(reverse(
            "plataforma_academia_convite",
            args=[self.academia.pk, "reenviar"]))
        antigo.refresh_from_db()
        self.assertEqual(antigo.status, ConviteAcademia.Status.REVOGADO)
        novo = ConviteAcademia.objects.filter(
            academia=self.academia,
            status=ConviteAcademia.Status.PENDENTE).get()
        self.assertNotEqual(novo.token_hash, antigo.token_hash)
        self.client.post(reverse(
            "plataforma_academia_convite",
            args=[self.academia.pk, "cancelar"]))
        novo.refresh_from_db()
        self.assertEqual(novo.status, ConviteAcademia.Status.REVOGADO)
        self.assertFalse(ConviteAcademia.objects.filter(
            academia=self.academia,
            status=ConviteAcademia.Status.PENDENTE).exists())


class ListagemTests(AreaDoDonoBase):
    def setUp(self):
        self.entrar_como_dono()
        self.norte = self.criar_academia()
        self.sul = self.criar_academia(
            nome="Academia Sul", email_responsavel="sul@exemplo.com",
            plano_saas="Essencial")
        self.centro = self.criar_academia(
            nome="Studio Centro", email_responsavel="centro@exemplo.com",
            plano_saas="Premium")
        self.quarta = self.criar_academia(
            nome="Academia Leste", email_responsavel="leste@exemplo.com")

    def test_tabela_mostra_tres_e_ver_todas_lista_as_demais(self):
        resposta = self.client.get(reverse("plataforma_dono"))
        conteudo = resposta.content.decode()
        self.assertIn("Mostrando 3 de 4", conteudo)
        self.assertIn("modal-todas", conteudo)
        self.assertIn("Academia Leste", conteudo)

    def test_filtros_busca_status_plano_e_modulo(self):
        resposta = self.client.get(
            reverse("plataforma_dono"), {"q": "studio"})
        self.assertContains(resposta, "Mostrando 1 de 1")
        resposta = self.client.get(
            reverse("plataforma_dono"), {"plano": "Essencial"})
        self.assertContains(resposta, "Mostrando 1 de 1")
        self.client.post(
            reverse("plataforma_academia_modulo",
                    args=[self.sul.pk, "boleto_hibrido"]),
            {"ativo": "1"})
        resposta = self.client.get(
            reverse("plataforma_dono"), {"modulo": "boleto_hibrido"})
        self.assertContains(resposta, "Mostrando 1 de 1")
        resposta = self.client.get(
            reverse("plataforma_dono"), {"status": "ativa"})
        self.assertContains(resposta, "Nenhuma academia encontrada")

    def test_csv_respeita_filtro_e_audita(self):
        resposta = self.client.post(
            reverse("plataforma_academias_csv"), {"plano": "Premium"})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("erp-way-academias.csv",
                      resposta["Content-Disposition"])
        conteudo = resposta.content.decode("utf-8-sig")
        self.assertIn("Studio Centro", conteudo)
        self.assertNotIn("Academia Norte", conteudo)
        self.assertNotIn("demonstracao", conteudo.lower())
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="exportacao_csv").exists())

    def test_alertas_e_checklist_derivam_de_dados_reais(self):
        agora = timezone.now()
        Academia.objects.filter(pk=self.norte.pk).update(
            trial_termina_em=agora + timedelta(days=2))
        ConviteAcademia.objects.filter(academia=self.sul).update(
            expira_em=agora + timedelta(days=1))
        Academia.objects.filter(pk=self.centro.pk).update(
            status=Academia.Status.SUSPENSA)
        resposta = self.client.get(reverse("plataforma_dono"))
        self.assertContains(resposta, "Trial vencendo: Academia Norte")
        self.assertContains(resposta, "Convite expirando: Academia Sul")
        self.assertContains(resposta, "Academia suspensa: Studio Centro")
        # Checklist: modulos definidos (Pix manual) = 1/5; convite
        # criado mas envio pendente nao conta como enviado.
        self.assertContains(resposta, "1/5")
        self.client.post(reverse(
            "plataforma_academia_implantacao",
            args=[self.norte.pk, "dados"]))
        resposta = self.client.get(reverse("plataforma_dono"))
        self.assertContains(resposta, "2/5")

    def test_auditoria_filtravel_por_academia_e_categoria(self):
        resposta = self.client.get(
            reverse("plataforma_dono"),
            {"aud_academia": self.sul.pk, "aud_categoria": "cadastro"})
        self.assertContains(resposta, "cadastrou a academia")
        self.assertContains(resposta, "Academia Sul")
        resposta = self.client.get(
            reverse("plataforma_dono"), {"aud_categoria": "status"})
        self.assertContains(resposta, "Nenhum registro para esses filtros")
