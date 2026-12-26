"""Pacote 5 (H07): LGPD completa sem prometer compliance.

Prova tenant em todos os filhos da exportacao, anonimização
sem residuo em texto livre/hash/ator/motivo, rowcount com
rollback, ciencia por versao/revogacao, prazo da solicitacao,
retencao e foto removida com logo preservada.
"""

import hashlib
import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from .dominios.core import imagens, lgpd
from .models_espelho import (
    AulaExperimentalEspelho,
    AvaliacaoFisicaEspelho,
    ExercicioEspelho,
    NotificacaoEspelho,
    PagamentoEspelho,
    TreinoEspelho,
)
from .models_plataforma import (
    AuditoriaPlataforma,
    ConferenciaCadastro,
    ConsentimentoTitular,
    ConviteAcademia,
    ConvitePrimeiroAcesso,
    ImagemArmazenada,
    ItemImportacao,
    LoteImportacao,
    SolicitacaoTitular,
)
from .tests_fase6 import Fase6Base


class ExportacaoTenantTests(Fase6Base):
    def test_filhos_cross_tenant_nao_vazam(self):
        aluno_a = self.dados["a"]["aluno"]
        instrutor_a = self.dados["a"]["instrutor"]
        agora = timezone.now()
        # Mesmo cod_aluno/cod_instrutor, academia errada: e o
        # filho cross-tenant que a auditoria apontou.
        PagamentoEspelho.objects.create(
            aluno_id=aluno_a.cod_aluno, email="cross@exemplo.com",
            valor=999, status="approved", mp_payment_id="mp-cross",
            academia_id=self.academia_b.pk)
        treino_cross = TreinoEspelho.objects.create(
            tipo_treino="CrossTenant", cod_aluno_id=aluno_a.cod_aluno,
            cod_instrutor_id=instrutor_a.cod_instrutor,
            criado_em=agora, academia_id=self.academia_b.pk)
        ExercicioEspelho.objects.create(
            serie=1, exercicio="ExercicioCross",
            cod_treino_id=treino_cross.cod_treino,
            academia_id=self.academia_b.pk)
        AvaliacaoFisicaEspelho.objects.create(
            cod_aluno_id=aluno_a.cod_aluno,
            cod_instrutor_id=instrutor_a.cod_instrutor,
            data_avaliacao="2026-12-20", peso=80, altura="1.80",
            observacoes="AvaliacaoCross",
            academia_id=self.academia_b.pk)
        AulaExperimentalEspelho.objects.create(
            nome="MariaA Silva", email=aluno_a.email,
            cod_instrutor=instrutor_a.cod_instrutor,
            data_aula="2026-12-20", hora_aula="10:00",
            objetivo="AulaCross", criado_em=agora,
            cod_aluno_convertido=aluno_a.cod_aluno,
            academia_id=self.academia_b.pk)
        AulaExperimentalEspelho.objects.create(
            nome="MariaA Silva", email=aluno_a.email,
            cod_instrutor=instrutor_a.cod_instrutor,
            data_aula="2026-12-19", hora_aula="10:00",
            objetivo="AulaPropria", criado_em=agora,
            cod_aluno_convertido=aluno_a.cod_aluno,
            academia_id=self.academia_a.pk)
        dados = lgpd.exportar_titular(
            "aluno", aluno_a.cod_aluno, self.academia_a.pk)
        texto = lgpd.para_json(dados)
        for marcador in ("cross@exemplo.com", "mp-cross",
                         "CrossTenant", "ExercicioCross",
                         "AvaliacaoCross", "AulaCross"):
            self.assertNotIn(marcador, texto)
        self.assertIn("AulaPropria", texto)
        self.assertEqual(len(dados["pagamentos"]), 1)
        self.assertEqual(dados["plano"]["nome"], "Plano a")

    def test_instrutor_exporta_sem_dado_de_outro_e_sem_cross(self):
        instrutor_a = self.dados["a"]["instrutor"]
        AvaliacaoFisicaEspelho.objects.create(
            cod_aluno_id=self.dados["b"]["aluno"].cod_aluno,
            cod_instrutor_id=instrutor_a.cod_instrutor,
            data_avaliacao="2026-12-20", peso=80, altura="1.80",
            observacoes="AvaliacaoCrossInstrutor",
            academia_id=self.academia_b.pk)
        dados = lgpd.exportar_titular(
            "instrutor", instrutor_a.cod_instrutor,
            self.academia_a.pk)
        texto = lgpd.para_json(dados)
        self.assertNotIn("AvaliacaoCrossInstrutor", texto)
        # Aluno vinculado: vinculo sim, nome/contato dele nao.
        self.assertNotIn("MariaA", texto)
        self.assertNotIn("mariaa@exemplo.com", texto)
        self.assertEqual(
            dados["alunos_vinculados"][0]["cod_aluno"],
            self.dados["a"]["aluno"].cod_aluno)

    def test_csv_neutraliza_formula_e_formato_invalido_403(self):
        csv_texto = lgpd.para_csv(
            {"nome": "=2+2", "obs": " @SUM(A1:A2)"})
        self.assertIn("'=2+2", csv_texto)
        self.assertIn("' @SUM", csv_texto)
        client, _ = self.entrar_titular("aluno", "a")
        self.assertEqual(client.get(
            reverse("exportar_meus_dados", args=["xml"])
        ).status_code, 403)
        self.assertEqual(self.client.get(
            reverse("exportar_academia", args=["xml"])
        ).status_code, 403)

    def test_export_sem_token_hash_nem_bytes(self):
        aluno_a = self.dados["a"]["aluno"]
        ConvitePrimeiroAcesso.objects.create(
            academia=self.academia_a, papel="aluno",
            cod_registro=aluno_a.cod_aluno, nome="MariaA Silva",
            email=aluno_a.email, token_hash="a" * 64,
            expira_em=timezone.now() + timedelta(days=7))
        dados = lgpd.exportar_titular(
            "aluno", aluno_a.cod_aluno, self.academia_a.pk)
        texto = lgpd.para_json(dados)
        self.assertNotIn("a" * 64, texto)
        self.assertNotIn("token_hash", texto)


