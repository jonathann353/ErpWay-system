"""Gateway por academia: flags, credencial cifrada, recusa honesta."""

from unittest import mock

from django.test import SimpleTestCase, override_settings

from aluno.dominios.core.servicos import ErroDominio
from aluno.dominios.pagamentos import gateway


class GatewayFlagsTests(SimpleTestCase):
    def test_sem_config_pix_manual_ligado_demais_desligados(self):
        with mock.patch.object(gateway, "_config", return_value=None):
            self.assertTrue(gateway.metodo_ativo(1, "pix_manual"))
            for metodo in ("pix_automatico", "cartao_recorrente",
                           "boleto_hibrido", "cartao_parcelado",
                           "baixa_manual"):
                self.assertFalse(gateway.metodo_ativo(1, metodo))

    def test_metodo_fase_seguinte_recusa_honesta(self):
        with self.assertRaises(ErroDominio) as ctx:
            gateway.exigir_metodo(1, "cartao_recorrente")
        self.assertIn("fase seguinte", ctx.exception.mensagem)
        self.assertEqual(ctx.exception.status, 403)

    def test_pix_desligado_recusa(self):
        config = mock.Mock(pix_manual=False)
        with mock.patch.object(gateway, "_config",
                               return_value=config):
            with self.assertRaises(ErroDominio):
                gateway.exigir_metodo(1, "pix_manual")

    @override_settings(MERCADO_PAGO_ACCESS_TOKEN="global-token",
                       MERCADO_PAGO_WEBHOOK_SECRET="global-secret")
    def test_sem_config_usa_legado_global(self):
        with mock.patch.object(gateway, "_config", return_value=None):
            token, segredo, origem = gateway.credenciais(1)
        self.assertEqual((token, segredo, origem),
                         ("global-token", "global-secret", "legado"))

    def test_config_da_academia_tem_prioridade_e_decifra(self):
        config = mock.Mock(
            access_token_cifrado="cifrado-token",
            webhook_secret_cifrado="cifrado-segredo")
        config.configurado = True
        with mock.patch.object(gateway, "_config",
                               return_value=config), \
                mock.patch.object(
                    gateway, "_decifrar",
                    side_effect=lambda v: v.replace("cifrado-", "")):
            token, segredo, origem = gateway.credenciais(7)
        self.assertEqual((token, segredo, origem),
                         ("token", "segredo", "academia"))

    def test_resumo_nao_expoe_segredo(self):
        with mock.patch.object(gateway, "_config", return_value=None):
            resumo = gateway.resumo_para_admin(1)
        texto = str(resumo)
        self.assertNotIn("token", texto.lower().replace(
            "access_token", ""))
        self.assertEqual(len(resumo["metodos"]), 6)
        self.assertTrue(resumo["metodos"][0]["implementado"])
        self.assertFalse(resumo["metodos"][1]["implementado"])
