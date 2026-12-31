"""Testes da area do dono da plataforma.

Banco de teste efemero (SQLite via erpway.test_settings): nenhum
teste toca banco real, e-mail real ou servico externo. O convite
nunca expoe token cru: so o hash fica gravado.
"""

from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aluno import views_dono

from .dominios.contas import autenticacao
from aluno.dominios.core import schema
from aluno.dominios.plataforma import base_dono
from aluno.dominios.core import base
from aluno.models_plataforma import (
    Academia,
    DoisFatoresDono,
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


def ativar_2fa_registro(usuario):
    """2FA ativo de fixture: gate do dono exige (M04)."""
    return DoisFatoresDono.objects.update_or_create(
        usuario=usuario,
        defaults={"segredo_cifrado": "fixture", "ativo": True})[0]


def sessao(client, usuario, papel):
    session = client.session
    session["user_id"] = usuario.pk if usuario else 999
    session["username"] = usuario.username if usuario else "teste"
    session["papel"] = papel
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key


@override_settings(PLATFORM_OWNER_USERNAMES=("jonathan-dono",))
class AreaDoDonoBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        # Dono: conta separada, SEM superusuario/staff. O papel vem
        # da allowlist, nao de privilegio de academia.
        cls.dono = User.objects.create_user(
            "jonathan-dono", password="segredo-teste-1")
        # Admin da academia superusuario: mesmo assim nao e dono.
        cls.admin_academia = User.objects.create_user(
            "admin-academia", password="segredo-teste-1",
            is_superuser=True, is_staff=True)
        cls.aluno = User.objects.create_user("aluno", password="x")
        cls.instrutor = User.objects.create_user("instrutor", password="x")

    def entrar_como_dono(self):
        ativar_2fa_registro(self.dono)
        sessao(self.client, self.dono, autenticacao.PAPEL_DONO_PLATAFORMA)

    def criar_academia(self, **extra):
        dados = dict(DADOS, **extra)
        resposta = self.client.post(
            reverse("dono_academia_criar"), dados)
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
            reverse("dono_academia_editar", args=[academia.pk]),
            payload)


class AcessoTests(AreaDoDonoBase):
    def test_anonimo_cai_no_login_do_dono(self):
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/dono/login/")
        resposta = self.client.post(
            reverse("dono_academia_criar"), DADOS)
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/dono/login/")
        self.assertEqual(Academia.objects.count(), 0)

    def test_aluno_e_instrutor_recebem_403(self):
        for usuario, papel in ((self.aluno, "aluno"),
                               (self.instrutor, "instrutor")):
            sessao(self.client, usuario, papel)
            self.assertEqual(
                self.client.get(reverse("dono_dashboard")).status_code,
                403)

    def test_admin_de_academia_superusuario_recebe_403(self):
        sessao(self.client, self.admin_academia, "admin")
        self.assertEqual(
            self.client.get(reverse("dono_dashboard")).status_code, 403)
        resposta = self.client.post(
            reverse("dono_academia_criar"), DADOS)
        self.assertEqual(resposta.status_code, 403)
        self.assertEqual(Academia.objects.count(), 0)

    def test_dono_abre_a_area(self):
        self.entrar_como_dono()
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Área do dono")
        self.assertContains(resposta, "bottom-nav")
        self.assertContains(
            resposta, f"© {timezone.localdate().year} ERP Way")

    def test_sem_tabelas_degrada_sem_500_e_sem_gravar(self):
        self.entrar_como_dono()
        with patch.object(base_dono, "_estado_plataforma",
                          return_value=schema.AUSENTE):
            resposta = self.client.get(reverse("dono_dashboard"))
            self.assertEqual(resposta.status_code, 200)
            self.assertContains(
                resposta, "ainda não foram aplicadas no banco")
            resposta = self.client.post(
                reverse("dono_academia_criar"), DADOS)
            self.assertEqual(resposta.status_code, 302)
        self.assertEqual(Academia.objects.count(), 0)

    def test_escrita_exige_post_e_csrf(self):
        self.entrar_como_dono()
        self.assertEqual(
            self.client.get(
                reverse("dono_academia_criar")).status_code, 405)
        cliente_csrf = Client(enforce_csrf_checks=True)
        sessao(cliente_csrf, self.dono, autenticacao.PAPEL_DONO_PLATAFORMA)
        resposta = cliente_csrf.post(
            reverse("dono_academia_criar"), DADOS)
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
        # Sucesso fecha o modal: volta para a lista sem reabrir perfil.
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertContains(resposta, f"modal-academia-{academia.pk}")
        self.assertContains(resposta, 'data-abrir=""')
        self.assertContains(resposta, 'data-novo="0"')

    def test_slug_duplicado_e_recusado_no_cadastro_e_na_edicao(self):
        primeira = self.criar_academia()
        resposta = self.client.post(
            reverse("dono_academia_criar"),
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
        resposta = self.client.get(reverse("dono_dashboard"))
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
            reverse("dono_academia_criar"),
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
            reverse("dono_academia_modulo",
                    args=[self.academia.pk, "pix_manual"]),
            {"ativo": "0"})
        self.academia.refresh_from_db()
        outra.refresh_from_db()
        self.assertFalse(self.academia.modulo_ativo("pix_manual"))
        self.assertTrue(outra.modulo_ativo("pix_manual"))
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="modulo_desativado").exists())

    def test_modulo_desconhecido_403(self):
        resposta = self.client.post(
            reverse("dono_academia_modulo",
                    args=[self.academia.pk, "modulo_inventado"]),
            {"ativo": "1"})
        self.assertEqual(resposta.status_code, 403)
        self.assertEqual(ModuloAcademia.objects.count(), 0)

    def _status(self, acao, motivo=""):
        return self.client.post(
            reverse("dono_academia_status",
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
            "dono_academia_convite",
            args=[self.academia.pk, "reenviar"]))
        antigo.refresh_from_db()
        self.assertEqual(antigo.status, ConviteAcademia.Status.REVOGADO)
        novo = ConviteAcademia.objects.filter(
            academia=self.academia,
            status=ConviteAcademia.Status.PENDENTE).get()
        self.assertNotEqual(novo.token_hash, antigo.token_hash)
        self.client.post(reverse(
            "dono_academia_convite",
            args=[self.academia.pk, "cancelar"]))
        novo.refresh_from_db()
        self.assertEqual(novo.status, ConviteAcademia.Status.REVOGADO)
        self.assertFalse(ConviteAcademia.objects.filter(
            academia=self.academia,
            status=ConviteAcademia.Status.PENDENTE).exists())


