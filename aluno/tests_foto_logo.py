"""Foto de perfil, logo da academia, menu Mais e GIF instrutor.

Banco SQLite efemero (duas academias), nenhum servico real:
upload valido/invalido, remocao, isolamento por tenant/papel,
pre-migration 0013, LGPD sem bytes, e-mail HTML com logo CID,
PDF com logo e GIF do catalogo na API do instrutor.
"""

import io
import json
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError
from django.test import Client, SimpleTestCase, override_settings
from django.urls import reverse
from PIL import Image

from .dominios.academia import servicos_relatorios
from .dominios.contas import convites
from .dominios.core import imagens, imagens_views, lgpd
from .dominios.core.contexto_academia import estado_academia
from .dominios.treinos import servicos as treinos_servicos
from .models_espelho import AlunoEspelho, InstrutorEspelho
from .models_plataforma import (
    ConviteAcademia,
    ConvitePrimeiroAcesso,
    ImagemArmazenada,
)
from .tests_b01 import DuasAcademiasBase

EMAIL_TESTE = override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="erp@exemplo.com")
DONO = override_settings(
    PLATFORM_OWNER_USERNAMES=("jonathan-dono",))


def _imagem_bytes(formato="PNG", tamanho=(800, 400),
                  cor=(255, 208, 0, 128)):
    imagem = Image.new("RGBA", tamanho, cor)
    saida = io.BytesIO()
    imagem.save(saida, format=formato)
    return saida.getvalue()


def _upload(nome="foto.png", conteudo=None):
    return SimpleUploadedFile(
        nome, conteudo if conteudo is not None else _imagem_bytes(),
        content_type="image/png")


class ProcessamentoTests(SimpleTestCase):
    def test_foto_quadrada_jpeg_sem_exif(self):
        processada = imagens.processar_foto(_upload())
        self.assertEqual(processada["mime"], "image/jpeg")
        self.assertEqual(
            (processada["largura"], processada["altura"]), (400, 400))
        with Image.open(io.BytesIO(processada["dados"])) as foto:
            self.assertEqual(foto.format, "JPEG")
            self.assertFalse(dict(foto.getexif()))

    def test_foto_grande_reduz_para_512(self):
        processada = imagens.processar_foto(_upload(
            conteudo=_imagem_bytes(tamanho=(1600, 1200))))
        self.assertEqual(processada["largura"], 512)

    def test_logo_preserva_proporcao_e_transparencia(self):
        processada = imagens.processar_logo(_upload(
            "logo.png", _imagem_bytes(tamanho=(2000, 500))))
        self.assertEqual(processada["mime"], "image/png")
        self.assertEqual(
            (processada["largura"], processada["altura"]),
            (1024, 256))
        with Image.open(io.BytesIO(processada["dados"])) as logo:
            self.assertEqual(logo.mode, "RGBA")
            self.assertEqual(logo.getpixel((0, 0))[3], 128)

    def test_webp_aceito(self):
        processada = imagens.processar_foto(_upload(
            "foto.webp", _imagem_bytes("WEBP", (300, 300))))
        self.assertEqual(processada["mime"], "image/jpeg")

    def test_invalido_pequeno_e_grande_recusados(self):
        with self.assertRaises(imagens.ErroImagem):
            imagens.processar_foto(_upload(
                "x.png", b"isto nao e imagem"))
        with self.assertRaises(imagens.ErroImagem):
            imagens.processar_foto(_upload(
                "x.gif", b"GIF89a" + b"\x00" * 100))
        with self.assertRaises(imagens.ErroImagem):
            imagens.processar_foto(_upload(
                conteudo=_imagem_bytes(tamanho=(20, 20))))
        with self.assertRaises(imagens.ErroImagem):
            imagens.processar_foto(_upload(
                conteudo=b"\x89PNG\r\n\x1a\n" + b"lixo" * 100))
        with self.assertRaises(imagens.ErroImagem):
            imagens.processar_foto(_upload(
                conteudo=b"\x00" * (imagens.TAMANHO_MAXIMO + 1)))
        with self.assertRaises(imagens.ErroImagem):
            imagens.processar_foto(None)


