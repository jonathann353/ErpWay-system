"""API do app WayGym: token, rotacao, revogacao e isolamento.

Aluno entra com a mesma conta do web, recebe acesso curto +
refresh rotativo revogavel e so enxerga os proprios dados.
Reuso de refresh antigo revoga a familia; logout derruba
tambem o acesso ainda valido; cada papel
so abre as rotas dele.
"""

import hashlib
import io
import json
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import AppConfig
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import OperationalError
from django.test import Client
from django.urls import reverse

from aluno.apps import AlunoConfig
from aluno.dominios.app import tokens, views as app_views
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
                linha["telefone"] = "51 99999-0000"
                linha["documento"] = "12345678901"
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
    def test_versao_publica_para_aviso_de_atualizacao(self):
        # Sem token: o app pergunta a versao atual ao abrir e
        # avisa com botao Atualizar quando ha mais nova no ar.
        resposta = self.client.get(reverse("app_versao"))
        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertTrue(dados["versao_atual"])
        self.assertIn("waygym.apk", dados["url_android"])
        # Notas do card de atualizacao (o que foi ajustado).
        self.assertTrue(dados["notas"])
        # Runtime atual: mesmo runtime no aparelho = OTA por
        # dentro, nunca download de APK.
        self.assertEqual(dados["runtime_atual"], "waygym-1")

    def _manifesto_ota(self):
        return {
            "id": "11111111-2222-5333-8444-555555555555",
            "createdAt": "2026-12-31T12:00:00Z",
            "runtimeVersion": "waygym-1",
            "launchAsset": {
                "hash": "abc", "key": "def",
                "contentType": "application/javascript",
                "fileExtension": ".bundle",
                "url": "https://exemplo.test/def.bundle",
            },
            "assets": [],
            "metadata": {},
            "extra": {"waygym": {
                "versao": "1.0.29", "notas": ["Ajuste de teste"]}},
        }

    def _pedir_ota(self, runtime="waygym-1", atual=None):
        cabecalhos = {
            "HTTP_EXPO_PLATFORM": "android",
            "HTTP_EXPO_RUNTIME_VERSION": runtime,
            "HTTP_EXPO_PROTOCOL_VERSION": "1",
        }
        if atual:
            cabecalhos["HTTP_EXPO_CURRENT_UPDATE_ID"] = atual
        return self.client.get(
            reverse("app_ota_manifest"), **cabecalhos)

    def test_ota_entrega_manifesto_multipart(self):
        # Atualizacao dentro do app: manifesto compativel sai
        # em multipart/mixed, no protocolo que o app espera.
        with patch.object(app_views, "_buscar_manifesto_ota",
                          return_value=self._manifesto_ota()):
            resposta = self._pedir_ota()
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("multipart/mixed",
                      resposta["Content-Type"])
        self.assertEqual(resposta["expo-protocol-version"], "1")
        corpo = resposta.content.decode("utf-8")
        self.assertIn('name="manifest"', corpo)
        self.assertIn('"runtimeVersion": "waygym-1"', corpo)
        self.assertIn("Ajuste de teste", corpo)

    def test_ota_ja_atualizado_e_runtime_incompativel(self):
        manifesto = self._manifesto_ota()
        with patch.object(app_views, "_buscar_manifesto_ota",
                          return_value=manifesto):
            # Ja esta nessa atualizacao: diretiva, sem baixar.
            resposta = self._pedir_ota(atual=manifesto["id"])
            self.assertEqual(resposta.status_code, 200)
            self.assertIn("noUpdateAvailable",
                          resposta.content.decode("utf-8"))
            # Runtime de outra parte nativa: 204, o aviso cai
            # para baixar o aplicativo atualizado.
            resposta = self._pedir_ota(runtime="waygym-0")
            self.assertEqual(resposta.status_code, 204)

    def test_ota_sem_manifesto_publicado_nao_quebra(self):
        with patch.object(app_views, "_buscar_manifesto_ota",
                          return_value=None), \
                patch.object(app_views, "_manifesto_ota_do_apk",
                             return_value=None):
            resposta = self._pedir_ota()
        self.assertEqual(resposta.status_code, 204)
        # Sem plataforma/runtime o pedido e invalido.
        resposta = self.client.get(reverse("app_ota_manifest"))
        self.assertEqual(resposta.status_code, 400)

    def _apk_sintetico(self, com_asset=True):
        fonte = b"fonte-de-teste"
        chave_fonte = hashlib.md5(fonte).hexdigest()
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as apk:
            apk.writestr("assets/app.config", json.dumps({
                "version": "1.0.29",
                "runtimeVersion": "waygym-1",
            }))
            apk.writestr("assets/app.manifest", json.dumps({
                "id": "embutido", "commitTime": 1798724677562,
                "assets": [{
                    "name": "Inter_400Regular", "type": "ttf",
                    "packagerHash": chave_fonte,
                }],
            }))
            apk.writestr(
                "assets/index.android.bundle", b"bundle-de-teste")
            if com_asset:
                apk.writestr("res/xx.ttf", fonte)
        return buffer.getvalue(), chave_fonte

    def test_ota_reserva_extrai_do_apk_publicado(self):
        # Defeito v1.0.25 -> v1.0.26: manifesto nunca publicado
        # na release, servidor 204 e o app baixou o APK de
        # novo. Sem manifesto, o servidor extrai bundle/assets
        # do APK ja publicado e a atualizacao entra por dentro.
        bruto, chave_fonte = self._apk_sintetico()
        extraido = app_views._extrair_ota_do_apk(bruto)
        self.assertIsNotNone(extraido)
        self.assertEqual(extraido["versao"], "1.0.29")
        self.assertTrue(extraido["notas"])
        with patch.object(app_views, "_buscar_manifesto_ota",
                          return_value=None), \
                patch.object(app_views, "_ota_do_apk_publicado",
                             return_value=extraido):
            resposta = self._pedir_ota()
            self.assertEqual(resposta.status_code, 200)
            corpo = resposta.content.decode("utf-8")
            self.assertIn('"versao": "1.0.29"', corpo)
            chave_bundle = hashlib.md5(
                b"bundle-de-teste").hexdigest()
            self.assertIn(
                f"/api/app/ota/arquivos/{chave_bundle}.bundle",
                corpo)
            self.assertIn(
                f"/api/app/ota/arquivos/{chave_fonte}.ttf", corpo)
            # Bundle e asset servidos pelo proprio servidor,
            # com os bytes exatos do APK.
            arquivo = self.client.get(
                f"/api/app/ota/arquivos/{chave_bundle}.bundle")
            self.assertEqual(arquivo.status_code, 200)
            self.assertEqual(arquivo.content, b"bundle-de-teste")
            fonte = self.client.get(
                f"/api/app/ota/arquivos/{chave_fonte}.ttf")
            self.assertEqual(fonte.content, b"fonte-de-teste")
            # Nome fora do formato md5.extensao nao serve nada.
            invalido = self.client.get(
                "/api/app/ota/arquivos/..%2Fsettings.py")
            self.assertEqual(invalido.status_code, 404)

    def test_ota_reserva_apk_incompleto_nao_serve(self):
        bruto, _ = self._apk_sintetico(com_asset=False)
        self.assertIsNone(app_views._extrair_ota_do_apk(bruto))
        self.assertIsNone(app_views._extrair_ota_do_apk(b"nao-e-apk"))

    def test_subida_nao_importa_views_em_thread(self):
        # Regressao 31/12/2026: aquecer o OTA importando as
        # views em thread no ready() corria com o carregamento
        # das URLs e derrubava o servidor (core.base parcial,
        # sem FUSO_SP, /healthz/ em erro). A extracao do OTA
        # e preguicosa na primeira checagem, com trava/cache.
        self.assertIs(AlunoConfig.ready, AppConfig.ready)
        self.assertEqual(
            str(base.FUSO_SP), "America/Sao_Paulo")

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

    def test_instrutor_entra_no_app_com_papel_proprio(self):
        # App do instrutor: entra, mas o token e de instrutor
        # (nao abre as rotas do aluno; ver tests_app_instrutor).
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_json("app_login", {
                "username": "igor-app", "password": "senha-forte-1"})
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(resposta.json()["papel"], "instrutor")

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


