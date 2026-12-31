"""Pacote 1 da auditoria: C01 sessões + H01/H02 isolamento.

Matriz do pacote:
1. Sessão no banco sobrevive a novo processo/worker; logout
   (flush) invalida; pré-migration degrada para cookie assinado.
2. Falha transitória na introspecção não desliga o tenant nem
   vira cache permanente de "sem coluna".
3. Erro de tenant na escrita não chama o fallback Supabase.
4. Admin da academia A marcando notificações lidas (fallback)
   não toca nas da academia B.
"""

from unittest.mock import MagicMock, patch

from django.db import OperationalError, connection
from django.test import SimpleTestCase, TestCase, override_settings

from erpway import session_backend
from erpway.database_router import PlataformaRouter

from .dominios.core import schema, servicos_notificacoes, tenant
from .dominios.core.escritas_orm import base as escritas_base
from .dominios.core.leituras_orm import base as leituras_base
from .management.commands.preparar_migrations_fase1 import (
    COLUNAS_0003, COLUNAS_INTERNAS_ATUAIS, MIGRATIONS_ALUNO,
    MIGRATIONS_ATE_0013,
    TABELAS_DOMINIO_TENANT, TABELAS_INTERNAS, TABELAS_PLATAFORMA,
    TABELAS_VIVAS, classificar,
)