class FotoLogoBase(DuasAcademiasBase):
    def entrar_titular(self, papel="aluno", rotulo="a"):
        dados = self.dados[rotulo]
        registro = dados[papel]
        usuario = get_user_model().objects.create_user(
            f"{papel}-{rotulo}-foto", password="Senha-Forte-2026!")
        if papel == "aluno":
            AlunoEspelho.objects.filter(
                cod_aluno=registro.cod_aluno).update(
                    id_auth=usuario.pk)
        else:
            InstrutorEspelho.objects.filter(
                cod_instrutor=registro.cod_instrutor).update(
                    id_auth_id=usuario.pk)
        client = Client()
        session = client.session
        session["user_id"] = usuario.pk
        session["username"] = usuario.username
        session["papel"] = papel
        session["academia_id"] = dados["academia"].pk
        session["academia_nome"] = dados["academia"].nome
        session[f"cod_{papel}"] = getattr(
            registro, f"cod_{papel}")
        session.save()
        client.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)
        return client, usuario

    def entrar_dono(self):
        usuario = get_user_model().objects.create_user(
            "jonathan-dono", password="Senha-Forte-2026!")
        from aluno.tests_dono import ativar_2fa_registro
        ativar_2fa_registro(usuario)
        client = Client()
        session = client.session
        session["user_id"] = usuario.pk
        session["username"] = usuario.username
        session["papel"] = "dono_plataforma"
        session.save()
        client.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)
        return client

    def enviar_foto(self, client):
        return client.post(reverse("meus_dados"), {
            "acao": "foto_enviar", "foto": _upload()})

    def enviar_logo(self, client_dono, academia):
        return client_dono.post(
            reverse("dono_academia_logo", args=[academia.pk]),
            {"acao": "enviar",
             "logo": _upload("logo.png",
                             _imagem_bytes(tamanho=(600, 300)))})