class AppMetodosPagamentoTests(AppApiBase):
    """Abas Pix/Cartao/Boleto do app: payload e acoes do aluno.

    Metodos ativos vem do gateway da academia, cartao salvo e
    boleto pendente vem de servicos_metodos.historico_aluno,
    e boleto/cancelar-cartao so agem sobre o proprio aluno.
    """

    def _gateway(self, **flags):
        from aluno.models_plataforma import GatewayAcademia
        return GatewayAcademia.objects.create(
            academia=self.academia_a,
            gateway=flags.pop("gateway", "mercadopago"),
            pix_manual=True, **flags)

    def _assinatura(self, cod_aluno=None, academia=None,
                    referencia="erpway-assin-app-1",
                    status="ativa"):
        from aluno.models_plataforma import AssinaturaAluno
        return AssinaturaAluno.objects.create(
            academia=academia or self.academia_a,
            cod_aluno=cod_aluno or self.aluno_a.cod_aluno,
            metodo="cartao_recorrente", status=status,
            valor="100.00", dia_vencimento=10,
            provedor_id="", referencia_externa=referencia,
            email_pagador="maria@exemplo.com",
            cartao_bandeira="visa", cartao_final="4242",
            proxima_cobranca="2027-01-10")

    def test_pagamentos_traz_metodos_cartao_e_boleto(self):
        par = self.login()
        self._gateway(cartao_recorrente=True, cartao_parcelado=True,
                      boleto_hibrido=True, public_key="TEST-public")
        assinatura = self._assinatura()
        CobrancaAluno.objects.create(
            academia=self.academia_a,
            cod_aluno=self.aluno_a.cod_aluno,
            metodo="boleto_hibrido", competencia="202612",
            valor="100.00", vencimento="2027-01-13",
            status="pendente", provedor_id="bol-app-1",
            referencia_externa="erpway-boleto-app-1",
            codigo_barras="23793.38128 60007.827136",
            boleto_url="https://exemplo/boleto.pdf",
            qr_code="000201-boleto", qr_code_base64="iVBOR")
        with patch.object(base, "supabase", self.fake()):
            dados = self.get_token(
                "app_pagamentos", par["access_token"]).json()
        self.assertEqual(dados["metodos"], {
            "pix_manual": True, "cartao_recorrente": True,
            "cartao_parcelado": True, "boleto_hibrido": True})
        # Public Key (publica) vai para tokenizar no aparelho;
        # segredo nenhum no payload.
        self.assertEqual(dados["cartao_config"]["gateway"],
                         "mercadopago")
        self.assertEqual(dados["cartao_config"]["public_key"],
                         "TEST-public")
        self.assertEqual(
            dados["cartao_salvo"]["assinatura_id"], assinatura.pk)
        self.assertEqual(dados["cartao_salvo"]["final"], "4242")
        self.assertEqual(dados["cartao_salvo"]["bandeira"], "visa")
        self.assertEqual(dados["cartao_salvo"]["status"], "ativa")
        self.assertEqual(
            dados["cartao_salvo"]["proxima_cobranca"],
            "2027-01-10")
        self.assertEqual(
            dados["boleto_pendente"]["codigo_barras"],
            "23793.38128 60007.827136")
        self.assertEqual(
            dados["boleto_pendente"]["boleto_url"],
            "https://exemplo/boleto.pdf")
        self.assertTrue(any(
            p["metodo"] == "boleto_hibrido"
            for p in dados["pagamentos"]))

    def test_metodos_desligados_e_sem_cartao_nem_boleto(self):
        par = self.login()
        with patch.object(base, "supabase", self.fake()):
            dados = self.get_token(
                "app_pagamentos", par["access_token"]).json()
        # Sem config de gateway: so o Pix legado, resto honesto.
        self.assertEqual(dados["metodos"], {
            "pix_manual": True, "cartao_recorrente": False,
            "cartao_parcelado": False, "boleto_hibrido": False})
        self.assertIsNone(dados["cartao_salvo"])
        self.assertIsNone(dados["boleto_pendente"])

    def test_emitir_boleto_usa_servico_com_endereco_limpo(self):
        par = self.login()
        resultado = SimpleNamespace(
            dados={"cobranca_id": 7, "status": "pendente",
                   "codigo_barras": "23793.38128",
                   "boleto_url": "https://exemplo/b.pdf",
                   "vencimento": "2027-01-13"},
            mensagem="Boleto híbrido emitido.")
        with patch.object(base, "supabase", self.fake()), patch(
                "aluno.dominios.app.views.metodos_servicos"
                ".emitir_boleto_hibrido",
                return_value=resultado) as emitir:
            resposta = self.post_json(
                "app_emitir_boleto",
                {"cep": "90010-000", "rua": "Rua A",
                 "numero": "10", "bairro": "Centro",
                 "cidade": "Porto Alegre", "uf": "RS",
                 "valor": 1, "cod_aluno": 999},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(
            resposta.json()["codigo_barras"], "23793.38128")
        # Valor/cod_aluno do corpo nao entram: aluno do token e
        # so o endereco limpo chega ao servico.
        self.assertEqual(
            emitir.call_args.args[1], self.aluno_a.cod_aluno)
        self.assertEqual(set(emitir.call_args.args[2]), {
            "cep", "rua", "numero", "bairro", "cidade", "uf"})

    def test_cancelar_cartao_proprio_e_alheio_recusado(self):
        par = self.login()
        assinatura = self._assinatura()
        alheia = self._assinatura(
            cod_aluno=self.dados["b"]["aluno"].cod_aluno,
            academia=self.academia_b,
            referencia="erpway-assin-app-2")
        with patch.object(base, "supabase", self.fake()):
            recusado = self.post_json(
                "app_cancelar_cartao",
                {"assinatura_id": alheia.pk},
                token=par["access_token"])
            self.assertEqual(recusado.status_code, 404)
            resposta = self.post_json(
                "app_cancelar_cartao",
                {"assinatura_id": assinatura.pk},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(resposta.json()["status"], "cancelada")
        assinatura.refresh_from_db()
        alheia.refresh_from_db()
        self.assertEqual(assinatura.status, "cancelada")
        self.assertEqual(alheia.status, "ativa")

    def test_autorizar_cartao_so_token_chega_ao_servico(self):
        par = self.login()
        resultado = SimpleNamespace(
            dados={"assinatura_id": 9, "status": "ativa",
                   "proxima_cobranca": "2027-01-10"},
            mensagem="Cartão recorrente ativado.")
        with patch.object(base, "supabase", self.fake()), patch(
                "aluno.dominios.app.views.metodos_servicos"
                ".autorizar_cartao_recorrente",
                return_value=resultado) as autorizar:
            resposta = self.post_json(
                "app_autorizar_cartao",
                {"modo": "cartao_recorrente",
                 "card_token_id": "tok-uso-unico",
                 "payment_method_id": "visa",
                 "cartao_final": "4242", "cod_aluno": 999,
                 "valor": 1},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(
            autorizar.call_args.args[1], self.aluno_a.cod_aluno)
        limpos = autorizar.call_args.args[2]
        self.assertEqual(limpos["card_token_id"], "tok-uso-unico")
        self.assertNotIn("cod_aluno", limpos)
        self.assertNotIn("valor", limpos)

    def test_numero_do_cartao_nunca_entra_no_servidor(self):
        par = self.login()
        with patch.object(base, "supabase", self.fake()), patch(
                "aluno.dominios.app.views.metodos_servicos"
                ".autorizar_cartao_recorrente") as autorizar:
            resposta = self.post_json(
                "app_autorizar_cartao",
                {"modo": "cartao_recorrente",
                 "card_number": "4242424242424242",
                 "security_code": "123"},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 400)
        autorizar.assert_not_called()

    def test_cartao_parcelado_e_gateway_hospedado(self):
        par = self.login()
        parcelado = SimpleNamespace(
            dados={"cobranca_id": 3, "status": "paga",
                   "parcelas": 3},
            mensagem="Pagamento aprovado.")
        with patch.object(base, "supabase", self.fake()), patch(
                "aluno.dominios.app.views.metodos_servicos"
                ".pagar_cartao_parcelado",
                return_value=parcelado) as pagar:
            resposta = self.post_json(
                "app_autorizar_cartao",
                {"modo": "cartao_parcelado",
                 "card_token_id": "tok-2",
                 "payment_method_id": "master",
                 "issuer_id": "123", "parcelas": 3},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(pagar.call_args.args[2]["parcelas"], 3)
        # Outro gateway: checkout hospedado do provedor, sem
        # token nem numero passando pelo WayGym.
        self._gateway(gateway="stripe", cartao_recorrente=True)
        hospedado = SimpleNamespace(
            dados={"cobranca_id": 4, "url": "https://exemplo/checkout"},
            mensagem="Cobrança criada na conta da academia.")
        with patch.object(base, "supabase", self.fake()), patch(
                "aluno.dominios.app.views.metodos_servicos"
                ".cobrar_via_gateway",
                return_value=hospedado) as cobrar:
            resposta = self.post_json(
                "app_autorizar_cartao",
                {"modo": "cartao_recorrente"},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(resposta.json()["url"],
                         "https://exemplo/checkout")
        self.assertEqual(cobrar.call_args.args[2]["metodo"],
                         "cartao_recorrente")

    def test_boleto_e_cartao_sem_token_recusados(self):
        self.assertEqual(
            self.post_json("app_emitir_boleto", {}).status_code,
            401)
        self.assertEqual(
            self.post_json(
                "app_cancelar_cartao",
                {"assinatura_id": 1}).status_code, 401)
        self.assertEqual(
            self.post_json(
                "app_autorizar_cartao",
                {"modo": "cartao_recorrente"}).status_code, 401)


class AppReorganizacaoTests(AppApiBase):
    def test_eu_traz_meu_cadastro_com_documento_mascarado(self):
        # Tela Meus dados: contato do proprio aluno; documento
        # nunca inteiro no app, so os 2 ultimos digitos.
        par = self.login()
        with patch.object(base, "supabase", self.fake()), patch(
                "aluno.dominios.academia.servicos_telas"
                "._catalogo_gifs", return_value=[]):
            eu = self.get_token("app_eu", par["access_token"]).json()
        self.assertEqual(eu["aluno"]["email"], "mariaa@exemplo.com")
        self.assertEqual(eu["aluno"]["telefone"], "51 99999-0000")
        self.assertNotIn("12345678901", json.dumps(eu["aluno"]))
        self.assertEqual(
            eu["aluno"]["documento_mascarado"], "***.***.***-01")

    def test_plano_anual_avisa_admin_uma_vez(self):
        par = self.login()
        from aluno.dominios.app import views as app_views
        with patch.object(base, "supabase", self.fake()), patch.object(
                app_views.servicos_notificacoes, "gravar",
                return_value=1) as gravar:
            primeira = self.post_json(
                "app_solicitar_plano_anual", {},
                token=par["access_token"])
            segunda = self.post_json(
                "app_solicitar_plano_anual", {},
                token=par["access_token"])
        self.assertEqual(primeira.status_code, 200, primeira.content)
        self.assertTrue(primeira.json()["ok"])
        self.assertFalse(primeira.json()["ja_solicitado"])
        self.assertTrue(segunda.json()["ja_solicitado"])
        # Um aviso so, para o admin (assunto financeiro nunca
        # vai ao instrutor); repetir em 24h nao duplica.
        self.assertEqual(gravar.call_count, 1)
        destinatarios = gravar.call_args[0][2]
        self.assertEqual(destinatarios, [("admin", None)])
        self.assertEqual(gravar.call_args[0][3], "plano_anual")

    def test_eu_sem_objetivo_e_aluno_desde_com_data(self):
        # Objetivo e metrica do instrutor, fora do cadastro do
        # aluno; "aluno desde" mostra a data de cadastro (conta).
        from django.utils import timezone
        self.usuario_aluno.date_joined = timezone.make_aware(
            timezone.datetime(2026, 11, 3, 10, 0))
        self.usuario_aluno.save(update_fields=["date_joined"])
        par = self.login()
        with patch.object(base, "supabase", self.fake()), patch(
                "aluno.dominios.academia.servicos_telas"
                "._catalogo_gifs", return_value=[]):
            eu = self.get_token("app_eu", par["access_token"]).json()
        self.assertNotIn("objetivo", eu["aluno"])
        self.assertEqual(eu["aluno"]["data_cadastro"], "03/11/2026")
        self.assertIn("foto_url", eu["aluno"])

    def test_aluno_altera_email_e_telefone_proprios(self):
        par = self.login()
        from aluno.dominios.academia import servicos as academia_servicos
        with patch.object(base, "supabase", self.fake()), patch.object(
                academia_servicos.escritas_orm, "atualizar_aluno",
                return_value=1) as atualizar:
            resposta = self.post_json(
                "app_eu_contato",
                {"email": "Nova.Maria@Exemplo.com",
                 "telefone": "51 98888-7777",
                 # Forjado: nao muda plano/status pelo app.
                 "plano": 999, "status": False},
                token=par["access_token"])
            invalido = self.post_json(
                "app_eu_contato",
                {"email": "sem-arroba", "telefone": "123"},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(
            resposta.json()["email"], "nova.maria@exemplo.com")
        # A escrita vai so para o proprio aluno, so com contato:
        # plano/status forjados no corpo nao entram no update.
        self.assertEqual(atualizar.call_count, 1)
        cod, dados = atualizar.call_args[0][:2]
        self.assertEqual(cod, self.aluno_a.cod_aluno)
        self.assertEqual(dados["email"], "nova.maria@exemplo.com")
        self.assertEqual(dados["telefone"], "51 98888-7777")
        self.assertNotIn("Cod_plano", dados)
        self.assertNotIn("status", dados)
        self.assertEqual(invalido.status_code, 400)

    def test_contato_sem_token_recusado(self):
        self.assertEqual(
            self.post_json(
                "app_eu_contato",
                {"email": "a@b.com", "telefone": "51 99999-0000"})
            .status_code, 401)

    def test_foto_enviar_ver_e_remover(self):
        from PIL import Image
        par = self.login()
        buffer = io.BytesIO()
        Image.new("RGB", (128, 96), (255, 196, 0)).save(
            buffer, format="PNG")
        arquivo = SimpleUploadedFile(
            "foto.png", buffer.getvalue(), content_type="image/png")
        with patch.object(base, "supabase", self.fake()):
            envio = self.client.post(
                reverse("app_eu_foto"), {"foto": arquivo},
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
            self.assertEqual(envio.status_code, 200, envio.content)
            self.assertIn("/api/app/v1/eu/foto/",
                          envio.json()["foto_url"])
            ver = self.get_token("app_eu_foto", par["access_token"])
            self.assertEqual(ver.status_code, 200)
            self.assertEqual(ver["Content-Type"], "image/jpeg")
            remover = self.post_json(
                "app_eu_foto_remover", {}, token=par["access_token"])
            self.assertTrue(remover.json()["removida"])
            self.assertEqual(
                self.get_token(
                    "app_eu_foto", par["access_token"]).status_code,
                404)
        # Sem token nao ve nem troca foto.
        self.assertEqual(
            self.client.get(reverse("app_eu_foto")).status_code, 401)

    def test_plano_anual_sem_token_recusado(self):
        self.assertEqual(
            self.post_json("app_solicitar_plano_anual", {})
            .status_code, 401)