class AnonimizacaoCompletaTests(Fase6Base):
    def _preparar_residuos(self):
        client, usuario = self.entrar_titular("aluno", "a")
        aluno = self.dados["a"]["aluno"]
        instrutor = self.dados["a"]["instrutor"]
        agora = timezone.now()
        NotificacaoEspelho.objects.create(
            destinatario_papel="admin", tipo="teste",
            titulo="MariaA Silva chegou",
            mensagem="Fale com mariaa@exemplo.com",
            ator_papel="aluno", ator_codigo=aluno.cod_aluno,
            ator_nome="MariaA Silva", entidade="aluno",
            entidade_codigo=aluno.cod_aluno, criado_em=agora,
            academia_id=self.academia_a.pk)
        NotificacaoEspelho.objects.create(
            destinatario_papel="aluno",
            destinatario_codigo=aluno.cod_aluno, tipo="teste",
            titulo="Para MariaA", mensagem="oi", criado_em=agora,
            academia_id=self.academia_a.pk)
        AulaExperimentalEspelho.objects.create(
            nome="MariaA Silva", email=aluno.email,
            telefone="51999990000",
            cod_instrutor=instrutor.cod_instrutor,
            data_aula="2026-12-20", hora_aula="10:00",
            objetivo="MariaA quer emagrecer",
            observacoes="ligar para mariaa@exemplo.com",
            criado_em=agora, cod_aluno_convertido=aluno.cod_aluno,
            presenca_registrada_por="MariaA Silva",
            academia_id=self.academia_a.pk)
        ConferenciaCadastro.objects.create(
            academia=self.academia_a, papel="aluno",
            cod_registro=aluno.cod_aluno,
            documento_pendente="doca", telefone_pendente="51",
            email_pendente=aluno.email,
            divergencia="MariaA divergiu",
            completado_por=usuario)
        convite = ConvitePrimeiroAcesso.objects.create(
            academia=self.academia_a, papel="aluno",
            cod_registro=aluno.cod_aluno, nome="MariaA Silva",
            email=aluno.email, token_hash="b" * 64,
            status=ConvitePrimeiroAcesso.Status.ACEITO,
            expira_em=agora + timedelta(days=7),
            aceito_por=usuario)
        ConviteAcademia.objects.create(
            academia=self.academia_a, email=aluno.email,
            papel="admin", token_hash="c" * 64,
            expira_em=agora + timedelta(days=7))
        ConsentimentoTitular.objects.create(
            academia=self.academia_a, usuario=usuario,
            ator_rotulo=usuario.username, papel="aluno",
            cod_registro=aluno.cod_aluno,
            versao=lgpd.versao_textos(), aceito=True,
            origem="onboarding")
        AuditoriaPlataforma.objects.create(
            academia=self.academia_a, ator=usuario,
            ator_rotulo=usuario.username, acao="teste",
            entidade="aluno", entidade_id=str(aluno.cod_aluno),
            detalhes={"nome": "MariaA Silva",
                      "email": aluno.email,
                      "obs": "MariaA Silva ligou"})
        lote = LoteImportacao.objects.create(
            academia=self.academia_a, ator=usuario,
            ator_rotulo=usuario.username,
            arquivo_hash="d" * 64,
            nome_arquivo="alunos-MariaA.csv",
            conferencia={"obs": "MariaA Silva conferida"})
        ItemImportacao.objects.create(
            lote=lote, academia=self.academia_a, entidade="aluno",
            cod_registro=aluno.cod_aluno, codigo_origem="doca",
            dados_iniciais={"nome": "MariaA Silva"})
        # Foto dele e logo da academia.
        for tipo, codigo in (
                (ImagemArmazenada.Tipo.FOTO_ALUNO, aluno.cod_aluno),
                (ImagemArmazenada.Tipo.LOGO, None)):
            ImagemArmazenada.objects.create(
                academia=self.academia_a, tipo=tipo,
                cod_registro=codigo, dados=b"img",
                mime="image/png", largura=10, altura=10,
                tamanho_bytes=3,
                hash_sha256=hashlib.sha256(b"img").hexdigest())
        sessao = SessionStore()
        sessao["user_id"] = usuario.pk
        sessao.save()
        return client, usuario, convite

    def test_anonimiza_sem_residuo_e_preserva_logo(self):
        client, usuario, convite = self._preparar_residuos()
        aluno = self.dados["a"]["aluno"]
        solicitacao, criada = lgpd.solicitar_exclusao(
            self.academia_a, "aluno", aluno.cod_aluno, usuario,
            motivo="Sou MariaA Silva, mariaa@exemplo.com")
        self.assertTrue(criada)
        duplicada, criada = lgpd.solicitar_exclusao(
            self.academia_a, "aluno", aluno.cod_aluno, usuario)
        self.assertFalse(criada)
        self.assertEqual(duplicada.pk, solicitacao.pk)
        decidida = lgpd.decidir_solicitacao(
            self.academia_a, solicitacao.pk, aprovar=True,
            ator=self.admin_a,
            motivo="MariaA Silva confirmou por telefone")
        self.assertEqual(decidida.status, "concluida")
        self.assertNotIn("MariaA", decidida.motivo)
        self.assertNotIn("MariaA", decidida.decisao_motivo)
        self.assertIsNone(decidida.solicitante_id)
        aluno.refresh_from_db()
        self.assertEqual(aluno.nome, "Titular anonimizado")
        textos = json.dumps({
            "notificacoes": list(NotificacaoEspelho.objects.filter(
                academia_id=self.academia_a.pk).values(
                    "titulo", "mensagem", "ator_nome")),
            "aulas": list(AulaExperimentalEspelho.objects.filter(
                academia_id=self.academia_a.pk).values(
                    "nome", "email", "telefone", "objetivo",
                    "observacoes", "presenca_registrada_por")),
            "consentimentos": list(
                ConsentimentoTitular.objects.filter(
                    academia=self.academia_a).values(
                        "ator_rotulo", "usuario_id")),
            "auditoria": list(AuditoriaPlataforma.objects.filter(
                academia=self.academia_a).values(
                    "ator_rotulo", "detalhes", "ator_id")),
            "lotes": list(LoteImportacao.objects.filter(
                academia=self.academia_a).values(
                    "ator_rotulo", "nome_arquivo", "conferencia")),
            "itens": list(ItemImportacao.objects.filter(
                academia=self.academia_a).values(
                    "codigo_origem", "dados_iniciais")),
        }, default=str)
        for marcador in ("MariaA", "mariaa@exemplo.com",
                         usuario.username):
            self.assertNotIn(marcador, textos)
        convite.refresh_from_db()
        self.assertNotEqual(convite.token_hash, "b" * 64)
        self.assertEqual(convite.nome, "")
        self.assertIsNone(convite.aceito_por_id)
        conferencia = ConferenciaCadastro.objects.get(
            academia=self.academia_a)
        self.assertEqual(conferencia.documento_pendente, "")
        self.assertIsNone(conferencia.completado_por_id)
        self.assertFalse(ImagemArmazenada.objects.filter(
            academia=self.academia_a,
            tipo=ImagemArmazenada.Tipo.FOTO_ALUNO).exists())
        self.assertTrue(ImagemArmazenada.objects.filter(
            academia=self.academia_a,
            tipo=ImagemArmazenada.Tipo.LOGO).exists())
        usuario.refresh_from_db()
        self.assertFalse(usuario.is_active)
        self.assertTrue(usuario.password.startswith("!"))
        from django.contrib.sessions.models import Session
        self.assertFalse(any(
            str(s.get_decoded().get("user_id")) == str(usuario.pk)
            for s in Session.objects.all()))
        conclusao = AuditoriaPlataforma.objects.get(
            academia=self.academia_a,
            acao="lgpd_exclusao_concluida")
        self.assertEqual(
            conclusao.detalhes["contagens_anonimizacao"]
            ["cadastro"], 1)
        self.assertIn("prazo_resposta", conclusao.detalhes)
        # Outra academia intacta.
        outro = self.dados["b"]["aluno"]
        outro.refresh_from_db()
        self.assertEqual(outro.nome, "MariaB")

    def test_foto_nao_removida_desfaz_tudo(self):
        _client, usuario, _convite = self._preparar_residuos()
        aluno = self.dados["a"]["aluno"]
        solicitacao, _ = lgpd.solicitar_exclusao(
            self.academia_a, "aluno", aluno.cod_aluno, usuario)
        with patch.object(imagens, "remover_sem_aviso",
                          return_value=False):
            with self.assertRaises(lgpd.ErroLgpd):
                lgpd.decidir_solicitacao(
                    self.academia_a, solicitacao.pk, aprovar=True,
                    ator=self.admin_a)
        solicitacao.refresh_from_db()
        self.assertEqual(solicitacao.status, "pendente")
        aluno.refresh_from_db()
        self.assertEqual(aluno.nome, "MariaA")
        usuario.refresh_from_db()
        self.assertTrue(usuario.is_active)

    def test_instrutor_anonimizado_sem_residuo(self):
        _client, usuario = self.entrar_titular("instrutor", "a")
        instrutor = self.dados["a"]["instrutor"]
        NotificacaoEspelho.objects.create(
            destinatario_papel="admin", tipo="teste",
            titulo="Igor A avaliou", mensagem="oi",
            ator_papel="instrutor",
            ator_codigo=instrutor.cod_instrutor,
            ator_nome="Igor A", criado_em=timezone.now(),
            academia_id=self.academia_a.pk)
        solicitacao, _ = lgpd.solicitar_exclusao(
            self.academia_a, "instrutor",
            instrutor.cod_instrutor, usuario,
            motivo="Igor A pediu")
        lgpd.decidir_solicitacao(
            self.academia_a, solicitacao.pk, aprovar=True,
            ator=self.admin_a)
        instrutor.refresh_from_db()
        self.assertEqual(instrutor.nome, "Titular anonimizado")
        self.assertFalse(instrutor.status)
        self.assertFalse(NotificacaoEspelho.objects.filter(
            academia_id=self.academia_a.pk,
            titulo__contains="Igor").exists())


