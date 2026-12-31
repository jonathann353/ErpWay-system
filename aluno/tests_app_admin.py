"""App do admin: papel, isolamento e gestao sem impersonacao.

Admin entra com a mesma conta do web, so ve a academia dele,
gerencia aluno/instrutor/plano/agenda pelos mesmos servicos
da dashboard e dispara a cobranca do Financeiro. Token de
aluno/instrutor nao abre rota de admin e vice-versa; vinculo
revogado fecha a sessao; segredo de gateway nao sai no
payload.
"""

import io
import json
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from aluno.dominios.app import views_admin
from aluno.dominios.core import base
from aluno.models_plataforma import VinculoAcademia

from .tests_app_api import AppApiBase


class AppAdminBase(AppApiBase):
    def setUp(self):
        super().setUp()
        self.admin_a.set_password("senha-admin-1")
        self.admin_a.save(update_fields=["password"])

    def fake(self):
        fake = super().fake()
        fake.dados_por_tabela["auth_user"].append({
            "id": self.admin_a.pk, "username": "admin-a",
            "password": self.admin_a.password,
            "is_active": True, "is_superuser": False,
        })
        return fake

    def login_admin(self):
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_json("app_login", {
                "username": "admin-a",
                "password": "senha-admin-1",
                "dispositivo": "Celular de teste",
            })
        self.assertEqual(resposta.status_code, 200, resposta.content)
        return resposta.json()

    def post_token(self, nome, dados, token, args=None):
        return self.client.post(
            reverse(nome, args=args or []),
            data=json.dumps(dados),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}")


class AppAdminLoginTests(AppAdminBase):
    def test_admin_entra_com_papel_admin(self):
        dados = self.login_admin()
        self.assertEqual(dados["papel"], "admin")
        self.assertEqual(
            dados["usuario"]["academia_nome"], "Academia A")
        self.assertTrue(dados["access_token"])

    def test_token_de_outro_papel_nao_abre_admin_e_vice_versa(self):
        admin = self.login_admin()
        aluno = self.login()
        with patch.object(base, "supabase", self.fake()):
            self.assertEqual(
                self.get_token(
                    "app_admin_inicio",
                    aluno["access_token"]).status_code, 403)
            self.assertEqual(
                self.get_token(
                    "app_inicio",
                    admin["access_token"]).status_code, 403)
            self.assertEqual(
                self.get_token(
                    "app_instrutor_inicio",
                    admin["access_token"]).status_code, 403)
            self.assertEqual(
                self.get_token(
                    "app_admin_inicio",
                    admin["access_token"]).status_code, 200)

    def test_refresh_admin_mantem_papel(self):
        par = self.login_admin()
        with patch.object(base, "supabase", self.fake()):
            rotacao = self.post_json("app_refresh", {
                "refresh_token": par["refresh_token"]})
        self.assertEqual(rotacao.status_code, 200, rotacao.content)
        self.assertEqual(rotacao.json()["papel"], "admin")

    def test_vinculo_revogado_fecha_sessao(self):
        par = self.login_admin()
        VinculoAcademia.objects.filter(
            usuario=self.admin_a).update(ativo=False)
        with patch.object(base, "supabase", self.fake()):
            resposta = self.get_token(
                "app_admin_inicio", par["access_token"])
        self.assertEqual(resposta.status_code, 401)


