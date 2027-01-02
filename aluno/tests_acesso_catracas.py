"""Acesso/catraca: decisao, conector, telas e ritual 0025."""

import json
from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.test import (
    RequestFactory, SimpleTestCase, TransactionTestCase)
from django.utils import timezone

from aluno.dominios.acesso import servicos, views
from aluno.management.commands.preparar_migrations_fase1 import (
    MIGRATIONS_ALUNO, TABELAS_PLATAFORMA)
from aluno.models_espelho import (
    AlunoEspelho, AulaExperimentalEspelho, InstrutorEspelho,
    PlanoEspelho)
from aluno.models_plataforma import (
    Academia, AcessoAcademia, CobrancaAluno, RegistroAcesso)


class AcessoCatracasTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with connection.schema_editor() as editor:
            for modelo in (InstrutorEspelho, PlanoEspelho,
                           AlunoEspelho, AulaExperimentalEspelho):
                editor.create_model(modelo)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as editor:
            for modelo in (AulaExperimentalEspelho, AlunoEspelho,
                           PlanoEspelho, InstrutorEspelho):
                editor.delete_model(modelo)
        super().tearDownClass()

    def tearDown(self):
        with connection.cursor() as cursor:
            for tabela in ("aulas_experimentais", "aluno",
                           "instrutor", "planos"):
                cursor.execute(f"DELETE FROM {tabela}")
        super().tearDown()

    def setUp(self):
        self.academia = Academia.objects.create(
            nome="Academia Acesso", slug="academia-acesso",
            email_responsavel="dono@acesso.com",
            status=Academia.Status.ATIVA)
        self.outra = Academia.objects.create(
            nome="Outra", slug="outra-acesso",
            email_responsavel="dono@outra.com",
            status=Academia.Status.ATIVA)
        self.admin = get_user_model().objects.create_user(
            username="adminacesso", password="x")
        instrutor = InstrutorEspelho.objects.create(
            nome="Igor", sobrenome="Lima", num_confef="1",
            telefone="51", funcao="Musculação",
            email="igor@acesso.com", status=True,
            academia_id=self.academia.pk)
        plano = PlanoEspelho.objects.create(
            slug="plano-acesso", nome="Mensal", duracao_meses=1,
            valor_mensal=100, academia_id=self.academia.pk)
        self.aluno = AlunoEspelho.objects.create(
            nome="Maria", sobrenome="Silva",
            documento="12345678901", email="maria@acesso.com",
            telefone="51", cod_instrutor_id=instrutor.cod_instrutor,
            cod_plano_id=plano.pk, status="true",
            academia_id=self.academia.pk)
        self.inativo = AlunoEspelho.objects.create(
            nome="João", sobrenome="Paz", documento="10987654321",
            email="joao@acesso.com", telefone="51",
            cod_instrutor_id=instrutor.cod_instrutor,
            cod_plano_id=plano.pk, status="false",
            academia_id=self.academia.pk)
        self.chave = servicos.salvar_configuracao(
            self.academia,
            {"ativo": True, "modo": "rele", "rele_pulso_ms": "500",
             "rele_canal": "1", "bloquear_inadimplente": True,
             "carencia_dias": "5", "permitir_experimental": True,
             "anti_passback": False, "offline": "ultima_lista"},
            self.admin)
        self.config = AcessoAcademia.objects.get(
            academia=self.academia)

    def _cobranca_vencida(self, dias):
        return CobrancaAluno.objects.create(
            academia=self.academia, cod_aluno=self.aluno.cod_aluno,
            metodo="boleto_hibrido", valor=100,
            vencimento=timezone.localdate() - timedelta(days=dias),
            status="pendente",
            referencia_externa=f"acesso-{dias}-{self.aluno.pk}")

    def test_aluno_em_dia_libera_e_registra(self):
        resultado = servicos.decidir(
            self.config, str(self.aluno.cod_aluno))
        self.assertTrue(resultado["liberado"])
        self.assertEqual(resultado["nome"], "Maria Silva")
        registro = RegistroAcesso.objects.get()
        self.assertTrue(registro.liberado)
        self.assertEqual(registro.papel, "aluno")

    def test_documento_e_email_identificam(self):
        self.assertTrue(servicos.decidir(
            self.config, "12345678901")["liberado"])
        self.assertTrue(servicos.decidir(
            self.config, "MARIA@acesso.com")["liberado"])

    def test_desconhecido_e_outra_academia_bloqueiam(self):
        self.assertFalse(servicos.decidir(
            self.config, "ninguem@acesso.com")["liberado"])
        config_outra = AcessoAcademia.objects.create(
            academia=self.outra, ativo=True, modo="rede")
        self.assertFalse(servicos.decidir(
            config_outra, "maria@acesso.com")["liberado"])

    def test_inativo_bloqueia_mas_saida_libera(self):
        self.assertFalse(servicos.decidir(
            self.config, str(self.inativo.cod_aluno))["liberado"])
        self.assertTrue(servicos.decidir(
            self.config, str(self.inativo.cod_aluno),
            direcao="saida")["liberado"])

    def test_carencia_libera_e_depois_bloqueia(self):
        self._cobranca_vencida(3)
        resultado = servicos.decidir(
            self.config, str(self.aluno.cod_aluno))
        self.assertTrue(resultado["liberado"])
        self.assertIn("carência", resultado["motivo"])
        CobrancaAluno.objects.all().delete()
        self._cobranca_vencida(12)
        resultado = servicos.decidir(
            self.config, str(self.aluno.cod_aluno))
        self.assertFalse(resultado["liberado"])
        self.assertIn("12 dia", resultado["motivo"])

    def test_experimental_de_hoje(self):
        AulaExperimentalEspelho.objects.create(
            nome="Visitante", email="visita@acesso.com",
            cod_instrutor=1, data_aula=timezone.localdate(),
            hora_aula="10:00", status="agendada",
            criado_em=timezone.now(), academia_id=self.academia.pk)
        resultado = servicos.decidir(
            self.config, "visita@acesso.com")
        self.assertTrue(resultado["liberado"])
        self.assertEqual(resultado["papel"], "experimental")

    def test_anti_passback(self):
        self.config.anti_passback = True
        self.config.save()
        self.assertTrue(servicos.decidir(
            self.config, str(self.aluno.cod_aluno))["liberado"])
        self.assertFalse(servicos.decidir(
            self.config, str(self.aluno.cod_aluno))["liberado"])
        self.assertTrue(servicos.decidir(
            self.config, str(self.aluno.cod_aluno),
            direcao="saida")["liberado"])
        self.assertTrue(servicos.decidir(
            self.config, str(self.aluno.cod_aluno))["liberado"])

    def test_chave_so_hash_e_api_decide(self):
        self.assertTrue(self.chave.startswith("wg_"))
        self.assertNotIn(self.chave, self.config.chave_conector_hash)
        fabrica = RequestFactory()
        pedido = fabrica.post(
            "/api/acesso/v1/decidir/",
            data=json.dumps(
                {"identificador": str(self.aluno.cod_aluno)}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {self.chave}")
        resposta = views.api_decidir(pedido)
        self.assertEqual(resposta.status_code, 200)
        dados = json.loads(resposta.content)
        self.assertTrue(dados["liberado"])
        self.assertEqual(dados["rele_pulso_ms"], 500)
        pedido = fabrica.post(
            "/api/acesso/v1/decidir/",
            data=json.dumps({"identificador": "1"}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer chave-errada")
        self.assertEqual(views.api_decidir(pedido).status_code, 401)

    def test_api_sem_sessao_pelo_middleware_completo(self):
        # Caminho real do conector/simulador: sem sessao de
        # navegador, atravessando o SimpleUserMiddleware.
        # Chamar a view direto nao prova isto: sem a isencao
        # de /api/acesso/, a resposta era redirect de login
        # (HTML), nao o JSON da decisao.
        cab = {"HTTP_AUTHORIZATION": f"Bearer {self.chave}"}
        resposta = self.client.post(
            "/api/acesso/v1/decidir/",
            data=json.dumps({
                "identificador": str(self.aluno.cod_aluno),
                "metodo": "camera_recepcao"}),
            content_type="application/json", **cab)
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.json()["liberado"])
        registro = RegistroAcesso.objects.get()
        self.assertEqual(registro.metodo, "camera_recepcao")

        resposta = self.client.get(
            "/api/acesso/v1/sincronizar/", **cab)
        self.assertEqual(resposta.status_code, 200)
        nomes = [p["nome"] for p in resposta.json()["pessoas"]]
        self.assertIn("Maria Silva", nomes)

        resposta = self.client.post(
            "/api/acesso/v1/eventos/",
            data=json.dumps({
                "identificador": str(self.aluno.cod_aluno),
                "liberado": True, "motivo": "Sistema atual"}),
            content_type="application/json", **cab)
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.json()["registrado"])

    def test_api_chave_errada_401_json_sem_redirect(self):
        cab = {"HTTP_AUTHORIZATION": "Bearer <redacted>"}
        for metodo, url in (
                ("post", "/api/acesso/v1/decidir/"),
                ("get", "/api/acesso/v1/sincronizar/"),
                ("post", "/api/acesso/v1/eventos/")):
            with self.subTest(url=url):
                if metodo == "post":
                    resposta = self.client.post(
                        url, data="{}",
                        content_type="application/json", **cab)
                else:
                    resposta = self.client.get(url, **cab)
                self.assertEqual(resposta.status_code, 401)
                self.assertFalse(resposta.json()["liberado"])
        # Sem chave nenhuma tambem e 401 JSON, nao login.
        resposta = self.client.post(
            "/api/acesso/v1/decidir/", data="{}",
            content_type="application/json")
        self.assertEqual(resposta.status_code, 401)
        self.assertFalse(resposta.json()["liberado"])

    def test_sincronizar_lista_sem_inadimplente(self):
        self._cobranca_vencida(12)
        lista = servicos.lista_autorizados(self.config)
        nomes = [p["nome"] for p in lista["pessoas"]]
        self.assertNotIn("Maria Silva", nomes)
        self.assertIn("Igor Lima", nomes)
        self.assertEqual(lista["offline"], "ultima_lista")

    def test_eventos_do_sistema_atual_registram(self):
        fabrica = RequestFactory()
        pedido = fabrica.post(
            "/api/acesso/v1/eventos/",
            data=json.dumps({
                "identificador": str(self.aluno.cod_aluno),
                "liberado": True, "motivo": "Sistema atual"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {self.chave}")
        self.assertEqual(views.api_eventos(pedido).status_code, 200)
        registro = RegistroAcesso.objects.get()
        self.assertEqual(registro.origem, "sistema_atual")
        self.assertTrue(registro.liberado)

    def test_tela_admin_salva_e_simula(self):
        fabrica = RequestFactory()

        def pedido(dados):
            req = fabrica.post("/acesso/", dados)
            req.session = SessionStore()
            req.session["papel"] = "admin"
            req.session["user_id"] = self.admin.pk
            req.session["academia_id"] = self.academia.pk
            req.academia_obj = self.academia
            req._messages = FallbackStorage(req)
            return req

        resposta = views.acesso_admin(pedido({
            "acao": "salvar", "ativo": "on", "modo": "rede",
            "catraca_host": "192.168.0.50", "catraca_porta": "80",
            "rele_pulso_ms": "500", "rele_canal": "1",
            "bloquear_inadimplente": "on", "carencia_dias": "5",
            "permitir_experimental": "on",
            "offline": "ultima_lista"}))
        self.assertEqual(resposta.status_code, 302)
        self.config.refresh_from_db()
        self.assertEqual(self.config.modo, "rede")
        self.assertEqual(self.config.catraca_host, "192.168.0.50")
        resposta = views.acesso_admin(pedido({
            "acao": "simular",
            "identificador": str(self.aluno.cod_aluno),
            "direcao": "entrada"}))
        self.assertContains(resposta, "Liberado")
        self.assertContains(resposta, "Maria Silva")

    def test_instrutor_nao_entra_na_tela(self):
        fabrica = RequestFactory()
        req = fabrica.get("/acesso/")
        req.session = SessionStore()
        req.session["papel"] = "instrutor"
        req.academia_obj = self.academia
        req._messages = FallbackStorage(req)
        self.assertEqual(views.acesso_admin(req).status_code, 302)


class AcessoContratoTests(SimpleTestCase):
    def test_migration_e_ritual_0025(self):
        self.assertIn("0025_acesso_catracas", MIGRATIONS_ALUNO)
        self.assertIn(
            "plataforma_acesso_academia", TABELAS_PLATAFORMA)
        self.assertIn(
            "plataforma_registro_acesso", TABELAS_PLATAFORMA)

    def test_app_mais_tem_acesso(self):
        base = Path(__file__).resolve().parent.parent
        tela = (base / "app/src/screens/AdminScreens.tsx").read_text(
            encoding="utf-8")
        self.assertIn("Acesso · catraca", tela)
        self.assertIn("modal === 'acesso'", tela)
        self.assertIn("Simular passagem", tela)
        tipos = (base / "app/src/api/types.ts").read_text(
            encoding="utf-8")
        self.assertIn("acesso: AcessoAdmin | null", tipos)

    def test_conector_e_roteiro_existem(self):
        base = Path(__file__).resolve().parent.parent
        conector = (base / "docs/conector-catraca.py").read_text(
            encoding="utf-8")
        self.assertIn("/decidir/", conector)
        self.assertIn("ultima_lista", conector)
        roteiro = (base / "docs/acesso-catracas.md").read_text(
            encoding="utf-8")
        self.assertIn("relé na botoeira", roteiro)
