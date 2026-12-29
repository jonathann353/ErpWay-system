"""Abertura animada do app por papel e icone no menu.

Entrada na versao 1 (particulas/aneis, 10s pulavel), aluno na
versao 2 (barra/placas), instrutor na versao 3 (grade W +
grafico) e admin na variacao da 1, como no web. Icone W
grafite/amarelo gerado por script (o PNG nao vai no repo) e
apontado no app.json, para o menu do celular nao mostrar o
robo padrao do Android.
"""

import json
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

RAIZ = Path(settings.BASE_DIR)


def _ler(caminho):
    return (RAIZ / caminho).read_text()


class AberturaAppTests(SimpleTestCase):
    def test_variantes_por_papel_como_no_web(self):
        componente = _ler("app/src/components/AberturaAnimada.tsx")
        self.assertIn("abertura: 'particulas'", componente)
        self.assertIn("admin: 'particulas'", componente)
        self.assertIn("instrutor: 'grade'", componente)
        self.assertIn("aluno: 'barra'", componente)
        # Grade 7x5 formando W e placas do haltere.
        self.assertIn("length: 35", componente)
        self.assertIn("'20'", componente)
        self.assertIn("Particulas", componente)

    def test_duracoes_e_pular(self):
        componente = _ler("app/src/components/AberturaAnimada.tsx")
        self.assertIn("DURACAO_ABERTURA_MS = 10000", componente)
        self.assertIn("instrutor: 3000", componente)
        self.assertIn("aluno: 2600", componente)
        app = _ler("app/App.tsx")
        self.assertIn("AberturaAnimada", app)
        self.assertIn("pularAbertura", app)
        self.assertIn("'Entrar agora'", app)
        self.assertIn("'Pular'", app)

    def test_progresso_real_sem_tela_preta(self):
        app = _ler("app/App.tsx")
        # Barra so fecha com sessao/dados prontos; tela do papel
        # montada atras da sobreposicao.
        self.assertIn("dadosProntos", app)
        self.assertIn("sobreposicaoAbertura", app)
        self.assertIn("Math.min(92", app)
        self.assertIn("Validando a sessão", app)
        # Biometria nao fica coberta pela abertura.
        self.assertIn("bloqueado && faseAbertura === 'inicial'", app)

    def test_cards_so_com_dado_real(self):
        componente = _ler("app/src/components/AberturaAnimada.tsx")
        self.assertIn("cards && cards.length > 0", componente)


class IconeAppTests(SimpleTestCase):
    def test_app_json_aponta_icones(self):
        expo = json.loads(_ler("app/app.json"))["expo"]
        self.assertEqual(expo["icon"], "./assets/icon.png")
        adaptativo = expo["android"]["adaptiveIcon"]
        self.assertEqual(
            adaptativo["foregroundImage"], "./assets/adaptive-icon.png")
        self.assertEqual(adaptativo["backgroundColor"], "#0B0B0D")
        self.assertGreaterEqual(expo["android"]["versionCode"], 2)

    def test_script_gera_w_grafite_amarelo(self):
        script = _ler("app/scripts/gerar-icones.js")
        self.assertIn("icon.png", script)
        self.assertIn("adaptive-icon.png", script)
        self.assertIn("splash-icon.png", script)
        self.assertIn("1024", script)
        # Amarelo da marca sobre grafite, sem dependencia nova.
        self.assertIn("[255, 208, 0, 255]", script)
        self.assertIn("require('zlib')", script)

    def test_geracao_no_install_e_no_workflow(self):
        scripts = json.loads(_ler("app/package.json"))["scripts"]
        self.assertEqual(
            scripts["gerar-icones"], "node scripts/gerar-icones.js")
        self.assertEqual(
            scripts["postinstall"], "node scripts/gerar-icones.js")
        workflow = _ler("docs/apk-android-workflow.yml")
        self.assertIn("npm run gerar-icones", workflow)
        # Icone gerado antes do prebuild que monta o APK.
        self.assertLess(
            workflow.index("npm run gerar-icones"),
            workflow.index("expo prebuild"))