class AppAdminDadosTests(AppAdminBase):
    def test_inicio_so_academia_dele_com_kpis_e_sem_segredo(self):
        par = self.login_admin()
        with patch.object(base, "supabase", self.fake()):
            resposta = self.get_token(
                "app_admin_inicio", par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        dados = resposta.json()
        codigos = [a["cod_aluno"] for a in dados["alunos"]]
        self.assertIn(self.aluno_a.cod_aluno, codigos)
        self.assertNotIn(
            self.dados["b"]["aluno"].cod_aluno, codigos)
        planos = [p["nome"] for p in dados["planos"]]
        self.assertIn("Plano a", planos)
        self.assertNotIn("Plano b", planos)
        self.assertEqual(
            float(dados["kpis"]["faturamento_aprovado"]), 100)
        self.assertIsNotNone(dados["financeiro"])
        self.assertIsNotNone(dados["assinatura"])
        # Financeiro do app: pagamento recente leva aluno_nome
        # (sem ele o Avatar quebrava e o app fechava), gateway
        # leva rotulo e recorrencia leva id/status_label.
        self.assertTrue(dados["pagamentos_recentes"])
        for pagamento in dados["pagamentos_recentes"]:
            self.assertTrue(pagamento["aluno_nome"])
            self.assertIn("metodo", pagamento)
        self.assertTrue(dados["financeiro"]["gateway_rotulo"])
        for recorrencia in dados["financeiro"]["recorrencias"]:
            self.assertTrue(recorrencia["assinatura_id"])
            self.assertTrue(recorrencia["status_label"])
            self.assertTrue(recorrencia["aluno_nome"])
        # Meus dados do admin: campos de quem esta logado.
        self.assertEqual(dados["admin"]["usuario"], "admin-a")
        self.assertIn("email", dados["admin"])
        self.assertIn("telefone", dados["admin"])
        self.assertEqual(
            dados["admin"]["papel_label"],
            "Administrador da academia")
        # Financeiro do modal: mesmos campos da tela web.
        financeiro = dados["financeiro"]
        for campo in ("public_key", "chave_pix",
                      "nome_recebedor", "cidade_recebedor",
                      "pix_automatico_psp_url",
                      "pix_automatico_chave", "urls_webhook",
                      "token_configurado",
                      "assinatura_webhook_configurada"):
            self.assertIn(campo, financeiro)
        self.assertTrue(financeiro["urls_webhook"])
        self.assertTrue(
            financeiro["metodos"][0]["descricao"])
        # Graficos de metricas com serie real (6 meses, status,
        # plano e aulas), nao tela sem grafico.
        graficos = dados["graficos"]
        self.assertEqual(
            len(graficos["faturamento_meses"]["labels"]), 6)
        self.assertEqual(
            len(graficos["faturamento_meses"]["valores"]), 6)
        self.assertEqual(
            graficos["alunos_status"]["labels"],
            ["Ativos", "Inativos"])
        self.assertTrue(graficos["alunos_plano"]["labels"])
        self.assertEqual(
            len(graficos["aulas_status"]["valores"]), 4)
        texto = json.dumps(dados).lower()
        for proibido in ("access_token", "webhook_secret",
                         "segredo", "cifrado"):
            self.assertNotIn(proibido, texto)

    def test_assinatura_rotulo_trial_e_pago(self):
        from datetime import timedelta

        from django.utils import timezone

        from aluno.models_plataforma import AssinaturaSaaS

        # Trial: "teste gratis ate" a data do trial.
        self.academia_a.status = "trial"
        self.academia_a.trial_termina_em = (
            timezone.now() + timedelta(days=5))
        self.academia_a.save(
            update_fields=["status", "trial_termina_em"])
        dados = views_admin._assinatura_json(
            {"academia_id": self.academia_a.pk})
        self.assertTrue(dados["em_trial"])
        self.assertEqual(dados["rotulo_validade"], "teste grátis até")
        self.assertTrue(dados["validade_em"])
        # Pago: periodo_termina_em vira "valido ate", nunca trial.
        fim = timezone.now() + timedelta(days=30)
        AssinaturaSaaS.objects.update_or_create(
            academia=self.academia_a,
            defaults={"plano_saas": "Essencial",
                      "valor_mensal": "149.00",
                      "periodo_termina_em": fim,
                      "status": "ativa"})
        self.academia_a.status = "ativa"
        self.academia_a.save(update_fields=["status"])
        dados = views_admin._assinatura_json(
            {"academia_id": self.academia_a.pk})
        self.assertFalse(dados["em_trial"])
        self.assertEqual(dados["rotulo_validade"], "válido até")
        self.assertTrue(dados["validade_em"])
        self.assertEqual(dados["periodo_fim"], dados["validade_em"])

    def test_cadastrar_e_editar_aluno_pelos_servicos_do_web(self):
        par = self.login_admin()
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_token("app_admin_cadastrar_aluno", {
                "nome": "Novo", "sobrenome": "Aluno",
                "cpf": "11122233344",
                "email": "novo@exemplo.com",
                "telefone": "51 99999-1111",
                "Cod_instrutor": self.dados["a"]["instrutor"]
                .cod_instrutor,
                "status": "true",
                "data_nascimento": "2000-01-10",
                "sexo": "M",
                "plano": self.dados["a"]["plano"].pk,
                "dia_vencimento": 10,
            }, par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertTrue(resposta.json()["ok"])
        self.assertIn("cadastrado", resposta.json()["mensagem"].lower())
        with patch.object(base, "supabase", self.fake()):
            edicao = self.post_token(
                "app_admin_editar_aluno", {
                    "nome": self.aluno_a.nome, "sobrenome": "Silva",
                    "cpf": "12345678901",
                    "email": self.aluno_a.email,
                    "telefone": "51 99999-2222",
                    "Cod_instrutor": self.dados["a"]["instrutor"]
                    .cod_instrutor,
                    "status": "true",
                    "plano": self.dados["a"]["plano"].pk,
                    "dia_vencimento": 15,
                }, par["access_token"], args=[self.aluno_a.cod_aluno])
        self.assertEqual(edicao.status_code, 200, edicao.content)

    def test_disparar_cobrancas_chama_o_ciclo_do_financeiro(self):
        par = self.login_admin()
        resultado = {
            "pix_enviadas": 0, "assinaturas_atualizadas": 1,
            "cartao_cobradas": 1, "cartao_recusadas": 0,
            "erros": [], "avisos": [],
        }
        with patch.object(base, "supabase", self.fake()), \
                patch.object(
                    views_admin.servicos_metodos,
                    "disparar_cobrancas_automaticas",
                    return_value=resultado) as disparar:
            resposta = self.post_token(
                "app_admin_disparar_cobrancas", {},
                par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        disparar.assert_called_once_with(self.academia_a.pk)
        self.assertIn(
            "1 cobrança(s) de cartão feita(s) agora",
            resposta.json()["mensagem"])

    def test_testar_conexao_gateway_do_modal_mais(self):
        par = self.login_admin()
        with patch.object(base, "supabase", self.fake()), \
                patch.object(
                    views_admin.gateway_mod, "testar_conexao",
                    return_value="Mercado Pago: conta da academia "
                    "respondeu.") as testar:
            resposta = self.post_token(
                "app_admin_testar_conexao_gateway", {},
                par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        testar.assert_called_once_with(self.academia_a.pk)
        self.assertIn("respondeu", resposta.json()["mensagem"])

    def test_push_admin_registra_com_codigo_do_usuario(self):
        par = self.login_admin()
        with patch.object(base, "supabase", self.fake()), \
                patch.object(
                    views_admin, "_push_aparelho",
                    wraps=views_admin._push_aparelho) as espiao, \
                patch(
                    "aluno.dominios.app.views.push.registrar",
                    return_value=True) as registrar:
            resposta = self.post_token(
                "app_admin_push_aparelho", {
                    "plataforma": "android", "token": "t" * 30,
                }, par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertTrue(resposta.json()["ok"])
        registrar.assert_called_once_with(
            self.academia_a.pk, "admin", self.admin_a.pk,
            "android", "t" * 30)
        espiao.assert_called_once()

    def test_salvar_gateway_pelo_mesmo_servico_do_web(self):
        par = self.login_admin()
        with patch.object(base, "supabase", self.fake()), \
                patch.object(
                    views_admin.gateway_mod, "salvar_configuracao"
                ) as salvar:
            resposta = self.post_token(
                "app_admin_salvar_gateway", {
                    "gateway": "banco_direto",
                    "ambiente": "producao",
                    "chave_pix": "51 99999-0000",
                    "nome_recebedor": "Academia A",
                    "cidade_recebedor": "Porto Alegre",
                    "pix_manual": True,
                    "cartao_recorrente": False,
                }, par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        academia, dados, _ator = salvar.call_args.args
        self.assertEqual(academia.pk, self.academia_a.pk)
        self.assertEqual(dados["gateway"], "banco_direto")
        self.assertTrue(dados["pix_manual"])
        self.assertFalse(dados["cartao_recorrente"])
        # Campo de segredo vazio mantem o atual no servico.
        self.assertEqual(dados["access_token"], "")
        # Sem Ambiente nem campos PSP no admin: mesmo
        # mandando no pedido, nao chegam ao servico.
        self.assertNotIn("ambiente", dados)
        self.assertNotIn("pix_automatico_psp_url", dados)

    def test_importacao_previa_e_confirmar_pelo_servico_do_web(self):
        from aluno.dominios.core.servicos import Resultado
        par = self.login_admin()
        previa = Resultado(dados={
            "token_previa": "token-teste",
            "previa": {
                "resumo": {"linhas": 1, "novos": 1,
                           "ja_existentes": 0, "erros": 0,
                           "pendencias": 0},
                "erros": [], "pendencias": [],
            },
        })
        planilha = SimpleUploadedFile(
            "alunos.csv", b"tipo;nome\naluno;Maria\n",
            content_type="text/csv")
        with patch.object(base, "supabase", self.fake()), \
                patch.object(
                    views_admin.servicos_importacao,
                    "acao_importacao",
                    return_value=previa) as acao:
            resposta = self.client.post(
                reverse("app_admin_importacao_previa"),
                data={"planilha": planilha},
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(
            resposta.json()["token_previa"], "token-teste")
        self.assertEqual(
            resposta.json()["previa"]["resumo"]["novos"], 1)
        self.assertEqual(acao.call_args.args[2], "previa")
        self.assertEqual(
            acao.call_args.args[4].name, "alunos.csv")
        confirmada = Resultado(
            mensagem="Importacao concluida (lote 1).",
            dados={"redirect": "importacao"})
        with patch.object(base, "supabase", self.fake()), \
                patch.object(
                    views_admin.servicos_importacao,
                    "acao_importacao",
                    return_value=confirmada) as acao:
            resposta = self.post_token(
                "app_admin_importacao_confirmar",
                {"token_previa": "token-teste"},
                par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertIn("concluida", resposta.json()["mensagem"])
        self.assertEqual(acao.call_args.args[2], "confirmar")
        self.assertEqual(
            acao.call_args.args[3]["token_previa"], "token-teste")

    def test_importacao_sem_arquivo_recusa_sem_gravar(self):
        par = self.login_admin()
        with patch.object(base, "supabase", self.fake()):
            resposta = self.client.post(
                reverse("app_admin_importacao_previa"), data={},
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
        self.assertEqual(resposta.status_code, 400)
