import json
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings

from aluno.dominios.core import push


class PushTests(SimpleTestCase):
    def test_registro_valida_papel_plataforma_e_token(self):
        self.assertFalse(push.registrar(1, "dono", 1, "android", "x" * 30))
        self.assertFalse(push.registrar(1, "aluno", 1, "web", "x" * 30))
        self.assertFalse(push.registrar(1, "aluno", 1, "android", "curto"))
        with patch.object(push, "_modelo") as modelo:
            self.assertTrue(push.registrar(
                1, "aluno", 7, "android", "t" * 30))
            kwargs = modelo.return_value.objects.update_or_create.call_args.kwargs
            self.assertEqual(kwargs["defaults"]["codigo"], 7)
            self.assertEqual(kwargs["defaults"]["academia_id"], 1)

    @override_settings(FIREBASE_SERVICE_ACCOUNT_JSON="")
    def test_sem_credencial_nao_envia_nem_quebra(self):
        self.assertEqual(push.enviar_linhas(1, [{
            "destinatario_papel": "aluno",
            "destinatario_codigo": 7, "titulo": "Oi",
        }]), 0)

    def test_envia_admin_e_instrutor_e_desliga_token_morto(self):
        aparelho = Mock(token="t" * 30, ativo=True)
        conta = {"project_id": "p", "client_email": "e", "private_key": "k"}
        resposta = Mock(status_code=404)
        with patch.object(push, "_conta_servico", return_value=conta), \
                patch.object(push, "_token_acesso", return_value="a"), \
                patch.object(push, "_modelo") as modelo, \
                patch.object(push.requests, "post", return_value=resposta) as post:
            modelo.return_value.objects.filter.return_value = [aparelho]
            enviados = push.enviar_linhas(1, [
                {"destinatario_papel": "admin",
                 "destinatario_codigo": None, "titulo": "Admin"},
                {"destinatario_papel": "instrutor",
                 "destinatario_codigo": 3, "titulo": "Treino",
                 "mensagem": "Confira", "tipo": "treino_novo"},
            ])
        self.assertEqual(enviados, 0)
        # Admin (destinatario unico) e instrutor: um envio cada.
        self.assertEqual(post.call_count, 2)
        self.assertFalse(aparelho.ativo)
        corpo = post.call_args.kwargs["json"]["message"]
        self.assertEqual(corpo["data"]["abrir"], "avisos")
        # Canal que o app cria e declara como padrao: sem ele o
        # Android pode esconder o aviso com o app fechado.
        self.assertEqual(
            corpo["android"]["notification"]["channel_id"], "avisos")
        self.assertEqual(corpo["data"]["channelId"], "avisos")
        self.assertEqual(corpo["data"]["title"], "Treino")

    def _chave_real(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        chave = rsa.generate_private_key(
            public_exponent=65537, key_size=2048)
        return chave.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()).decode()

    def test_credencial_colada_com_codificacao_dupla(self):
        pem = self._chave_real()
        bruto = json.dumps(json.dumps({
            "project_id": "p", "client_email": "e",
            "private_key": pem}))
        with override_settings(FIREBASE_SERVICE_ACCOUNT_JSON=bruto):
            conta = push._conta_servico()
        self.assertEqual(conta["project_id"], "p")
        self.assertEqual(conta["private_key"], pem)

    def test_chave_colada_sem_quebras_nao_da_invalidkey(self):
        # Colagem pelo celular/painel troca as quebras do PEM por
        # espacos ou "\\n" literal: era o InvalidKeyError do log.
        pem = self._chave_real()
        for deformada in (pem.replace("\n", " "),
                          pem.replace("\n", "\\n"),
                          pem.replace("\n", "")):
            bruto = json.dumps({
                "project_id": "p", "client_email": "e",
                "private_key": deformada})
            with override_settings(
                    FIREBASE_SERVICE_ACCOUNT_JSON=bruto):
                conta = push._conta_servico()
            self.assertIsNotNone(conta)
            self.assertEqual(conta["private_key"], pem)

    def test_chave_truncada_loga_motivo_sem_quebrar(self):
        pem = self._chave_real()
        bruto = json.dumps({
            "project_id": "p", "client_email": "e",
            "private_key": pem[:len(pem) // 2]})
        with override_settings(FIREBASE_SERVICE_ACCOUNT_JSON=bruto):
            with self.assertLogs("aluno.dominios.core.push",
                                 level="ERROR") as registro:
                self.assertIsNone(push._conta_servico())
        self.assertIn("truncada", "\n".join(registro.output))

    @override_settings(FIREBASE_SERVICE_ACCOUNT_JSON="")
    def test_sem_credencial_deixa_log_visivel(self):
        # Sem log de entrada, "nenhuma linha Push" nao distingue
        # credencial ausente de notificacao nao gerada.
        with self.assertLogs("aluno.dominios.core.push",
                             level="INFO") as registro:
            push.enviar_linhas(1, [{
                "destinatario_papel": "aluno",
                "destinatario_codigo": 7, "titulo": "Oi"}])
        texto = "\n".join(registro.output)
        self.assertIn("Push: 1 notificacao", texto)
        self.assertIn("FIREBASE_SERVICE_ACCOUNT_JSON", texto)
