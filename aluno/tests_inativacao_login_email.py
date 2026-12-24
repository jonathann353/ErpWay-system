"""Inativacao/reativacao: login generico + trilha de avisos.

Caso do Jonathan: admin inativou o aluno, o instrutor nao foi
avisado e o login dizia "autenticado, mas nao vinculado",
confirmando a senha e expondo o estado interno. Agora a recusa
de login e unica e a transicao avisa instrutor no sistema e
aluno/instrutor por e-mail, sem duplicar ao salvar de novo.
"""

from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.hashers import make_password
from django.core import mail
from django.core.cache import cache
from django.test import SimpleTestCase

from aluno.dominios.academia import servicos as servicos_academia
from aluno.dominios.contas import avisos_email, servicos as servicos_contas
from aluno.dominios.core import base
from aluno.dominios.core.servicos import ContextoOperacao, ErroDominio
from aluno.tests_b02 import EMAIL_TESTE

SENHA = "Senha-Forte-2026!"


def _usuario(**extra):
    dados = {
        "id": 10, "username": "maria.aluna",
        "password": make_password(SENHA), "email": "maria@exemplo.com",
        "is_active": True, "is_superuser": False, "is_staff": False,
    }
    dados.update(extra)
    return dados


class LoginGenericoTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def _tentar(self, usuario, username="maria.aluna", senha=SENHA,
                vinculo=None, instrutores=(), alunos=(),
                operante=True):
        with patch.object(
                servicos_contas.leituras_orm,
                "usuario_por_username",
                lambda nome, fallback: usuario), \
                patch.object(servicos_contas, "_vinculo_admin",
                             lambda user_id: vinculo), \
                patch.object(
                    servicos_contas.leituras_orm,
                    "registros_por_id_auth",
                    lambda papel, user_id, fallback: (
                        list(instrutores) if papel == "instrutor"
                        else list(alunos))), \
                patch.object(servicos_contas, "_academia_operante",
                             lambda academia_id: operante), \
                patch.object(servicos_contas, "_dados_tenant",
                             lambda registro: {}):
            return servicos_contas.autenticar(
                username, senha, "127.0.0.1")

    def _recusa(self, *args, **kwargs):
        with self.assertRaises(ErroDominio) as ctx:
            self._tentar(*args, **kwargs)
        erro = ctx.exception
        self.assertEqual(
            erro.mensagem, servicos_contas.LOGIN_ERRO_GENERICO)
        self.assertTrue(erro.dados.get("limpar_sessao"))
        for vazamento in ("vinculado", "inativo", "suspensa",
                          "cancelada", "mais de um", "autenticado"):
            self.assertNotIn(vazamento, erro.mensagem)
        return erro

    def test_matriz_de_recusas_mesma_mensagem(self):
        academia_suspensa = SimpleNamespace(
            pk=1, nome="Academia A", operante=False,
            status="suspensa")
        casos = [
            ("inexistente", dict(usuario={})),
            ("senha errada", dict(
                usuario=_usuario(), senha="errada")),
            ("conta inativa", dict(
                usuario=_usuario(is_active=False))),
            ("sem vinculo", dict(usuario=_usuario())),
            ("aluno inativo", dict(
                usuario=_usuario(),
                alunos=[{"cod_aluno": 5, "status": "false",
                         "academia_id": 1}])),
            ("instrutor inativo", dict(
                usuario=_usuario(),
                instrutores=[{"cod_instrutor": 2, "status": False,
                              "academia_id": 1}])),
            ("duplicado", dict(
                usuario=_usuario(),
                alunos=[{"cod_aluno": 5, "status": "true",
                         "academia_id": 1},
                        {"cod_aluno": 6, "status": "true",
                         "academia_id": 1}])),
            ("academia suspensa aluno", dict(
                usuario=_usuario(), operante=False,
                alunos=[{"cod_aluno": 5, "status": "true",
                         "academia_id": 1}])),
            ("admin academia suspensa", dict(
                usuario=_usuario(),
                vinculo=SimpleNamespace(academia=academia_suspensa))),
        ]
        for nome, kwargs in casos:
            with self.subTest(caso=nome):
                cache.clear()
                self._recusa(**kwargs)

    def test_dono_no_login_da_academia_recusa_generica(self):
        with patch.object(
                servicos_contas.autenticacao,
                "eh_dono_plataforma", lambda username: True):
            self._recusa(_usuario())

    def test_recusa_conta_na_trava_e_sucesso_limpa(self):
        for _ in range(2):
            self._recusa(_usuario())  # sem vinculo
        chave = servicos_contas._login_chave_tentativas(
            "127.0.0.1", "maria.aluna")
        self.assertEqual(cache.get(chave), 2)
        resultado = self._tentar(
            _usuario(),
            alunos=[{"cod_aluno": 5, "status": "true",
                     "academia_id": 1}])
        self.assertEqual(resultado.dados["sessao"]["papel"], "aluno")
        self.assertIsNone(cache.get(chave))