class SessoesBancoTests(TestCase):
    def setUp(self):
        session_backend._tabela_confirmada.clear()

    def tearDown(self):
        session_backend._tabela_confirmada.clear()

    def test_sessao_no_banco_sobrevive_a_outro_worker_e_logout(self):
        # Tabela django_session existe no banco de teste (default).
        store = session_backend.SessionStore()
        store["papel"] = "admin"
        store["academia_id"] = 7
        store.create()
        chave = store.session_key
        self.assertTrue(chave)
        # "Outro worker": instância nova, só com a chave do cookie.
        outro = session_backend.SessionStore(chave)
        dados = outro.load()
        self.assertEqual(dados.get("papel"), "admin")
        self.assertEqual(dados.get("academia_id"), 7)
        outro.flush()
        depois = session_backend.SessionStore(chave).load()
        self.assertEqual(depois, {})

    def test_pre_migration_degrada_cookie_assinado_sem_quebrar(self):
        with patch.object(schema, "estado_tabelas",
                          return_value=schema.AUSENTE):
            store = session_backend.SessionStore()
            store["papel"] = "aluno"
            store.create()
            store.save()
            chave = store.session_key
            self.assertTrue(chave)
            dados = session_backend.SessionStore(chave).load()
            self.assertEqual(dados.get("papel"), "aluno")
        # Ausência não vira cache: tabela confirmada depois assume.
        self.assertEqual(session_backend._tabela_confirmada, {})

    def test_router_sessao_e_imagem_para_erp(self):
        from django.contrib.sessions.models import Session

        from .models_plataforma import ImagemArmazenada

        router = PlataformaRouter()
        bancos = {
            "default": {"ENGINE": "django.db.backends.sqlite3"},
            "erp": {"ENGINE": "django.db.backends.postgresql"},
        }
        with override_settings(DATABASES=bancos):
            self.assertEqual(router.db_for_read(Session), "erp")
            self.assertEqual(router.db_for_write(Session), "erp")
            self.assertEqual(
                router.db_for_write(ImagemArmazenada), "erp")
            self.assertFalse(router.allow_migrate(
                "default", "sessions", "session"))
            self.assertTrue(router.allow_migrate(
                "erp", "sessions", "session"))

    def test_pronto_0014(self):
        tabelas = set(TABELAS_VIVAS) | set(TABELAS_INTERNAS) | set(
            TABELAS_PLATAFORMA)
        tabelas.discard("plataforma_dispositivo_confiavel")
        tabelas.discard("plataforma_assinatura_saas")
        tabelas.discard("plataforma_cobranca_saas")
        tabelas.discard("plataforma_gateway_academia")
        tabelas.discard("plataforma_assinatura_aluno")
        tabelas.discard("plataforma_cobranca_aluno")
        tabelas.discard("plataforma_aparelho_push")
        tabelas.discard("plataforma_acesso_academia")
        tabelas.discard("plataforma_registro_acesso")
        colunas = {}
        for (tabela, coluna), tamanho in \
                COLUNAS_INTERNAS_ATUAIS.items():
            colunas.setdefault(tabela, {})[coluna] = tamanho
        for tabela, nomes in COLUNAS_0003.items():
            colunas[tabela] = {nome: None for nome in nomes}
        for tabela in TABELAS_DOMINIO_TENANT:
            colunas.setdefault(tabela, {})["academia_id"] = None
        colunas.setdefault(
            "plataforma_convite_primeiro_acesso", {}
        )["academia_id"] = None
        colunas.setdefault("instrutor", {})["sobrenome"] = None
        colunas.setdefault(
            "avaliacao_fisica", {})["validade_ate"] = None
        colunas.setdefault(
            "aulas_experimentais", {})["cod_aluno_convertido"] = None
        colunas.setdefault("plataforma_imagem", {})["dados"] = None
        colunas.setdefault(
            "plataforma_dois_fatores_dono", {}
        )["ultimo_passo_totp"] = None
        internas = {
            ("admin", "0001_initial"), ("auth", "0001_initial"),
            ("contenttypes", "0001_initial"),
            ("contenttypes", "0002_remove_content_type_name"),
            ("sessions", "0001_initial"),
        }
        registros = set(internas) | {
            ("aluno", nome) for nome in MIGRATIONS_ATE_0013}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0014", []))
        del colunas["plataforma_dois_fatores_dono"]["ultimo_passo_totp"]
        registros |= {("aluno", MIGRATIONS_ALUNO[13])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0015", []))
        colunas["plataforma_dois_fatores_dono"][
            "ultimo_passo_totp"] = None
        registros |= {("aluno", MIGRATIONS_ALUNO[14])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0016", []))
        tabelas.add("plataforma_dispositivo_confiavel")
        colunas.setdefault(
            "plataforma_dispositivo_confiavel", {}
        )["familia_hash"] = None
        registros |= {("aluno", MIGRATIONS_ALUNO[15])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0017", []))
        tabelas.add("plataforma_assinatura_saas")
        tabelas.add("plataforma_cobranca_saas")
        registros |= {("aluno", MIGRATIONS_ALUNO[16])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0018", []))
        registros |= {("aluno", MIGRATIONS_ALUNO[17])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0019", []))
        tabelas.add("plataforma_gateway_academia")
        registros |= {("aluno", MIGRATIONS_ALUNO[18])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0020", []))
        tabelas.add("plataforma_assinatura_aluno")
        tabelas.add("plataforma_cobranca_aluno")
        registros |= {("aluno", MIGRATIONS_ALUNO[19])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0021", []))
        colunas.setdefault(
            "plataforma_gateway_academia", {}
        )["oauth_refresh_token_cifrado"] = None
        registros |= {("aluno", MIGRATIONS_ALUNO[20])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0022", []))
        tabelas.add("plataforma_aparelho_push")
        colunas.setdefault(
            "plataforma_aparelho_push", {})["token"] = None
        registros |= {("aluno", MIGRATIONS_ALUNO[21])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0023", []))
        colunas.setdefault("aluno", {})["dia_vencimento"] = None
        registros |= {("aluno", MIGRATIONS_ALUNO[22])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0024", []))
        registros |= {("aluno", MIGRATIONS_ALUNO[23])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("pronto_0025", []))
        tabelas.add("plataforma_acesso_academia")
        tabelas.add("plataforma_registro_acesso")
        colunas.setdefault(
            "plataforma_acesso_academia", {}
        )["chave_conector_hash"] = None
        colunas.setdefault(
            "plataforma_registro_acesso", {})["liberado"] = None
        registros |= {("aluno", MIGRATIONS_ALUNO[24])}
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual((cenario, motivos), ("ja_aplicadas", []))


class IntrospecaoFailClosedTests(SimpleTestCase):
    def setUp(self):
        leituras_base._coluna_tenant_cache.clear()

    def tearDown(self):
        leituras_base._coluna_tenant_cache.clear()
        tenant.limpar()

    def test_transitorio_nao_desliga_tenant_nem_cacheia(self):
        with patch.object(leituras_base, "orm_configurado",
                          return_value=True), \
                patch.object(schema, "estado_colunas",
                             return_value=schema.TRANSITORIO):
            with self.assertRaises(OperationalError):
                leituras_base.coluna_tenant_existe()
        self.assertEqual(leituras_base._coluna_tenant_cache, {})
        # Recuperação: próxima chamada confirma e filtra.
        with patch.object(leituras_base, "orm_configurado",
                          return_value=True), \
                patch.object(schema, "estado_colunas",
                             return_value=schema.DISPONIVEL):
            self.assertTrue(leituras_base.coluna_tenant_existe())

    def test_ausencia_confirmada_pre_0006(self):
        with patch.object(leituras_base, "orm_configurado",
                          return_value=True), \
                patch.object(schema, "estado_colunas",
                             return_value=schema.AUSENTE):
            self.assertFalse(leituras_base.coluna_tenant_existe())

    def test_estado_colunas_transitorio_nunca_ausente(self):
        with patch.object(schema, "_consultar_colunas",
                          side_effect=OperationalError("caiu")):
            self.assertEqual(
                schema.estado_colunas(
                    "default", "aluno", ("academia_id",)),
                schema.TRANSITORIO)


class FallbackTenantTests(SimpleTestCase):
    def tearDown(self):
        tenant.limpar()

    def _escrever(self, escrita, fallback):
        with patch.object(escritas_base, "orm_configurado",
                          return_value=True), \
                patch.object(escritas_base, "coluna_tenant_existe",
                             return_value=True), \
                patch.object(escritas_base, "_conexao_disponivel",
                             return_value=True):
            return escritas_base._escrever(
                "teste", escrita, fallback, idempotente=True)

    def test_erro_de_tenant_nao_chama_fallback(self):
        fallback = MagicMock(return_value="fallback")
        def escrita():
            raise ValueError("aluno fora da academia da sessao")
        with self.assertRaises(ValueError):
            self._escrever(escrita, fallback)
        fallback.assert_not_called()

    def test_falha_transitoria_chama_fallback(self):
        fallback = MagicMock(return_value="fallback")
        def escrita():
            raise OperationalError("conexao caiu")
        self.assertEqual(self._escrever(escrita, fallback),
                         "fallback")
        fallback.assert_called_once()

    def test_admin_a_nao_marca_notificacoes_da_academia_b(self):
        # Fallback Supabase simulado com linhas das duas academias:
        # o predicado academia_id precisa ir na query de update.
        chamadas = []
        query = MagicMock()
        for metodo in ("update", "eq", "is_", "in_"):
            getattr(query, metodo).side_effect = (
                lambda *a, _m=metodo, **k: (
                    chamadas.append((_m, a)), query)[1])
        query.execute.return_value = MagicMock(
            data=[{"id": 1, "academia_id": 10}])
        supabase = MagicMock()
        supabase.table.return_value = query
        with tenant.escopo(10), \
                patch.object(
                    servicos_notificacoes.leituras_orm,
                    "coluna_tenant_existe", return_value=True), \
                patch.object(
                    servicos_notificacoes.escritas_orm,
                    "marcar_notificacoes_lidas",
                    side_effect=lambda papel, codigo, ids, fb: fb()):
            resultado = servicos_notificacoes.marcar_lidas(
                supabase, "admin", None, {"ids": []})
        self.assertEqual(resultado, {"ok": True, "marcadas": 1})
        self.assertIn(("eq", ("academia_id", 10)), chamadas)