class SplashEFundoAppTests(SimpleTestCase):
    """Regressao das fotos de 2026-12-29: splash branca com
    grade antes da abertura e circulo marrom chapado no fundo
    da animacao, diferente do degradê radial do web."""

    def test_splash_grafite_configurada_sem_tela_branca(self):
        expo = json.loads(_ler("app/app.json"))["expo"]
        plugins = {
            p[0]: p[1]
            for p in expo["plugins"]
            if isinstance(p, list) and len(p) > 1
        }
        self.assertIn("expo-splash-screen", plugins)
        splash = plugins["expo-splash-screen"]
        self.assertEqual(splash["image"], "./assets/splash-icon.png")
        self.assertEqual(splash["backgroundColor"], "#060607")
        self.assertEqual(splash["dark"]["backgroundColor"], "#060607")
        self.assertEqual(splash["resizeMode"], "contain")
        pacotes = json.loads(_ler("app/package.json"))["dependencies"]
        self.assertIn("expo-splash-screen", pacotes)
        # Splash segurada ate a abertura montar, depois some.
        app = _ler("app/App.tsx")
        self.assertIn("preventAutoHideAsync", app)
        self.assertIn("hideAsync", app)

    def test_splash_so_w_sem_aneis(self):
        script = _ler("app/scripts/gerar-icones.js")
        self.assertIn("function pixelSplash", script)
        self.assertIn("['splash-icon.png', TAMANHO, pixelSplash]", script)

    def test_fundo_radial_como_web_sem_circulo_solido(self):
        brilho = _ler("app/src/components/BrilhoRadial.tsx")
        self.assertIn("radial-gradient", brilho)
        self.assertIn("CAMADAS", brilho)
        for caminho in (
            "app/src/components/AberturaAnimada.tsx",
            "app/src/screens/LoginScreen.tsx",
            "app/App.tsx",
        ):
            texto = _ler(caminho)
            self.assertIn("BrilhoRadial", texto, caminho)
            # Nada de circulo solido translucido (disco marrom).
            self.assertNotIn("styles.brilho", texto, caminho)
            self.assertNotIn("brilhoUm", texto, caminho)
            self.assertNotIn("brilhoDois", texto, caminho)

    def test_logo_como_web_grafite_w_amarelo(self):
        login = _ler("app/src/screens/LoginScreen.tsx")
        self.assertIn("backgroundColor: '#101012'", login)
        self.assertIn("rgba(255,208,0,0.45)", login)
        self.assertIn("color: '#FFD000'", login)