class FotoPerfilTests(FotoLogoBase):
    def test_aluno_envia_ve_e_remove_foto(self):
        client, _usuario = self.entrar_titular("aluno", "a")
        aluno = self.dados["a"]["aluno"]
        resposta = self.enviar_foto(client)
        self.assertEqual(resposta.status_code, 302)
        registro = ImagemArmazenada.objects.get(
            academia=self.academia_a,
            tipo=ImagemArmazenada.Tipo.FOTO_ALUNO,
            cod_registro=aluno.cod_aluno)
        self.assertEqual(registro.mime, "image/jpeg")
        pagina = client.get(reverse("meus_dados"))
        self.assertContains(
            pagina,
            f"/imagens/foto/aluno/{aluno.cod_aluno}/")
        foto = client.get(reverse(
            "imagem_foto", args=["aluno", aluno.cod_aluno]))
        self.assertEqual(foto.status_code, 200)
        self.assertEqual(foto["Content-Type"], "image/jpeg")
        self.assertIn("private", foto["Cache-Control"])
        # Admin da mesma academia ve; o da outra, 404.
        self.assertEqual(self.client.get(reverse(
            "imagem_foto",
            args=["aluno", aluno.cod_aluno])).status_code, 200)
        outro = self.entrar(self.admin_b, self.academia_b,
                            client=Client())
        self.assertEqual(outro.get(reverse(
            "imagem_foto",
            args=["aluno", aluno.cod_aluno])).status_code, 404)
        # Remover volta ao fallback de iniciais.
        client.post(reverse("meus_dados"),
                    {"acao": "foto_remover"})
        self.assertFalse(ImagemArmazenada.objects.filter(
            academia=self.academia_a,
            tipo=ImagemArmazenada.Tipo.FOTO_ALUNO).exists())
        self.assertEqual(client.get(reverse(
            "imagem_foto",
            args=["aluno", aluno.cod_aluno])).status_code, 404)

    def test_instrutor_envia_e_aluno_dele_ve(self):
        client_i, _u = self.entrar_titular("instrutor", "a")
        instrutor = self.dados["a"]["instrutor"]
        self.enviar_foto(client_i)
        client_a, _u2 = self.entrar_titular("aluno", "a")
        with patch.object(
                imagens_views.base, "_linha",
                return_value={
                    "Cod_instrutor": instrutor.cod_instrutor}):
            resposta = client_a.get(reverse(
                "imagem_foto",
                args=["instrutor", instrutor.cod_instrutor]))
        self.assertEqual(resposta.status_code, 200)
        # Aluno de outra academia nao ve.
        client_b, _u3 = self.entrar_titular("aluno", "b")
        with patch.object(
                imagens_views.base, "_linha",
                return_value={"Cod_instrutor": 999}):
            resposta = client_b.get(reverse(
                "imagem_foto",
                args=["instrutor", instrutor.cod_instrutor]))
        self.assertEqual(resposta.status_code, 404)

    def test_admin_responsavel_foto_so_ele_ve(self):
        resposta = self.enviar_foto(self.client)
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(ImagemArmazenada.objects.filter(
            academia=self.academia_a,
            tipo=ImagemArmazenada.Tipo.FOTO_ADMIN,
            cod_registro=self.admin_a.pk).exists())
        self.assertEqual(self.client.get(reverse(
            "imagem_foto",
            args=["admin", self.admin_a.pk])).status_code, 200)
        outro = self.entrar(self.admin_b, self.academia_b,
                            client=Client())
        self.assertEqual(outro.get(reverse(
            "imagem_foto",
            args=["admin", self.admin_a.pk])).status_code, 404)

    def test_foto_sem_acao_do_botao_ainda_salva(self):
        # Regressao: o navegador reduz a foto e reenvia o
        # formulario sem o botao clicado; o POST chegava sem
        # acao=foto_enviar e nada gravava, sem erro nenhum.
        client, _u = self.entrar_titular("aluno", "a")
        aluno = self.dados["a"]["aluno"]
        resposta = client.post(reverse("meus_dados"),
                               {"foto": _upload()})
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(ImagemArmazenada.objects.filter(
            academia=self.academia_a,
            tipo=ImagemArmazenada.Tipo.FOTO_ALUNO,
            cod_registro=aluno.cod_aluno).exists())

    def test_modais_meus_dados_tem_envio_de_foto(self):
        # Regressao: modal Meus dados (aluno/instrutor/admin)
        # mostrava a foto sem campo de envio; so a pagina
        # Meus dados salvava. Todos usam o mesmo formulario.
        raiz = Path(settings.BASE_DIR)
        for tela in ("templates/aluno/perfil.html",
                     "templates/instrutor/dashboard.html",
                     "templates/aluno/dashboard.html",
                     "templates/lgpd/meus_dados.html"):
            texto = (raiz / tela).read_text(encoding="utf-8")
            self.assertIn("plataforma/foto_perfil_form.html", texto)
            self.assertIn("js/foto-perfil.js", texto)
        form = (raiz / "templates/plataforma/"
                "foto_perfil_form.html").read_text(encoding="utf-8")
        self.assertIn('enctype="multipart/form-data"', form)
        self.assertIn('name="acao" value="foto_enviar"', form)
        js = (raiz / "static/js/foto-perfil.js").read_text(
            encoding="utf-8")
        self.assertIn("Math.max(512, lado)", js)

    def test_falha_de_banco_ao_salvar_vira_erro_honesto(self):
        processada = imagens.processar_foto(_upload())
        with patch.object(
                imagens.ImagemArmazenada.objects, "using",
                side_effect=DatabaseError("falha")):
            with self.assertRaises(imagens.ErroImagem):
                imagens.salvar(
                    self.academia_a.pk,
                    ImagemArmazenada.Tipo.FOTO_ALUNO, 1, processada)

    def test_upload_invalido_nao_grava(self):
        client, _u = self.entrar_titular("aluno", "a")
        client.post(reverse("meus_dados"), {
            "acao": "foto_enviar",
            "foto": _upload("x.txt", b"nao e imagem")})
        self.assertFalse(ImagemArmazenada.objects.exists())

    def test_pre_0013_recusa_honesta_e_tela_abre(self):
        client, _u = self.entrar_titular("aluno", "a")
        with patch.object(imagens, "disponivel",
                          return_value=False):
            pagina = client.get(reverse("meus_dados"))
            self.assertEqual(pagina.status_code, 200)
            self.assertContains(pagina, "migration 0013")
            self.enviar_foto(client)
            self.assertFalse(ImagemArmazenada.objects.exists())
            self.assertEqual(
                imagens.mapa_urls(self.academia_a.pk), {})