class CienciaPrazoRetencaoTests(Fase6Base):
    def test_revogacao_governa_e_versao_nova_pede_de_novo(self):
        usuario = get_user_model().objects.create_user(
            "titular-ciencia", password="x")
        aluno = self.dados["a"]["aluno"]
        args = dict(academia_id=self.academia_a.pk, papel="aluno",
                    cod_registro=aluno.cod_aluno)
        lgpd.registrar_consentimento(
            usuario, "onboarding", **args)
        lgpd.registrar_consentimento(
            usuario, "onboarding", **args)
        self.assertEqual(ConsentimentoTitular.objects.count(), 1)
        self.assertIsNotNone(lgpd.ciencia_vigente(
            usuario_id=usuario.pk, **args))
        lgpd.registrar_consentimento(
            usuario, "onboarding", aceito=False, **args)
        self.assertIsNone(lgpd.ciencia_vigente(
            usuario_id=usuario.pk, **args))
        with override_settings(ERP_PRIVACIDADE_VERSAO="2099-01-01.1"):
            self.assertIsNone(lgpd.ciencia_vigente(
                usuario_id=usuario.pk, **args))
            registro = lgpd.registrar_consentimento(
                usuario, "onboarding", **args)
            self.assertEqual(registro.versao, "2099-01-01.1")

    def test_prazo_vencido_derivado_e_na_tela_admin(self):
        client, usuario = self.entrar_titular("aluno", "a")
        aluno = self.dados["a"]["aluno"]
        solicitacao, _ = lgpd.solicitar_exclusao(
            self.academia_a, "aluno", aluno.cod_aluno, usuario)
        SolicitacaoTitular.objects.filter(
            pk=solicitacao.pk).update(
                criado_em=timezone.now() - timedelta(days=30))
        solicitacao.refresh_from_db()
        self.assertTrue(lgpd.solicitacao_vencida(solicitacao))
        resposta = self.client.get(reverse("meus_dados"))
        self.assertContains(resposta, "prazo vencido")
        self.assertContains(resposta, "prazo operacional")

    def test_retencao_limpa_antigos_sem_apagar_prova(self):
        antiga = timezone.now() - timedelta(days=4000)
        solicitacao = SolicitacaoTitular.objects.create(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.dados["a"]["aluno"].cod_aluno,
            status=SolicitacaoTitular.Status.CONCLUIDA,
            motivo="MariaA pediu", decisao_motivo="feito MariaA",
            decidido_em=antiga, concluido_em=antiga)
        lote = LoteImportacao.objects.create(
            academia=self.academia_a, arquivo_hash="e" * 64,
            nome_arquivo="MariaA.csv", ator_rotulo="admin-a",
            conferencia={"obs": "MariaA"})
        LoteImportacao.objects.filter(pk=lote.pk).update(
            criado_em=antiga)
        item = ItemImportacao.objects.create(
            lote=lote, academia=self.academia_a, entidade="aluno",
            cod_registro=self.dados["a"]["aluno"].cod_aluno,
            dados_iniciais={"nome": "MariaA"})
        conferencia = ConferenciaCadastro.objects.create(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.dados["a"]["aluno"].cod_aluno,
            estado=ConferenciaCadastro.Estado.VALIDADO,
            documento_pendente="doca", divergencia="MariaA")
        ConferenciaCadastro.objects.filter(
            pk=conferencia.pk).update(atualizado_em=antiga)
        ConvitePrimeiroAcesso.objects.create(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.dados["a"]["aluno"].cod_aluno,
            nome="MariaA", email="mariaa@exemplo.com",
            token_hash="f" * 64,
            status=ConvitePrimeiroAcesso.Status.ACEITO,
            expira_em=antiga)
        saida = StringIO()
        call_command("retencao_dados", stdout=saida)
        self.assertIn("Dry-run", saida.getvalue())
        self.assertTrue(ConvitePrimeiroAcesso.objects.filter(
            token_hash="f" * 64).exists())
        saida = StringIO()
        call_command("retencao_dados", "--aplicar", stdout=saida)
        self.assertFalse(ConvitePrimeiroAcesso.objects.filter(
            token_hash="f" * 64).exists())
        solicitacao.refresh_from_db()
        self.assertEqual(solicitacao.motivo, "")
        self.assertEqual(solicitacao.decisao_motivo, "")
        lote.refresh_from_db()
        self.assertEqual(lote.nome_arquivo, "")
        item.refresh_from_db()
        self.assertEqual(item.dados_iniciais, {})
        conferencia.refresh_from_db()
        self.assertEqual(conferencia.documento_pendente, "")
        # Prova retida: solicitacao continua existindo.
        self.assertTrue(SolicitacaoTitular.objects.filter(
            pk=solicitacao.pk).exists())