@EMAIL_TESTE
class TransicaoStatusTests(SimpleTestCase):
    def _contexto(self, papel="admin", codigo=None):
        chamadas = []
        contexto = ContextoOperacao(
            academia=SimpleNamespace(
                pk=1, nome="Academia A",
                limite_alunos_ativos=None),
            ator=(papel, codigo, "Administração"),
            notificar=lambda *a, **k: chamadas.append((a, k)))
        return contexto, chamadas

    def _editar_aluno(self, antes_status, novo_status,
                      motivo="pendência financeira"):
        contexto, chamadas = self._contexto()
        antes = {
            "nome": "Maria", "sobrenome": "Silva",
            "email": "maria@exemplo.com", "status": antes_status,
            "Cod_instrutor": 2, "Cod_plano": 1, "ID_auth": 10,
        }
        with patch.object(base, "_linha", return_value=antes), \
                patch.object(
                    servicos_academia.escritas_orm,
                    "atualizar_aluno", lambda *a, **k: 1):
            resultado = servicos_academia.editar_aluno(
                contexto, 5,
                {"nome": "Maria", "status": novo_status,
                 "motivo_status": motivo},
                True, False, lambda *a, **k: None)
        return resultado, chamadas

    def test_inativar_aluno_avisa_instrutor_e_email_aluno(self):
        resultado, chamadas = self._editar_aluno("true", "Inativo")
        self.assertEqual(len(chamadas), 1)
        destinatarios, tipo = chamadas[0][0][0], chamadas[0][0][1]
        self.assertEqual(tipo, "aluno_inativado")
        self.assertIn(("instrutor", 2), destinatarios)
        self.assertIn(("aluno", 5), destinatarios)
        self.assertNotIn(("admin", None), destinatarios)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["maria@exemplo.com"])
        self.assertIn("inativado", mail.outbox[0].subject)
        self.assertIn("pendência financeira", mail.outbox[0].body)
        self.assertIn("regularizar", mail.outbox[0].body)
        self.assertIn("Aviso de cadastro inativado enviado",
                      resultado.mensagem)

    def test_reativar_aluno_avisa_e_salvar_de_novo_nao_duplica(self):
        resultado, chamadas = self._editar_aluno("false", "Ativo")
        self.assertEqual(chamadas[0][0][1], "aluno_reativado")
        self.assertIn(("instrutor", 2), chamadas[0][0][0])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("reativado", mail.outbox[0].subject)
        # Mesmo status de novo: sem transicao, sem e-mail novo.
        _resultado, chamadas2 = self._editar_aluno("true", "Ativo")
        self.assertEqual(len(mail.outbox), 1)
        tipos = [a[1] for a, _k in chamadas2]
        self.assertNotIn("aluno_reativado", tipos)
        self.assertNotIn("aluno_inativado", tipos)

    def test_falha_email_aparece_sem_desfazer_status(self):
        with patch.object(avisos_email, "send_mail",
                          side_effect=RuntimeError("recusou")):
            resultado, chamadas = self._editar_aluno(
                "true", "Inativo")
        self.assertEqual(resultado.dados["nivel"], "warning")
        self.assertIn("Aluno atualizado com sucesso",
                      resultado.mensagem)
        self.assertIn("Aviso por e-mail pendente",
                      resultado.mensagem)
        self.assertEqual(chamadas[0][0][1], "aluno_inativado")

    def test_inativar_instrutor_email_e_reativar(self):
        contexto, chamadas = self._contexto()
        antes = {
            "nome": "Igor", "sobrenome": "Almeida",
            "email": "igor@exemplo.com", "status": True,
            "ID_auth": 11,
        }
        with patch.object(base, "_linha", return_value=antes), \
                patch.object(
                    servicos_academia.escritas_orm,
                    "atualizar_instrutor", lambda *a, **k: 1):
            resultado = servicos_academia.editar_instrutor(
                contexto, 2,
                {"nome": "Igor", "status": "Inativo",
                 "motivo_status": "afastamento combinado"},
                lambda *a, **k: None)
        self.assertEqual(chamadas[0][0][1], "instrutor_inativado")
        self.assertEqual(mail.outbox[0].to, ["igor@exemplo.com"])
        self.assertIn("afastamento combinado", mail.outbox[0].body)
        self.assertIn("Aviso de cadastro inativado enviado",
                      resultado.mensagem)

    def test_trilha_inadimplencia_avisa_admin_instrutor_aluno(self):
        # Futura inativacao automatica: mesma trilha, ator sistema.
        contexto, chamadas = self._contexto("sistema", None)
        aviso = servicos_academia._avisar_transicao_status(
            contexto, "aluno", 5,
            {"nome": "Maria", "email": "maria@exemplo.com",
             "status": "true", "Cod_instrutor": 2},
            {"status": False},
            origem="inadimplencia")
        destinatarios = chamadas[0][0][0]
        self.assertIn(("admin", None), destinatarios)
        self.assertIn(("instrutor", 2), destinatarios)
        self.assertIn("pendência financeira", mail.outbox[0].body)
        self.assertEqual(aviso[0], "success")