@DONO
class LogoAcademiaTests(FotoLogoBase):
    def test_dono_envia_logo_e_academia_ve_outra_nao(self):
        dono = self.entrar_dono()
        resposta = self.enviar_logo(dono, self.academia_a)
        self.assertEqual(resposta.status_code, 302)
        logo = ImagemArmazenada.objects.get(
            academia=self.academia_a,
            tipo=ImagemArmazenada.Tipo.LOGO)
        self.assertEqual(logo.mime, "image/png")
        self.assertEqual(dono.get(reverse(
            "dono_academia_logo",
            args=[self.academia_a.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse(
            "imagem_logo",
            args=[self.academia_a.pk])).status_code, 200)
        outro = self.entrar(self.admin_b, self.academia_b,
                            client=Client())
        self.assertEqual(outro.get(reverse(
            "imagem_logo",
            args=[self.academia_a.pk])).status_code, 404)
        # Dono nao ve foto de aluno (so logo).
        aluno = self.dados["a"]["aluno"]
        self.assertEqual(dono.get(reverse(
            "imagem_foto",
            args=["aluno", aluno.cod_aluno])).status_code, 403)
        # Remover logo.
        dono.post(reverse("dono_academia_logo",
                          args=[self.academia_a.pk]),
                  {"acao": "remover"})
        self.assertFalse(ImagemArmazenada.objects.filter(
            tipo=ImagemArmazenada.Tipo.LOGO).exists())

    def test_contexto_logo_e_minha_foto(self):
        dono = self.entrar_dono()
        self.enviar_logo(dono, self.academia_a)
        self.enviar_foto(self.client)

        class Pedido:
            session = {
                "papel": "admin", "user_id": self.admin_a.pk,
                "academia_id": self.academia_a.pk,
                "academia_nome": self.academia_a.nome}
            academia_obj = self.academia_a
            resolver_match = None
            GET = {}

        contexto = estado_academia(Pedido())
        self.assertIn("/imagens/logo/", contexto["academia_logo_url"])
        self.assertIn("/imagens/foto/admin/",
                      contexto["minha_foto_url"])
        self.assertTrue(contexto["imagens_disponiveis"])

    def test_convite_valido_ve_logo_invalido_nao(self):
        dono = self.entrar_dono()
        self.enviar_logo(dono, self.academia_a)
        convite, token = ConviteAcademia.emitir(
            self.academia_a, "resp@exemplo.com")
        anonimo = Client()
        self.assertEqual(anonimo.get(
            f"/convite/{token}/logo/").status_code, 200)
        pagina = anonimo.get(f"/convite/{token}/")
        self.assertContains(pagina, f"/convite/{token}/logo/")
        convite.revogar()
        self.assertEqual(anonimo.get(
            f"/convite/{token}/logo/").status_code, 404)
        aluno = self.dados["a"]["aluno"]
        _convite_pa, token_pa = ConvitePrimeiroAcesso.emitir(
            "aluno", aluno.cod_aluno, aluno.nome, aluno.email,
            academia_id=self.academia_a.pk)
        self.assertEqual(anonimo.get(
            f"/convite/primeiro-acesso/{token_pa}/logo/"
        ).status_code, 200)


class LgpdFotoLogoTests(FotoLogoBase):
    def test_export_so_metadados_e_exclusao_remove_foto(self):
        client, _u = self.entrar_titular("aluno", "a")
        aluno = self.dados["a"]["aluno"]
        self.enviar_foto(client)
        dono_logo = imagens.processar_logo(_upload(
            "logo.png", _imagem_bytes(tamanho=(300, 150))))
        imagens.salvar(self.academia_a.pk,
                       ImagemArmazenada.Tipo.LOGO, None, dono_logo)
        dados = lgpd.exportar_titular(
            "aluno", aluno.cod_aluno, self.academia_a.pk)
        self.assertTrue(dados["foto_perfil"]["presente"])
        self.assertEqual(dados["foto_perfil"]["mime"], "image/jpeg")
        texto_json = lgpd.para_json(dados)
        self.assertNotIn('"dados"', texto_json)
        academia = lgpd.exportar_academia(self.academia_a)
        tipos = {i["tipo"] for i in academia["imagens"]}
        self.assertEqual(
            tipos, {"foto_aluno", "logo_academia"})
        for item in academia["imagens"]:
            self.assertNotIn("dados", item)
        # Exclusao aprovada remove a foto; logo da academia fica.
        solicitacao, _criada = lgpd.solicitar_exclusao(
            self.academia_a, "aluno", aluno.cod_aluno, _u, "")
        lgpd.decidir_solicitacao(
            self.academia_a, solicitacao.pk, aprovar=True,
            ator=self.admin_a)
        self.assertFalse(ImagemArmazenada.objects.filter(
            tipo=ImagemArmazenada.Tipo.FOTO_ALUNO).exists())
        self.assertTrue(ImagemArmazenada.objects.filter(
            tipo=ImagemArmazenada.Tipo.LOGO).exists())


@EMAIL_TESTE
class EmailLogoTests(FotoLogoBase):
    def test_email_html_com_logo_cid_e_texto_preservado(self):
        processada = imagens.processar_logo(_upload(
            "logo.png", _imagem_bytes(tamanho=(300, 150))))
        imagens.salvar(self.academia_a.pk,
                       ImagemArmazenada.Tipo.LOGO, None, processada)
        mail.outbox = []
        enviados = imagens.enviar_email(
            subject="Assunto", message="Ola.\n\nCorpo <b>texto</b>.",
            from_email="erp@exemplo.com",
            recipient_list=["aluno@exemplo.com"],
            academia_id=self.academia_a.pk,
            academia_nome=self.academia_a.nome)
        self.assertEqual(enviados, 1)
        email = mail.outbox[0]
        self.assertEqual(email.body, "Ola.\n\nCorpo <b>texto</b>.")
        html_alternativo = email.alternatives[0][0]
        self.assertIn("cid:logo-academia", html_alternativo)
        self.assertIn("&lt;b&gt;", html_alternativo)
        self.assertEqual(len(email.attachments), 1)

    def test_convite_email_com_logo(self):
        processada = imagens.processar_logo(_upload(
            "logo.png", _imagem_bytes(tamanho=(300, 150))))
        imagens.salvar(self.academia_a.pk,
                       ImagemArmazenada.Tipo.LOGO, None, processada)
        convite, token = ConviteAcademia.emitir(
            self.academia_a, "resp@exemplo.com")
        mail.outbox = []
        enviado, motivo = convites.tentar_enviar(
            "https://erp.exemplo.com", self.academia_a,
            convite, token)
        self.assertTrue(enviado, motivo)
        self.assertIn("cid:logo-academia",
                      mail.outbox[0].alternatives[0][0])
        self.assertIn(token, mail.outbox[0].body)


class PdfLogoTests(SimpleTestCase):
    def test_pdf_com_logo(self):
        logo = imagens.processar_logo(_upload(
            "logo.png", _imagem_bytes(tamanho=(400, 200))))
        aluno = {"nome": "Maria", "sobrenome": "Silva",
                 "email": "maria@exemplo.com", "telefone": "51"}
        sem = servicos_relatorios._pdf_relatorio_aluno(
            aluno, [], [], None, academia_nome="Academia A")
        com = servicos_relatorios._pdf_relatorio_aluno(
            aluno, [], [], None, academia_nome="Academia A",
            logo=(logo["dados"], logo["mime"],
                  logo["hash_sha256"]))
        self.assertTrue(com.startswith(b"%PDF"))
        self.assertGreater(len(com), len(sem))
        self.assertIn(b"/XObject", com)


class GifInstrutorTests(SimpleTestCase):
    def test_api_enriquece_gif_e_fallback(self):
        dados = [{
            "academia_id": 1,
            "treino": {"cod_treino": 7, "exercicios": [
                {"cod_exercicio": 1, "exercicio": "Supino reto"},
                {"cod_exercicio": 2,
                 "exercicio": "Exercicio sem catalogo"},
            ]},
        }]

        def gif(nome):
            if nome == "Supino reto":
                return ("https://catalogo/supino.gif",
                        "Desca a barra ate o peito.")
            return "", ""

        with patch.object(
                treinos_servicos.leituras_orm,
                "treinos_do_aluno_com_exercicios",
                return_value=dados), \
                patch.object(treinos_servicos, "gif_do_exercicio",
                             side_effect=gif):
            resultado = treinos_servicos.treinos_do_aluno(5)
        exercicios = resultado[0]["treino"]["exercicios"]
        self.assertEqual(exercicios[0]["gif_url"],
                         "https://catalogo/supino.gif")
        self.assertIn("Desca", exercicios[0]["gif_instrucao"])
        self.assertEqual(exercicios[1]["gif_url"], "")
        # Original nao mutado.
        self.assertNotIn(
            "gif_url", dados[0]["treino"]["exercicios"][0])

    def test_template_instrutor_renderiza_gif(self):
        raiz = Path(settings.BASE_DIR)
        tela = (raiz / "templates/instrutor/dashboard.html").read_text()
        self.assertIn("pv-exercicio-gif", tela)
        self.assertIn("ex.gif_url", tela)
        self.assertIn("GIF em breve", tela)
        self.assertIn("ex.gif_instrucao", tela)


class MenuMaisTests(SimpleTestCase):
    def test_menu_mais_igual_e_cache_bump(self):
        raiz = Path(settings.BASE_DIR)
        css = (raiz / "static/css/identidade.css").read_text()
        # Causa do contorno oval: regra do erp-app nao alcanca a folha.
        self.assertIn('[role="dialog"]:not(.pv-mais-folha)>div', css)
        self.assertIn(".pv-mais-folha>.pv-mais-topo", css)
        self.assertIn(".pv-mais-topo h2{font-size:19px!important", css)
        for caminho in (
                "templates/aluno/dashboard.html",
                "templates/instrutor/dashboard.html",
                "templates/aluno/perfil.html"):
            tela = (raiz / caminho).read_text()
            self.assertIn(
                '<div class="pv-mais-topo"><h2>Mais opções</h2>',
                tela, caminho)
            self.assertIn("identidade.css' %}?v=20261229b", tela)
        for caminho in (raiz / "templates").rglob("*.html"):
            self.assertNotIn(
                "identidade.css' %}?v=20261225\"",
                caminho.read_text(), str(caminho))


class Preparar0013Tests(SimpleTestCase):
    def _base(self):
        from aluno.management.commands.preparar_migrations_fase1 import (
            COLUNAS_0003, COLUNAS_INTERNAS_ATUAIS,
            MIGRATIONS_ATE_0012, TABELAS_ATE_0012,
            TABELAS_DOMINIO_TENANT, TABELAS_INTERNAS, TABELAS_VIVAS,
            classificar)
        tabelas = (set(TABELAS_VIVAS) | set(TABELAS_INTERNAS)
                   | set(TABELAS_ATE_0012))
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
        internas = {
            ("admin", "0001_initial"), ("auth", "0001_initial"),
            ("contenttypes", "0001_initial"),
            ("contenttypes", "0002_remove_content_type_name"),
            ("sessions", "0001_initial"),
        }
        registros = set(internas) | {
            ("aluno", nome) for nome in MIGRATIONS_ATE_0012}
        return classificar, registros, tabelas, colunas, internas

    def test_pronto_0013(self):
        classificar, registros, tabelas, colunas, internas = \
            self._base()
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual(cenario, "pronto_0013")
        self.assertEqual(motivos, [])

    def test_imagem_sem_registro_manda_parar(self):
        classificar, registros, tabelas, colunas, internas = \
            self._base()
        tabelas.add("plataforma_imagem")
        cenario, _motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual(cenario, "parar")
