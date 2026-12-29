"""Cadastro e Conferencia no app (aluno e instrutor).

Meu cadastro segue o formato do modal web, com os campos de
cada papel e o checkbox de ciencia de privacidade/termos (ja
dada volta marcada e nao e pedida de novo). Configuracao ganha
Conferencia: exportar meus dados, solicitar exclusao e as
pendencias (do aluno, para corrigir em Meus dados; dos alunos
dele, para o instrutor dar OK/sinalizar/avisar, como no web).
"""

import json
from unittest.mock import patch

from django.urls import reverse

from aluno.dominios.core import base, lgpd
from aluno.models_plataforma import (
    ConferenciaCadastro, ConsentimentoTitular, SolicitacaoTitular)

from .tests_app_instrutor import AppInstrutorBase


class AppCadastroAlunoTests(AppInstrutorBase):
    def test_eu_traz_cadastro_formato_modal_com_ciencia(self):
        par = self.login()
        with patch.object(base, "supabase", self.fake()):
            eu = self.get_token("app_eu", par["access_token"]).json()
        cadastro = eu["cadastro"]
        for campo in ("nome", "sobrenome", "documento_mascarado",
                      "data_nascimento", "sexo", "telefone",
                      "email", "faltantes", "ciencia"):
            self.assertIn(campo, cadastro)
        # CPF nunca inteiro no app; ciencia pendente no inicio.
        self.assertNotIn("12345678901", json.dumps(cadastro))
        self.assertFalse(cadastro["ciencia"]["dada"])
        self.assertTrue(cadastro["ciencia"]["versao_atual"])

    def test_salvar_sem_ciencia_recusa_e_com_ciencia_registra(self):
        par = self.login()
        corpo = {
            "nome": self.aluno_a.nome, "sobrenome": "Teste",
            "telefone": "51 99999-0000",
            "email": "mariaa@exemplo.com",
        }
        with patch.object(base, "supabase", self.fake()):
            sem = self.post_json(
                "app_eu_cadastro", corpo, token=par["access_token"])
            self.assertEqual(sem.status_code, 400, sem.content)
            self.assertIn("Politica de Privacidade",
                          sem.json()["erro"])
            com = self.post_json(
                "app_eu_cadastro",
                {**corpo, "ciencia_privacidade": True},
                token=par["access_token"])
        self.assertEqual(com.status_code, 200, com.content)
        self.assertTrue(com.json()["cadastro"]["ciencia"]["dada"])
        # Ciencia registrada uma vez, na versao atual.
        self.assertEqual(
            ConsentimentoTitular.objects.filter(
                usuario=self.usuario_aluno, papel="aluno",
                aceito=True).count(), 1)
        # Salvar de novo sem marcar nao pede ciencia outra vez
        # (checkbox volta marcado e desabilitado no app).
        with patch.object(base, "supabase", self.fake()):
            de_novo = self.post_json(
                "app_eu_cadastro", corpo, token=par["access_token"])
        self.assertEqual(de_novo.status_code, 200, de_novo.content)
        self.assertEqual(
            ConsentimentoTitular.objects.filter(
                usuario=self.usuario_aluno, papel="aluno",
                aceito=True).count(), 1)

    def test_telefone_novo_fica_pendente_de_validacao(self):
        # Regra do modal web: sensivel novo so vale depois da
        # validacao da administracao.
        par = self.login()
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_json(
                "app_eu_cadastro",
                {"nome": self.aluno_a.nome,
                 "telefone": "51 98888-1111",
                 "email": "mariaa@exemplo.com",
                 "ciencia_privacidade": True},
                token=par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        cadastro = resposta.json()["cadastro"]
        self.assertIn("telefone", cadastro["pendentes_validacao"])
        conferencia = ConferenciaCadastro.objects.get(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.aluno_a.cod_aluno)
        self.assertEqual(
            conferencia.telefone_pendente, "51 98888-1111")

    def test_conferencia_aluno_pendencias_exportar_excluir(self):
        par = self.login()
        with patch.object(base, "supabase", self.fake()):
            dados = self.get_token(
                "app_conferencia", par["access_token"]).json()
            self.assertIn("cadastro", dados)
            self.assertEqual(dados["solicitacoes"], [])
            self.assertTrue(dados["lgpd_disponivel"])
            exportado = self.client.get(
                reverse("app_conferencia_exportar")
                + "?formato=json",
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
            self.assertEqual(
                exportado.status_code, 200, exportado.content)
            self.assertIn("attachment",
                          exportado["Content-Disposition"])
            conteudo = json.loads(exportado.content)
            self.assertIn("cadastro", json.dumps(conteudo).lower())
            csv = self.client.get(
                reverse("app_conferencia_exportar") + "?formato=csv",
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
            self.assertEqual(csv.status_code, 200)
            self.assertIn(b"secao;campo;valor", csv.content)
            pedido = self.post_json(
                "app_conferencia_exclusao",
                {"motivo": "teste"}, token=par["access_token"])
            repetido = self.post_json(
                "app_conferencia_exclusao", {},
                token=par["access_token"])
        self.assertEqual(pedido.status_code, 200, pedido.content)
        self.assertTrue(pedido.json()["criada"])
        self.assertFalse(repetido.json()["criada"])
        self.assertEqual(
            SolicitacaoTitular.objects.filter(
                academia=self.academia_a, papel="aluno",
                cod_registro=self.aluno_a.cod_aluno,
                status="pendente").count(), 1)
        # Nada apagado: pedido aguarda a administracao.
        self.aluno_a.refresh_from_db()
        self.assertTrue(self.aluno_a.nome)

    def test_conferencia_sem_token_e_papel_errado_recusados(self):
        self.assertEqual(
            self.client.get(
                reverse("app_conferencia")).status_code, 401)
        instrutor = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()):
            self.assertEqual(
                self.get_token(
                    "app_conferencia",
                    instrutor["access_token"]).status_code, 403)


class AppCadastroInstrutorTests(AppInstrutorBase):
    def test_eu_traz_cadastro_do_instrutor_com_ciencia(self):
        par = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()):
            eu = self.get_token(
                "app_instrutor_eu", par["access_token"]).json()
        cadastro = eu["cadastro"]
        for campo in ("nome", "sobrenome", "num_confef", "funcao",
                      "telefone", "email", "ciencia"):
            self.assertIn(campo, cadastro)
        self.assertFalse(cadastro["ciencia"]["dada"])

    def test_salvar_cadastro_instrutor_com_ciencia(self):
        par = self.login_instrutor()
        instrutor = self.dados["a"]["instrutor"]
        with patch.object(base, "supabase", self.fake()):
            sem = self.post_json(
                "app_instrutor_eu_cadastro",
                {"nome": instrutor.nome,
                 "telefone": instrutor.telefone or "51 97777-0000",
                 "email": instrutor.email or "igor@exemplo.com"},
                token=par["access_token"])
            self.assertEqual(sem.status_code, 400, sem.content)
            com = self.post_json(
                "app_instrutor_eu_cadastro",
                {"nome": instrutor.nome, "funcao": "Musculação",
                 "telefone": instrutor.telefone or "51 97777-0000",
                 "email": instrutor.email or "igor@exemplo.com",
                 "ciencia_privacidade": True},
                token=par["access_token"])
        self.assertEqual(com.status_code, 200, com.content)
        self.assertTrue(com.json()["cadastro"]["ciencia"]["dada"])
        self.assertEqual(
            com.json()["cadastro"]["funcao"], "Musculação")

    def test_conferencia_instrutor_fila_e_acoes(self):
        # Aluno dele completou: aguarda OK do instrutor.
        ConferenciaCadastro.objects.create(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.aluno_a.cod_aluno,
            estado=ConferenciaCadastro.Estado.COMPLETADO,
            campos_pendentes=[])
        # Aluno de outra academia/instrutor nao entra na fila.
        ConferenciaCadastro.objects.create(
            academia=self.academia_b, papel="aluno",
            cod_registro=self.dados["b"]["aluno"].cod_aluno,
            estado=ConferenciaCadastro.Estado.COMPLETADO,
            campos_pendentes=[])
        par = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()):
            dados = self.get_token(
                "app_instrutor_conferencia",
                par["access_token"]).json()
            codigos = [item["cod_aluno"] for item in dados["fila"]]
            self.assertEqual(codigos, [self.aluno_a.cod_aluno])
            self.assertNotIn(
                "12345678901", json.dumps(dados["fila"]))
            ok = self.post_json(
                "app_instrutor_conferencia_acao",
                {"acao": "ok", "cod_aluno": self.aluno_a.cod_aluno},
                token=par["access_token"])
        self.assertEqual(ok.status_code, 200, ok.content)
        conferencia = ConferenciaCadastro.objects.get(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.aluno_a.cod_aluno)
        self.assertEqual(
            conferencia.estado,
            ConferenciaCadastro.Estado.OK_INSTRUTOR)

    def test_conferencia_instrutor_exportar_e_excluir(self):
        par = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()):
            exportado = self.client.get(
                reverse("app_instrutor_conferencia_exportar")
                + "?formato=json",
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
            self.assertEqual(
                exportado.status_code, 200, exportado.content)
            pedido = self.post_json(
                "app_instrutor_conferencia_exclusao", {},
                token=par["access_token"])
        self.assertEqual(pedido.status_code, 200, pedido.content)
        self.assertTrue(pedido.json()["criada"])
        self.assertEqual(
            SolicitacaoTitular.objects.filter(
                academia=self.academia_a, papel="instrutor",
                status="pendente").count(), 1)

    def test_telas_do_app_tem_cadastro_e_conferencia(self):
        # Contrato da tela: formato do modal web (campos em
        # grade, checkbox de ciencia) e opcao Conferencia nas
        # configuracoes dos dois papeis, com os tres cards.
        from pathlib import Path
        base_dir = Path(__file__).resolve().parent.parent
        cadastro = (base_dir / "app/src/screens"
                    / "CadastroForm.tsx").read_text(
                        encoding="utf-8")
        for trecho in ("Política de Privacidade", "Termos de Uso",
                       "ciencia", "Salvar cadastro",
                       "Pular por agora"):
            self.assertIn(trecho, cadastro)
        conferencia = (base_dir / "app/src/screens"
                       / "ConferenciaScreen.tsx").read_text(
                           encoding="utf-8")
        for trecho in ("Exportar meus dados",
                       "Solicitar exclusão", "Pendências"):
            self.assertIn(trecho, conferencia)
        for arquivo in ("MaisScreen.tsx", "InstrutorScreens.tsx"):
            texto = (base_dir / "app/src/screens"
                     / arquivo).read_text(encoding="utf-8")
            self.assertIn("Conferência", texto, arquivo)
        self.assertTrue(lgpd.versao_textos())