class ModalFechaNoSucessoTests(AreaDoDonoBase):
    def setUp(self):
        self.entrar_como_dono()
        self.academia = self.criar_academia()

    def assert_volta_sem_modal(self, resposta):
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, reverse("dono_dashboard"))

    def test_sucessos_nao_reabrem_modal(self):
        resposta = self.client.post(
            reverse("dono_academia_criar"),
            dict(DADOS, nome="Academia Sul",
                 email_responsavel="sul@exemplo.com"))
        self.assert_volta_sem_modal(resposta)
        self.assert_volta_sem_modal(self.editar(
            self.academia, {"nome": "Academia Norte Prime"}))
        self.academia.refresh_from_db()
        self.assert_volta_sem_modal(self.editar(
            self.academia, config={"cobranca": "separada"}))
        self.assert_volta_sem_modal(self.client.post(
            reverse("dono_academia_modulo",
                    args=[self.academia.pk, "pix_manual"]),
            {"ativo": "0"}))
        self.assert_volta_sem_modal(self.client.post(
            reverse("dono_academia_convite",
                    args=[self.academia.pk, "reenviar"])))
        self.assert_volta_sem_modal(self.client.post(
            reverse("dono_academia_status", args=[self.academia.pk]),
            {"acao": "ativar", "motivo": ""}))
        self.assert_volta_sem_modal(self.client.post(
            reverse("dono_academia_implantacao",
                    args=[self.academia.pk, "dados"])))
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertContains(resposta, 'data-abrir=""')
        self.assertContains(resposta, "Implantação de Academia Norte Prime")

    def test_erro_cadastro_reabre_com_valores_sem_duplicar(self):
        resposta = self.client.post(
            reverse("dono_academia_criar"),
            dict(DADOS, nome="Academia Digitada", documento="123",
                 plano_saas="Premium"))
        self.assertEqual(
            resposta.url, f"{reverse('dono_dashboard')}?novo=1")
        self.assertEqual(Academia.objects.count(), 1)
        pagina = self.client.get(resposta.url)
        self.assertContains(pagina, 'data-novo="1"')
        self.assertContains(pagina, 'value="Academia Digitada"')
        self.assertContains(pagina, 'value="123"')
        self.assertContains(
            pagina, '<option value="Premium" selected>Premium</option>',
            html=True)

    def test_erro_edicao_e_config_reabrem_aba_com_valores(self):
        resposta = self.editar(
            self.academia,
            {"nome": "Nome Digitado", "documento": "123"})
        self.assertEqual(
            resposta.url,
            f"{reverse('dono_dashboard')}?abrir={self.academia.pk}"
            "&aba=dados")
        pagina = self.client.get(resposta.url)
        self.assertContains(pagina, 'value="Nome Digitado"')
        self.assertContains(pagina, 'value="123"')
        self.academia.refresh_from_db()
        self.assertEqual(self.academia.nome, "Academia Norte")

        resposta = self.editar(
            self.academia,
            config={"vencimento": "dia_fixo",
                    "vencimento_dia_fixo": "",
                    "cobranca": "separada"})
        self.assertTrue(resposta.url.endswith("&aba=configuracao"))
        pagina = self.client.get(resposta.url)
        self.assertContains(
            pagina, '<option value="separada" selected>Separada</option>',
            html=True)
        self.academia.refresh_from_db()
        self.assertEqual(
            self.academia.configuracao_efetiva()["cobranca"],
            "consolidada")

    def test_erros_modulo_status_e_convite_reabrem_aba(self):
        resposta = self.client.post(
            reverse("dono_academia_modulo",
                    args=[self.academia.pk, "baixa_manual"]),
            {"ativo": "talvez"})
        self.assertTrue(resposta.url.endswith("&aba=modulos"))

        resposta = self.client.post(
            reverse("dono_academia_status", args=[self.academia.pk]),
            {"acao": "suspender", "motivo": ""})
        self.assertTrue(resposta.url.endswith("&aba=status"))
        pagina = self.client.get(resposta.url)
        self.assertContains(pagina, 'data-erro-acao="suspender"')

        self.client.post(
            reverse("dono_academia_convite",
                    args=[self.academia.pk, "cancelar"]))
        resposta = self.client.post(
            reverse("dono_academia_convite",
                    args=[self.academia.pk, "cancelar"]))
        self.assertTrue(resposta.url.endswith("&aba=convite"))

    def test_trial_plano_e_status_conforme_previa(self):
        pagina = self.client.get(reverse("dono_dashboard"))
        self.assertContains(pagina, 'value="Trial · 14 dias" readonly')
        for plano in ("Essencial", "Profissional", "Premium"):
            self.assertContains(pagina, f'<option value="{plano}"')
        self.assertContains(
            pagina,
            '<option value="Profissional" selected>Profissional</option>',
            html=True)
        self.assertContains(pagina, "Converter para ativa")
        self.assertContains(pagina, "Suspender")
        self.assertContains(pagina, "Cancelar")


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
        resposta = self.client.get(reverse("dono_dashboard"))
        conteudo = resposta.content.decode()
        self.assertIn("Mostrando 3 de 4", conteudo)
        self.assertIn("modal-todas", conteudo)
        self.assertIn("Academia Leste", conteudo)

    def test_filtros_busca_status_plano_e_modulo(self):
        resposta = self.client.get(
            reverse("dono_dashboard"), {"q": "studio"})
        self.assertContains(resposta, "Mostrando 1 de 1")
        resposta = self.client.get(
            reverse("dono_dashboard"), {"plano": "Essencial"})
        self.assertContains(resposta, "Mostrando 1 de 1")
        self.client.post(
            reverse("dono_academia_modulo",
                    args=[self.sul.pk, "pix_manual"]),
            {"ativo": "0"})
        resposta = self.client.get(
            reverse("dono_dashboard"), {"modulo": "pix_manual"})
        self.assertContains(resposta, "Mostrando 3 de 3")
        resposta = self.client.get(
            reverse("dono_dashboard"), {"status": "ativa"})
        self.assertContains(resposta, "Nenhuma academia encontrada")

    def test_csv_respeita_filtro_e_audita(self):
        resposta = self.client.post(
            reverse("dono_academias_csv"), {"plano": "Premium"})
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
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertContains(resposta, "Trial vencendo: Academia Norte")
        self.assertContains(resposta, "Convite expirando: Academia Sul")
        self.assertContains(resposta, "Academia suspensa: Studio Centro")
        # Checklist: modulos definidos (Pix manual) = 1/5; convite
        # criado mas envio pendente nao conta como enviado.
        self.assertContains(resposta, "1/5")
        self.client.post(reverse(
            "dono_academia_implantacao",
            args=[self.norte.pk, "dados"]))
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertContains(resposta, "2/5")

    def test_auditoria_filtravel_por_academia_e_categoria(self):
        resposta = self.client.get(
            reverse("dono_dashboard"),
            {"aud_academia": self.sul.pk, "aud_categoria": "cadastro"})
        self.assertContains(resposta, "cadastrou a academia")
        self.assertContains(resposta, "Academia Sul")
        resposta = self.client.get(
            reverse("dono_dashboard"), {"aud_categoria": "status"})
        self.assertContains(resposta, "Nenhum registro para esses filtros")


