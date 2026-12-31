"""Vencimento por aluno: padrao da academia + dia proprio.

Regra de Jonathan (2026-12-30): padrao no painel do dono
(aniversario da matricula ou dia fixo), campo junto do plano
no cadastro/edicao do admin pre-preenchido com o padrao, dia
proprio manda na cobranca e dia igual a hoje cobra hoje.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from aluno.dominios.academia import servicos as academia_servicos
from aluno.dominios.core.servicos import ContextoOperacao, ErroDominio
from aluno.dominios.pagamentos import servicos_metodos
from aluno.dominios.pagamentos.vencimento import (
    dia_efetivo, dia_padrao, inicio_assinatura_iso,
    proximo_vencimento)
from aluno.management.commands.preparar_migrations_fase1 import (
    MIGRATIONS_ALUNO, TABELAS_PLATAFORMA, classificar)
from aluno.models_plataforma import (
    Academia, AssinaturaAluno, ConfiguracaoAcademia,
    GatewayAcademia)


class ResolverTests(SimpleTestCase):
    def test_dia_fixo_da_academia_e_padrao(self):
        config = {"vencimento": "dia_fixo",
                  "vencimento_dia_fixo": 5}
        self.assertEqual(dia_padrao(config), 5)
        self.assertEqual(dia_efetivo({}, config), 5)
        self.assertEqual(
            dia_efetivo({"dia_vencimento": 20}, config), 20)

    def test_aniversario_matricula(self):
        config = {"vencimento": "aniversario_matricula"}
        self.assertEqual(
            dia_efetivo({"data_cadastro": "2026-03-17"}, config),
            17)
        self.assertEqual(
            dia_padrao(config, hoje=date(2026, 12, 30),
                       matricula_hoje=True), 30)
        # Legado sem data conhecida: dia historico, nao inventa.
        self.assertEqual(dia_efetivo({}, config), 10)

    def test_dia_invalido_cai_no_padrao(self):
        config = {"vencimento": "dia_fixo",
                  "vencimento_dia_fixo": 5}
        for bruto in (0, 32, "x", None, ""):
            self.assertEqual(
                dia_efetivo({"dia_vencimento": bruto}, config), 5)

    def test_proximo_vencimento_hoje_e_mes_curto(self):
        hoje = date(2026, 12, 30)
        self.assertEqual(proximo_vencimento(30, hoje=hoje), hoje)
        self.assertEqual(
            proximo_vencimento(30, hoje=hoje, incluir_hoje=False),
            date(2027, 1, 30))
        self.assertEqual(
            proximo_vencimento(31, hoje=date(2027, 2, 10)),
            date(2027, 2, 28))
        self.assertEqual(
            proximo_vencimento(5, hoje=hoje), date(2027, 1, 5))


    def test_inicio_assinatura_nunca_no_passado(self):
        fuso = timezone.get_current_timezone()
        tarde = datetime(2026, 12, 30, 13, 48, tzinfo=fuso)
        inicio = datetime.fromisoformat(inicio_assinatura_iso(
            date(2026, 12, 30), agora=tarde))
        self.assertGreater(inicio, tarde)
        self.assertEqual(inicio.date(), date(2026, 12, 30))
        # Vencimento futuro: meio-dia do dia, como antes.
        futuro = datetime.fromisoformat(inicio_assinatura_iso(
            date(2027, 1, 5), agora=tarde))
        self.assertEqual(
            (futuro.date(), futuro.hour), (date(2027, 1, 5), 12))
        # Perto da meia-noite: minutos depois, ainda futuro.
        noite = datetime(2026, 12, 30, 23, 55, tzinfo=fuso)
        inicio = datetime.fromisoformat(inicio_assinatura_iso(
            date(2026, 12, 30), agora=noite))
        self.assertGreater(inicio, noite)


class Ritual0023Tests(SimpleTestCase):
    def _estado(self, registradas, colunas_aluno):
        tabelas = (set(TABELAS_PLATAFORMA)
                   - {"plataforma_acesso_academia",
                      "plataforma_registro_acesso"}) | {
            "aluno", "instrutor", "treino", "exercicio",
            "avaliacao_fisica", "planos", "pagamentos",
            "auth_user", "aulas_experimentais", "notificacoes",
            "auth_group", "auth_group_permissions",
            "auth_permission", "auth_user_groups",
            "auth_user_user_permissions", "django_admin_log",
            "django_content_type", "django_session"}
        colunas = {
            "django_content_type": {"app_label": 100,
                                    "model": 100},
            "auth_user": {"username": 150, "email": 254,
                          "first_name": 150, "last_name": 150},
            "auth_permission": {"name": 255},
            "auth_group": {"name": 150},
            "aluno": colunas_aluno,
        }
        internas = {("auth", "0001"), ("contenttypes", "0001")}
        registros = {("aluno", n) for n in registradas} | internas
        return classificar(registros, tabelas, colunas, internas)

    def test_pronto_0023_sobre_base_ate_0022(self):
        cenario, motivos = self._estado(
            MIGRATIONS_ALUNO[:22], {"cod_aluno": None})
        self.assertEqual((cenario, motivos), ("pronto_0023", []))

    def test_coluna_sem_registro_para(self):
        cenario, _motivos = self._estado(
            MIGRATIONS_ALUNO[:22],
            {"cod_aluno": None, "dia_vencimento": None})
        self.assertEqual(cenario, "parar")


class CobrancaDiaAlunoTests(TestCase):
    def setUp(self):
        self.academia = Academia.objects.create(
            nome="Academia Teste", slug="academia-venc",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)
        ConfiguracaoAcademia.objects.create(
            academia=self.academia, vencimento="dia_fixo",
            vencimento_dia_fixo=5)
        from aluno.dominios.plataforma.dois_fatores import (
            cifrar_segredo)
        GatewayAcademia.objects.create(
            academia=self.academia,
            access_token_cifrado=cifrar_segredo("token-academia"),
            public_key="APP_USR-public",
            pix_manual=True, pix_automatico=True,
            cartao_recorrente=True, boleto_hibrido=True,
            cartao_parcelado=True, baixa_manual=True,
            pix_automatico_psp_url="https://psp.teste",
            pix_automatico_chave="academia@teste.com",
            pix_automatico_token_cifrado=cifrar_segredo("token-psp"))
        self.contexto = ContextoOperacao(
            academia=self.academia, notificar=lambda *a, **k: 1)
        aluno = {"nome": "Ana", "sobrenome": "Souza",
                 "email": "ana@teste.com", "cpf": "52998224725",
                 "dia_vencimento": timezone.localdate().day}
        plano = {"Cod_plano": 1, "valor_mensalidade": "149.90"}
        for alvo, retorno in (
                ("_linha", aluno),):
            patcher = mock.patch.object(
                servicos_metodos.base, alvo, return_value=retorno)
            patcher.start(); self.addCleanup(patcher.stop)
        patcher = mock.patch.object(
            servicos_metodos, "plano_atual_do_aluno",
            return_value=plano)
        patcher.start(); self.addCleanup(patcher.stop)

    def test_cartao_recorrente_dia_do_aluno_cobra_hoje(self):
        from aluno.tests_modalidades_pagamento import (
            TransporteFake)
        transporte = TransporteFake(
            {"last_four_digits": "4242",
             "payment_method": {"id": "visa"}},
            {"id": "pre-1", "status": "authorized"})
        # Cliente mandando outro dia nao muda: manda o cadastro.
        resultado = servicos_metodos.autorizar_cartao_recorrente(
            self.contexto, 7,
            {"card_token_id": "tok-1", "dia_vencimento": 5},
            transporte=transporte)
        assinatura = AssinaturaAluno.objects.get(
            pk=resultado.dados["assinatura_id"])
        self.assertEqual(assinatura.dia_vencimento,
                         timezone.localdate().day)
        self.assertEqual(assinatura.proxima_cobranca,
                         timezone.localdate())
        corpo = transporte.chamadas[1][2]
        inicio = datetime.fromisoformat(
            corpo["auto_recurring"]["start_date"])
        # Nunca no passado: o provedor recusa start_date
        # passado quando o vencimento e hoje a tarde.
        self.assertGreater(
            inicio, timezone.now() - timedelta(minutes=1))
        self.assertIn(inicio.date(), (
            timezone.localdate(),
            timezone.localdate() + timedelta(days=1)))

    def test_boleto_vence_no_dia_do_aluno(self):
        from aluno.tests_modalidades_pagamento import (
            TransporteFake)
        transporte = TransporteFake(
            {"id": "bol-1", "status": "pending",
             "external_resource_url": "https://mp/boleto",
             "barcode": {"content": "123"}},
            {"id": "pix-1", "status": "pending",
             "point_of_interaction": {"transaction_data": {
                 "qr_code": "qr", "ticket_url": "https://mp/pix"}}})
        resultado = servicos_metodos.emitir_boleto_hibrido(
            self.contexto, 7,
            {"cep": "90000000", "rua": "Rua A", "numero": "1",
             "bairro": "Centro", "cidade": "Porto Alegre",
             "uf": "RS"}, transporte=transporte)
        self.assertEqual(resultado.dados["vencimento"],
                         timezone.localdate().isoformat())

    def test_atualizar_dia_assinatura_pix_recalcula(self):
        assinatura = AssinaturaAluno.objects.create(
            academia=self.academia, cod_aluno=7,
            metodo="pix_automatico", status="ativa",
            valor=Decimal("149.90"), dia_vencimento=5,
            referencia_externa="ref-pix-1",
            proxima_cobranca=date(2027, 1, 5))
        servicos_metodos.atualizar_dia_assinaturas(
            self.academia.pk, 7, timezone.localdate().day)
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.proxima_cobranca,
                         timezone.localdate())


class EditarAlunoDiaTests(SimpleTestCase):
    def test_dia_invalido_recusa_nomeando_campo(self):
        with self.assertRaises(ErroDominio) as ctx:
            academia_servicos._dia_vencimento_post(
                {"dia_vencimento": "32"})
        self.assertIn("dia de vencimento", ctx.exception.mensagem)

    def test_vazio_e_padrao_e_ausente_mantem(self):
        self.assertEqual(
            academia_servicos._dia_vencimento_post(
                {"dia_vencimento": ""}), (True, None))
        self.assertEqual(
            academia_servicos._dia_vencimento_post({}),
            (False, None))
