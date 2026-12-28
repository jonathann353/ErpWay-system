"""API do app WayGym: token, rotacao, revogacao e isolamento.

Aluno entra com a mesma conta do web, recebe acesso curto +
refresh rotativo revogavel e so enxerga os proprios dados.
Reuso de refresh antigo revoga a familia; logout derruba
tambem o acesso ainda valido; instrutor/admin nao entram.
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import OperationalError
from django.test import Client
from django.urls import reverse

from aluno.dominios.app import tokens
from aluno.dominios.core import base
from aluno.models_espelho import AvaliacaoFisicaEspelho
from aluno.models_plataforma import CobrancaAluno

from .tests_b01 import DuasAcademiasBase, FakeSupabase


class AppApiBase(DuasAcademiasBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.client = Client()
        User = get_user_model()
        self.usuario_aluno = User.objects.create_user(
            "maria-app", password="senha-forte-1")
        aluno_a = self.dados["a"]["aluno"]
        aluno_a.id_auth = self.usuario_aluno.pk
        aluno_a.save(update_fields=["id_auth"])
        self.aluno_a = aluno_a
        self.usuario_instrutor = User.objects.create_user(
            "igor-app", password="senha-forte-1")
        instrutor_a = self.dados["a"]["instrutor"]
        instrutor_a.id_auth = self.usuario_instrutor
        instrutor_a.save(update_fields=["id_auth"])
        AvaliacaoFisicaEspelho.objects.create(
            cod_aluno_id=aluno_a.cod_aluno,
            cod_instrutor_id=instrutor_a.cod_instrutor,
            data_avaliacao="2026-12-20", peso=70, altura="1.70",
            imc="24.22", meta=68, academia_id=self.academia_a.pk)

    def fake(self):
        dados = {}
        for rotulo in ("a", "b"):
            for tabela, linhas in self.linhas(rotulo).items():
                dados.setdefault(tabela, []).extend(linhas)
        # Login le auth_user/aluno pelo fallback sem ORM.
        dados["auth_user"] = [{
            "id": self.usuario_aluno.pk, "username": "maria-app",
            "password": self.usuario_aluno.password,
            "is_active": True, "is_superuser": False,
        }, {
            "id": self.usuario_instrutor.pk, "username": "igor-app",
            "password": self.usuario_instrutor.password,
            "is_active": True, "is_superuser": False,
        }]
        for linha in dados["aluno"]:
            if linha["cod_aluno"] == self.aluno_a.cod_aluno:
                linha["ID_auth"] = self.usuario_aluno.pk
        for linha in dados["instrutor"]:
            if linha["cod_instrutor"] == \
                    self.dados["a"]["instrutor"].cod_instrutor:
                linha["ID_auth"] = self.usuario_instrutor.pk
        dados["treino"] = [{
            "cod_treino": self.dados["a"]["treino"].cod_treino,
            "cod_aluno": self.aluno_a.cod_aluno,
            "cod_instrutor":
                self.dados["a"]["instrutor"].cod_instrutor,
            "tipo_treino": "Peito", "academia_id": self.academia_a.pk,
        }]
        dados["exercicio"] = [{
            "cod_exercicio": self.dados["a"]["exercicio"].cod_exercicio,
            "cod_treino": self.dados["a"]["treino"].cod_treino,
            "exercicio": "Supino reto", "serie": 3, "repeticao": 10,
            "concluido": False, "academia_id": self.academia_a.pk,
        }]
        dados["avaliacao_fisica"] = [{
            "id": 1, "cod_aluno": self.aluno_a.cod_aluno,
            "data_avaliacao": "2026-12-20", "peso": 70,
            "altura": 1.70, "imc": 24.22, "meta": 68,
            "academia_id": self.academia_a.pk,
        }]
        dados["notificacoes"] = [{
            "id": 10, "destinatario_papel": "aluno",
            "destinatario_codigo": self.aluno_a.cod_aluno,
            "tipo": "treino_novo", "titulo": "Treino novo",
            "mensagem": "Seu instrutor montou um treino.",
            "lida": False, "criado_em": "2026-12-27T15:00:00Z",
            "academia_id": self.academia_a.pk,
        }, {
            "id": 11, "destinatario_papel": "aluno",
            "destinatario_codigo": self.dados["b"]["aluno"].cod_aluno,
            "tipo": "treino_novo", "titulo": "Da outra academia",
            "mensagem": "nao vaza", "lida": False,
            "criado_em": "2026-12-27T15:00:00Z",
            "academia_id": self.academia_b.pk,
        }]
        return FakeSupabase(dados)

    def post_json(self, nome, dados, token=None):
        extras = {}
        if token:
            extras["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        return self.client.post(
            reverse(nome), data=json.dumps(dados),
            content_type="application/json", **extras)

    def get_token(self, nome, token):
        return self.client.get(
            reverse(nome), HTTP_AUTHORIZATION=f"Bearer {token}")

    def login(self):
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_json("app_login", {
                "username": "maria-app",
                "password": "senha-forte-1",
                "dispositivo": "Celular de teste",
            })
        self.assertEqual(resposta.status_code, 200, resposta.content)
        return resposta.json()


class AppLoginTests(AppApiBase):
    def test_login_aluno_emite_par_curto_e_refresh(self):
        dados = self.login()
        self.assertTrue(dados["access_token"])
        self.assertTrue(dados["refresh_token"])
        self.assertEqual(dados["expira_em_segundos"], 900)
        self.assertEqual(
            dados["aluno"]["cod_aluno"], self.aluno_a.cod_aluno)
        self.assertEqual(
            dados["aluno"]["academia_nome"], "Academia A")

    def test_senha_errada_mensagem_unica_sem_token(self):
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_json("app_login", {
                "username": "maria-app", "password": "errada"})
        self.assertEqual(resposta.status_code, 401)
        self.assertNotIn("access_token", resposta.json())

    def test_instrutor_nao_entra_no_app_do_aluno(self):
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_json("app_login", {
                "username": "igor-app", "password": "senha-forte-1"})
        self.assertEqual(resposta.status_code, 403)
        self.assertNotIn("access_token", resposta.json())

    def test_sem_token_e_token_lixo_recusados(self):
        self.assertEqual(
            self.client.get(reverse("app_eu")).status_code, 401)
        self.assertEqual(
            self.get_token("app_eu", "lixo").status_code, 401)

    def test_sessao_web_nao_abre_api(self):
        # Mesmo com sessao de admin no navegador, a API exige
        # Bearer: cookie nao autentica o app.
        self.entrar(self.admin_a, self.academia_a)
        self.assertEqual(
            self.client.get(reverse("app_eu")).status_code, 401)


class AppRefreshTests(AppApiBase):
    def test_refresh_rotaciona_e_reuso_revoga_familia(self):
        par = self.login()
        with patch.object(base, "supabase", self.fake()):
            rotacao = self.post_json("app_refresh", {
                "refresh_token": par["refresh_token"]})
            self.assertEqual(rotacao.status_code, 200)
            novo = rotacao.json()
            self.assertNotEqual(
                novo["refresh_token"], par["refresh_token"])
            # Reuso do refresh antigo: familia revogada inteira.
            reuso = self.post_json("app_refresh", {
                "refresh_token": par["refresh_token"]})
            self.assertEqual(reuso.status_code, 401)
            # Nem o par novo sobrevive a revogacao.
            self.assertEqual(
                self.get_token(
                    "app_eu", novo["access_token"]).status_code, 401)
            self.assertEqual(
                self.post_json("app_refresh", {
                    "refresh_token": novo["refresh_token"]}
                ).status_code, 401)

    def test_logout_revoga_acesso_e_refresh(self):
        par = self.login()
        with patch.object(base, "supabase", self.fake()):
            self.assertEqual(
                self.get_token(
                    "app_eu", par["access_token"]).status_code, 200)
            saida = self.post_json(
                "app_logout",
                {"refresh_token": par["refresh_token"]},
                token=par["access_token"])
            self.assertEqual(saida.status_code, 200)
            self.assertEqual(
                self.get_token(
                    "app_eu", par["access_token"]).status_code, 401)
            self.assertEqual(
                self.post_json("app_refresh", {
                    "refresh_token": par["refresh_token"]}
                ).status_code, 401)

    def test_acesso_expirado_recusa(self):
        par = self.login()
        claims = tokens._ler_assinado(
            par["access_token"], "acesso", tokens.acesso_ttl())
        expirado = tokens._assinar(
            {**claims, "exp": 1})
        self.assertEqual(
            self.get_token("app_eu", expirado).status_code, 401)


class AppDadosTests(AppApiBase):
    def test_eu_treinos_avaliacoes_so_do_proprio_aluno(self):
        par = self.login()
        with patch.object(base, "supabase", self.fake()), patch(
                "aluno.dominios.academia.servicos_telas"
                "._catalogo_gifs", return_value=[]):
            eu = self.get_token("app_eu", par["access_token"]).json()
            treinos = self.get_token(
                "app_treinos", par["access_token"]).json()
            avaliacoes = self.get_token(
                "app_avaliacoes", par["access_token"]).json()
            avisos = self.get_token(
                "app_notificacoes", par["access_token"]).json()
        self.assertEqual(eu["aluno"]["nome"], "MariaA Silva")
        self.assertEqual(eu["plano"]["valor_fmt"], "100,00")
        self.assertIn("kpis", eu)
        corpo = json.dumps([eu, treinos, avaliacoes, avisos])
        self.assertNotIn("MariaB", corpo)
        self.assertNotIn("Da outra academia", corpo)
        self.assertEqual(avisos["nao_lidas"], 1)
        self.assertTrue(avisos["notificacoes"][0]["nova"])
        self.assertEqual(
            avaliacoes["ultima_avaliacao"]["peso"], 70)

    def test_inicio_alimenta_todas_as_telas_numa_leitura(self):
        # Abertura do app: um dados_perfil so para inicio,
        # treino, evolucao, pagamento e avisos (antes cada aba
        # relia o perfil inteiro e estourava o pooler).
        par = self.login()
        from aluno.dominios.app import views as app_views
        original = app_views.servicos_telas.dados_perfil
        with patch.object(base, "supabase", self.fake()), patch.object(
                app_views.servicos_telas, "dados_perfil",
                wraps=original) as ler_perfil:
            resposta = self.get_token(
                "app_inicio", par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(ler_perfil.call_count, 1)
        dados = resposta.json()
        self.assertEqual(dados["eu"]["aluno"]["nome"], "MariaA Silva")
        self.assertTrue(dados["treinos"])
        self.assertEqual(
            dados["avaliacoes"]["ultima_avaliacao"]["peso"], 70)
        self.assertIn("pagamentos", dados["pagamentos"])
        self.assertEqual(dados["notificacoes"]["nao_lidas"], 1)
        self.assertNotIn("MariaB", json.dumps(dados))
        self.assertNotIn("Da outra academia", json.dumps(dados))

    def test_paralelo_fecha_conexoes_das_threads(self):
        # Conexao do Django e por thread: sem fechar no fim da
        # tarefa, cada tela vazava conexoes TLS para o pooler
        # ate ele recusar (OperationalError frequente).
        with patch.object(base, "connections") as conexoes:
            resultado = base._paralelo(
                um=lambda: 1, dois=lambda: 2, tres=lambda: 3)
        self.assertEqual(resultado, {"um": 1, "dois": 2, "tres": 3})
        self.assertEqual(conexoes.close_all.call_count, 3)

    def test_concluir_exercicio_definitivo_e_alheio_recusado(self):
        par = self.login()
        exercicio = self.dados["a"]["exercicio"]
        exercicio.concluido = False
        exercicio.save(update_fields=["concluido"])
        with patch.object(base, "supabase", self.fake()):
            resposta = self.client.post(
                reverse("app_concluir_exercicio",
                        args=[exercicio.cod_exercicio]),
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
            self.assertEqual(resposta.status_code, 200,
                             resposta.content)
            self.assertTrue(resposta.json()["concluido"])
            # Exercicio da outra academia/aluno: 403, sem marcar.
            alheio = self.client.post(
                reverse(
                    "app_concluir_exercicio",
                    args=[self.dados["b"]["exercicio"].cod_exercicio]),
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
            self.assertEqual(alheio.status_code, 403)
        # Sem ORM nos testes a escrita vai pelo fallback Supabase
        # (fake); a prova aqui e a resposta + recusa do alheio.
        # A escrita ORM definitiva ja e provada na suite de treinos.

    def test_catalogo_com_gif(self):
        par = self.login()
        catalogo = [{
            "nome": "Supino reto", "slug": "supino-reto",
            "grupo": "Peito", "equipamento": "Barra",
            "nivel": "Intermediário", "instrucoes": "Desça devagar.",
            "gif_url": "https://exemplo/supino.gif",
        }]
        with patch(
                "aluno.dominios.app.views.treinos_servicos"
                ".catalogo_exercicios", return_value=catalogo):
            resposta = self.get_token(
                "app_catalogo", par["access_token"])
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(
            resposta.json()["exercicios"][0]["gif_url"],
            "https://exemplo/supino.gif")

    def test_pix_usa_servico_existente_com_valor_do_servidor(self):
        par = self.login()
        resultado = SimpleNamespace(
            dados={"qr_code": "000201", "qr_code_base64": "iVBOR",
                   "status": "pending", "valor": 100,
                   "mp_payment_id": "mp-app"},
            mensagem="Pix gerado.")
        with patch.object(base, "supabase", self.fake()), patch(
                "aluno.dominios.app.views.pagamentos_servicos"
                ".gerar_pix", return_value=resultado) as gerar:
            resposta = self.post_json(
                "app_gerar_pix", {"valor": 1},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        dados = resposta.json()
        self.assertEqual(dados["qr_code"], "000201")
        self.assertEqual(dados["valor_fmt"], "100,00")
        # Corpo do pedido nao carrega valor: servico recebe {}
        # e le o plano no servidor.
        self.assertEqual(gerar.call_args.args[2], {})
        self.assertEqual(
            gerar.call_args.args[1], self.aluno_a.cod_aluno)


class AppPixBancoDiretoTests(AppApiBase):
    """Pix de banco direto nao tem mp_payment_id.

    O app gerava o Pix, apertava cancelar com mp_payment_id
    vazio e recebia "Informe o Pix pendente para cancelar":
    a cobranca mora em CobrancaAluno e nunca era cancelada.
    """

    def _cobranca(self, cod_aluno=None, academia=None,
                  referencia="erpway-gateway-teste-1",
                  status="pendente"):
        return CobrancaAluno.objects.create(
            academia=academia or self.academia_a,
            cod_aluno=cod_aluno or self.aluno_a.cod_aluno,
            metodo="pix_manual", competencia="202612",
            valor="89.90", vencimento="2027-01-10",
            status=status, provedor_id="WGTESTE123",
            referencia_externa=referencia,
            qr_code="000201-teste", qr_code_base64="iVBOR")

    def test_cancelar_sem_mp_payment_id_cancela_a_cobranca(self):
        par = self.login()
        cobranca = self._cobranca()
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_json(
                "app_cancelar_pix", {"mp_payment_id": ""},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(resposta.json()["status"], "cancelada")
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "cancelada")

    def test_cancelar_pelo_cobranca_id_e_idempotente(self):
        par = self.login()
        cobranca = self._cobranca()
        with patch.object(base, "supabase", self.fake()):
            for _ in range(2):
                resposta = self.post_json(
                    "app_cancelar_pix",
                    {"cobranca_id": cobranca.pk},
                    token=par["access_token"])
                self.assertEqual(
                    resposta.status_code, 200, resposta.content)
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "cancelada")

    def test_nao_cancela_cobranca_de_outro_aluno(self):
        par = self.login()
        alheia = self._cobranca(
            cod_aluno=self.dados["b"]["aluno"].cod_aluno,
            academia=self.academia_b,
            referencia="erpway-gateway-teste-2")
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_json(
                "app_cancelar_pix", {"cobranca_id": alheia.pk},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 404)
        alheia.refresh_from_db()
        self.assertEqual(alheia.status, "pendente")

    def test_pagamentos_mostra_pix_pendente_do_banco_direto(self):
        par = self.login()
        cobranca = self._cobranca()
        with patch.object(base, "supabase", self.fake()):
            resposta = self.get_token(
                "app_pagamentos", par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        dados = resposta.json()
        self.assertEqual(
            dados["pix_pendente"]["cobranca_id"], cobranca.pk)
        self.assertEqual(
            dados["pix_pendente"]["qr_code"], "000201-teste")
        self.assertTrue(any(
            p["cobranca_id"] == cobranca.pk
            for p in dados["pagamentos"]))


class AppSessaoEstavelTests(AppApiBase):
    """Erro transitorio de banco nao desloga o aluno.

    Conexao ociosa derrubada pelo pooler depois de um tempo de
    uso virava 401 (familia "inexistente"), o app apagava os
    tokens e o relogin caia no mesmo erro. Agora: retry curto
    e, persistindo, 503 temporario sem revogar a familia.
    """

    def test_refresh_com_banco_fora_responde_503_sem_revogar(self):
        par = self.login()
        with patch.object(
                tokens, "_ler_registro",
                side_effect=tokens.ErroTransitorio("pooler")):
            resposta = self.post_json("app_refresh", {
                "refresh_token": par["refresh_token"]})
        self.assertEqual(resposta.status_code, 503)
        self.assertEqual(resposta.json()["codigo"], "temporario")
        # Banco voltou: o mesmo refresh ainda rotaciona (a
        # familia nao foi revogada pelo erro temporario).
        with patch.object(base, "supabase", self.fake()):
            rotacao = self.post_json("app_refresh", {
                "refresh_token": par["refresh_token"]})
        self.assertEqual(rotacao.status_code, 200)

    def test_eu_com_banco_fora_responde_503_nao_401(self):
        par = self.login()
        with patch.object(
                tokens, "_ler_registro",
                side_effect=tokens.ErroTransitorio("pooler")):
            resposta = self.get_token("app_eu", par["access_token"])
        self.assertEqual(resposta.status_code, 503)
        self.assertEqual(resposta.json()["codigo"], "temporario")

    def test_retry_recupera_leitura_apos_conexao_quebrada(self):
        chamadas = {"n": 0}

        def operacao():
            chamadas["n"] += 1
            if chamadas["n"] < 3:
                raise OperationalError("conexao fechada")
            return "ok"

        self.assertEqual(tokens._com_retry(operacao), "ok")
        self.assertEqual(chamadas["n"], 3)

    def test_retry_persistente_vira_transitorio(self):
        def operacao():
            raise OperationalError("fora do ar")

        with self.assertRaises(tokens.ErroTransitorio):
            tokens._com_retry(operacao)