def _linha_usuario(usuario):
    return {
        "id": usuario.pk, "username": usuario.username,
        "password": usuario.password, "email": usuario.email,
        "is_active": usuario.is_active,
        "is_superuser": usuario.is_superuser,
        "is_staff": usuario.is_staff,
    }


class SeparacaoPapeisTests(AreaDoDonoBase):
    """Dono da plataforma != admin da academia, nos dois sentidos."""

    def setUp(self):
        cache.clear()

    def _buscar(self, usuario):
        return patch.object(
            autenticacao, "buscar_usuario",
            return_value=_linha_usuario(usuario) if usuario else {})

    def test_login_dono_allowlist_sem_superusuario_entra(self):
        self.assertFalse(self.dono.is_superuser)
        self.assertFalse(self.dono.is_staff)
        with self._buscar(self.dono):
            resposta = self.client.post(reverse("dono_login"), {
                "username": "jonathan-dono",
                "password": "segredo-teste-1"})
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/dono/")
        self.assertEqual(self.client.session["papel"],
                         autenticacao.PAPEL_DONO_PLATAFORMA)
        # Sem 2FA ativo, o dashboard cai na ativacao (M04).
        painel = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(painel.status_code, 302)
        self.assertEqual(painel.url, reverse("dono_dois_fatores"))

    def test_login_dono_recusa_superusuario_fora_da_allowlist(self):
        with self._buscar(self.admin_academia):
            resposta = self.client.post(reverse("dono_login"), {
                "username": "admin-academia",
                "password": "segredo-teste-1"})
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, autenticacao.LOGIN_ERRO_GENERICO)
        self.assertNotIn("papel", self.client.session)

    def test_login_dono_senha_errada_e_inexistente_mesma_mensagem(self):
        with self._buscar(self.dono):
            r1 = self.client.post(reverse("dono_login"), {
                "username": "jonathan-dono", "password": "errada"})
        cache.clear()
        with self._buscar(None):
            r2 = self.client.post(reverse("dono_login"), {
                "username": "ninguem", "password": "errada"})
        self.assertContains(r1, autenticacao.LOGIN_ERRO_GENERICO)
        self.assertContains(r2, autenticacao.LOGIN_ERRO_GENERICO)

    def test_login_dono_conta_inativa_recusada(self):
        inativo = get_user_model().objects.create_user(
            "dono-inativo", password="segredo-teste-1", is_active=False)
        with override_settings(
                PLATFORM_OWNER_USERNAMES=("dono-inativo",)), \
                self._buscar(inativo):
            resposta = self.client.post(reverse("dono_login"), {
                "username": "dono-inativo",
                "password": "segredo-teste-1"})
        self.assertContains(resposta, autenticacao.LOGIN_ERRO_GENERICO)
        self.assertNotIn("papel", self.client.session)

    @override_settings(PLATFORM_OWNER_USERNAMES=())
    def test_allowlist_vazia_ninguem_entra_e_tela_avisa(self):
        resposta = self.client.get(reverse("dono_login"))
        self.assertContains(resposta, "Nenhum dono configurado")
        with self._buscar(self.dono):
            resposta = self.client.post(reverse("dono_login"), {
                "username": "jonathan-dono",
                "password": "segredo-teste-1"})
        self.assertContains(resposta, autenticacao.LOGIN_ERRO_GENERICO)
        # Nem sessao forjada com papel de dono passa sem allowlist.
        sessao(self.client, self.dono,
               autenticacao.PAPEL_DONO_PLATAFORMA)
        self.assertEqual(
            self.client.get(reverse("dono_dashboard")).status_code, 403)

    def test_sessao_academia_nao_abre_dono_nem_acoes(self):
        for usuario, papel in ((self.admin_academia, "admin"),
                               (self.instrutor, "instrutor"),
                               (self.aluno, "aluno")):
            sessao(self.client, usuario, papel)
            self.assertEqual(
                self.client.get(reverse("dono_dashboard")).status_code,
                403)
            self.assertEqual(self.client.post(
                reverse("dono_academia_criar"), DADOS).status_code, 403)
        self.assertEqual(Academia.objects.count(), 0)

    def test_sessao_dono_nao_abre_areas_da_academia(self):
        self.entrar_como_dono()
        for url in ("/dashboard/", "/perfil/1/", "/dashboard/pagamentos/1/",
                    "/dashboard_instrutor/1/", "/notificacoes/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_plataforma_nao_existe_mais(self):
        self.assertEqual(self.client.get("/plataforma/").status_code, 404)
        self.entrar_como_dono()
        self.assertEqual(self.client.get("/plataforma/").status_code, 404)
        sessao(self.client, self.admin_academia, "admin")
        self.assertEqual(self.client.get("/plataforma/").status_code, 404)

    def test_dashboard_admin_sem_atalho_area_do_dono(self):
        from pathlib import Path

        from django.conf import settings as dj_settings
        template = (Path(dj_settings.BASE_DIR) / "templates" / "aluno"
                    / "dashboard.html").read_text(encoding="utf-8")
        self.assertNotIn("Área do dono", template)
        self.assertNotIn("dono_dashboard", template)
        self.assertNotIn("/dono/", template)

    def test_logout_dono_encerra_sessao(self):
        self.entrar_como_dono()
        resposta = self.client.post(reverse("dono_logout"))
        # Sessao encerrada ja; fechamento animado de 10s pulavel
        # leva ao login do dono.
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(
            resposta, 'content="10;url=/dono/login/"')
        self.assertNotIn("papel", self.client.session)
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(resposta.url, "/dono/login/")

    def test_login_dono_faz_flush_da_sessao_academia(self):
        sessao(self.client, self.admin_academia, "admin")
        with self._buscar(self.dono):
            self.client.post(reverse("dono_login"), {
                "username": "jonathan-dono",
                "password": "segredo-teste-1"})
        self.assertEqual(self.client.session["papel"],
                         autenticacao.PAPEL_DONO_PLATAFORMA)
        self.assertEqual(self.client.session["username"], "jonathan-dono")

    def test_conta_dono_nao_entra_pelo_login_academia(self):
        from aluno import views
        from aluno.tests import FakeSupabase

        linha = _linha_usuario(self.dono)
        fake = FakeSupabase({"auth_user": [linha]})
        with patch.object(base, "supabase", fake):
            resposta = self.client.post("/", {
                "username": "jonathan-dono",
                "password": "segredo-teste-1"})
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, views.LOGIN_ERRO_GENERICO)
        self.assertNotIn("papel", self.client.session)

    def test_cadastro_publico_nao_cria_username_do_dono(self):
        resposta = self.client.post(reverse("register"), {
            "username": "jonathan-dono", "email": "x@exemplo.com",
            "password1": "segredo-teste-1",
            "password2": "segredo-teste-1"})
        # B02: cadastro publico fechado para todo mundo, inclusive
        # username do dono; nenhuma conta nasce nele.
        self.assertEqual(resposta.status_code, 410)
        self.assertContains(resposta, "Acesso por convite",
                            status_code=410)

    def test_auditoria_registra_ator_dono(self):
        self.entrar_como_dono()
        self.criar_academia()
        registro = AuditoriaPlataforma.objects.filter(
            acao="academia_criada").get()
        self.assertEqual(registro.ator_id, self.dono.pk)
        self.assertEqual(registro.ator_rotulo, "jonathan-dono")