class AberturaIgualWebCelularTests(SimpleTestCase):
    """Foto 1 (web no celular) x foto 2 (app): a abertura do
    app deve ficar igual a abertura web no celular."""

    def test_textos_da_abertura_como_web(self):
        componente = _ler("app/src/components/AberturaAnimada.tsx")
        self.assertIn("'Way Systems'", componente)
        self.assertIn("'Sua academia, sob controle'", componente)
        self.assertIn("'Gestão para academias'", componente)
        # Nada dos textos antigos da foto 2.
        self.assertNotIn("WayGym", componente)
        self.assertNotIn("Seu treino, sua evolução", componente)
        # Abertura nao usa o nome da academia (web e fixo).
        self.assertIn("abertura ? 'Way Systems'", componente)

    def test_particulas_sem_ovais(self):
        componente = _ler("app/src/components/AberturaAnimada.tsx")
        # 150 particulas subindo, nao 42 pulsando no lugar.
        self.assertIn("length: 150", componente)
        self.assertNotIn("length: 42", componente)
        # Pedido dele: tirar os ovais da animacao.
        self.assertNotIn("function Anel", componente)
        self.assertNotIn("styles.anel", componente)
        self.assertNotIn("240 + indice * 85", componente)
        self.assertIn("Inter_900Black", componente)
        self.assertNotIn("top: '42%'", componente)

    def test_tamanhos_cores_e_vinheta_como_web(self):
        componente = _ler("app/src/components/AberturaAnimada.tsx")
        # Logo de 72px no celular e amarelo #ffd000 do web.
        self.assertIn("LogoW tamanho={72}", componente)
        self.assertIn("'#FFD000'", componente)
        # Titulo em degrade branco->amarelo e vinheta nas bordas.
        self.assertIn("corDoTitulo", componente)
        self.assertIn("function Veu", componente)
        # Linha de 220px e barra de ate 300px/70% da tela.
        self.assertIn("width: 220", componente)
        self.assertIn("Math.min(300, width * 0.7)", componente)

    def test_banner_propaganda_e_foto_celular(self):
        banner = _ler("templates/banner_app.html")
        self.assertIn("banner-app-fundo", banner)
        self.assertIn("Baixar agora", banner)
        # CSS proprio do banner, imune a cache do identidade.
        self.assertIn("css/banner-app.css", banner)
        css = _ler("static/css/banner-app.css")
        self.assertIn(".banner-app-fundo{position:fixed;inset:0", css)
        # Banner aparece em toda atualizacao; so para se marcar
        # o check "Nao mostrar mais" antes de fechar.
        self.assertIn("data-banner-app-nao-mostrar", banner)
        self.assertIn("Não mostrar mais", banner)
        js = _ler("static/js/banner-app.js")
        self.assertIn("banner-app-nao-mostrar-mais", js)
        self.assertIn("check.checked", js)
        self.assertNotIn("14 * 24", js)
        # Login do app: teclado nao esconde a senha no Android.
        login = _ler("app/src/screens/LoginScreen.tsx")
        self.assertIn('behavior="padding"', login)
        self.assertNotIn("Platform.OS === 'ios' ? 'padding'", login)
        self.assertIn("keyboardDidShow", login)
        self.assertIn("scrollToEnd", login)
        self.assertIn("tecladoAberto", login)
        # App normaliza a foto p/ JPEG 512px antes de enviar,
        # com a API atual e nova tentativa em falha de rede.
        cliente = _ler("app/src/api/client.ts")
        self.assertIn("expo-image-manipulator", cliente)
        self.assertIn("ImageManipulator.manipulate", cliente)
        self.assertNotIn("manipulateAsync", cliente)
        self.assertIn("maxWidth: 1024", cliente)
        self.assertIn("tentativa < 4", cliente)
        # Foto com access vencido renova e reenvia (401).
        self.assertIn("resposta.status === 401 && !jaRenovou", cliente)
        self.assertIn("renovarTokens()", cliente)
        # Cabecalho reflete a foto nova na hora.
        auth = _ler("app/src/auth/AuthContext.tsx")
        self.assertIn("atualizarFoto", auth)
        self.assertIn("atualizarFoto(resposta.foto_url",
                      _ler("app/src/screens/MeusDadosScreen.tsx"))
        self.assertIn("atualizarFoto(resposta.foto_url",
                      _ler("app/src/screens/InstrutorScreens.tsx"))
        imagens = _ler("aluno/dominios/core/imagens.py")
        self.assertIn("15 * 1024 * 1024", imagens)
        self.assertIn("12000", imagens)
        meus_dados = _ler("templates/lgpd/meus_dados.html")
        self.assertIn("plataforma/foto_perfil_form.html", meus_dados)
        self.assertIn("js/foto-perfil.js", meus_dados)
        form_foto = _ler("templates/plataforma/foto_perfil_form.html")
        # Foto HEIC do celular entra e e reduzida no navegador.
        self.assertIn("image/heic", form_foto)
        # Reenvio apos reduzir nao perde a acao (causa do
        # "foto nao salva" na web): hidden + submitter.
        self.assertIn(
            '<input type="hidden" name="acao" value="foto_enviar">',
            form_foto)
        js_foto = _ler("static/js/foto-perfil.js")
        self.assertIn("createImageBitmap", js_foto)
        self.assertIn("form.requestSubmit(botao)", js_foto)
        self.assertNotIn("form.requestSubmit()", js_foto)


class IconeSimplesTests(SimpleTestCase):
    def test_icone_so_w_sem_orbitas_placa_sombra(self):
        script = _ler("app/scripts/gerar-icones.js")
        self.assertIn("function pixelIcone", script)
        self.assertIn("function pixelAdaptativo", script)
        # Pedido dele: icone estranho fora; so W amarelo.
        self.assertNotIn("desenharPlaca", script)
        self.assertNotIn("AnelRotacionado", script)
        self.assertNotIn("Orbitas", script)
        self.assertIn("pontos, 0.052, AMARELO", script)


class FotoFormDataExpoTests(SimpleTestCase):
    def test_foto_usa_file_do_expo_file_system(self):
        # SDK 58: fetch global do Expo recusa {uri,name,type}
        # no FormData antes de tocar a rede ("Sem conexao"
        # com servidor no ar e deploy verde). O envio usa o
        # File (Blob com bytes()) do expo-file-system.
        cliente = _ler("app/src/api/client.ts")
        self.assertIn("from 'expo-file-system'", cliente)
        self.assertIn(
            "formulario.append('foto', new File(uri), 'foto.jpg')",
            cliente)
        self.assertNotIn("{ uri, name: 'foto.jpg'", cliente)
        pacote = _ler("app/package.json")
        self.assertIn('"expo-file-system"', pacote)