class CriarDonoComandoTests(AreaDoDonoBase):
    def _rodar(self, senha="Senha-Forte-Dono-2026!", existente=None):
        criados = []
        with patch.object(autenticacao, "buscar_usuario",
                          return_value=existente or {}), \
                patch.object(autenticacao, "criar_usuario",
                             side_effect=lambda dados: criados.append(dados)), \
                patch("aluno.management.commands.criar_dono_plataforma"
                      ".getpass.getpass", side_effect=[senha, senha]):
            call_command("criar_dono_plataforma",
                         username="novo-dono", email="dono@exemplo.com")
        return criados

    def test_cria_nao_superusuario_e_nao_vaza_senha(self):
        import io
        from contextlib import redirect_stdout

        saida = io.StringIO()
        with redirect_stdout(saida):
            criados = self._rodar()
        self.assertEqual(len(criados), 1)
        dados = criados[0]
        self.assertFalse(dados["is_superuser"])
        self.assertFalse(dados["is_staff"])
        self.assertTrue(dados["is_active"])
        self.assertNotIn("Senha-Forte-Dono-2026!", dados["password"])
        self.assertNotIn("Senha-Forte-Dono-2026!", saida.getvalue())
        self.assertNotIn(dados["password"], saida.getvalue())
        self.assertIn("ERP_PLATFORM_OWNER_USERNAMES", saida.getvalue())

    def test_recusa_username_existente(self):
        with self.assertRaises(CommandError):
            self._rodar(existente={"id": 1, "username": "novo-dono"})

    def test_recusa_senha_fraca(self):
        with self.assertRaises(CommandError):
            self._rodar(senha="12345678")
