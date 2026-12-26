"""Contrato da camada de servico (Fase 3).

View fina: autentica/autoriza, le a entrada, monta o
``ContextoOperacao``, chama o servico do dominio e traduz o
resultado ou o ``ErroDominio`` na mesma resposta de antes
(status, texto, template e redirect nao mudam).

Servico nao recebe ``request`` nem conhece template: recebe
tenant e ator explicitos e trava de novo somente-leitura
(trial vencido), modulo desligado e limite do plano, mesmo
que a view ou o middleware ja tenham barrado. E a mesma regra
em um lugar so, sem duplicar por papel.
"""

from dataclasses import dataclass, field

MENSAGEM_SOMENTE_LEITURA = (
    'Período de teste encerrado: a academia está somente leitura. '
    'Você pode consultar os dados, mas não cadastrar, editar, '
    'cobrar ou operar até a assinatura ser ativada.')


class ErroDominio(Exception):
    """Recusa de regra de negocio, traduzida pela view.

    ``status`` e o HTTP que a view ja devolvia para esta recusa;
    ``dados`` carrega o extra que a resposta ja tinha (ex.: o
    status final do Pix), sem o servico montar resposta HTTP.
    """

    def __init__(self, mensagem, status=400, dados=None):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status = status
        self.dados = dados or {}


@dataclass
class ContextoOperacao:
    """Quem age, em qual academia e sob quais travas.

    ``academia`` e o objeto da academia vinculada ou ``None``
    no legado sem tenant (comportamento historico preservado:
    sem academia, modulo segue ligado e nao ha somente-leitura).
    ``notificar`` e a funcao de notificacao ja amarrada ao ator
    pela view; o servico decide se e o que notificar.
    """

    academia: object = None
    ator: tuple = ('sistema', None, 'Sistema')
    usuario_id: object = None
    username: str = ''
    notificar: object = None
    modulos: dict = field(default_factory=dict)
    base_url: str = ''
    tenant_vinculado: bool = False

    @property
    def academia_id(self):
        return getattr(self.academia, 'pk', None)

    @property
    def somente_leitura(self):
        return bool(getattr(self.academia, 'somente_leitura', False))

    def exigir_escrita(self):
        if self.somente_leitura:
            raise ErroDominio(MENSAGEM_SOMENTE_LEITURA, status=403)

    def modulo_ativo(self, nome):
        if nome in self.modulos:
            return bool(self.modulos[nome])
        if self.academia is None:
            # Legado sem tenant preservado; sessão vinculada cuja
            # academia não pôde ser lida fecha o módulo (M02).
            return not self.tenant_vinculado
        try:
            return bool(self.academia.modulo_ativo(nome))
        except Exception:
            # M02 fail-closed: academia vinculada com flag
            # ilegível não opera módulo (principalmente cobrança)
            # no escuro. Legado sem academia segue acima.
            return False

    def exigir_modulo(self, nome, mensagem):
        if not self.modulo_ativo(nome):
            raise ErroDominio(mensagem, status=403)

    def notificar_admin(self, tipo, titulo, mensagem, entidade=None,
                        entidade_codigo=None, ator=None):
        if self.notificar is None:
            return 0
        return self.notificar(
            [('admin', None)], tipo, titulo, mensagem,
            entidade, entidade_codigo, ator=ator)


@dataclass
class Resultado:
    """Resultado de servico que a view traduz em resposta."""

    dados: dict = field(default_factory=dict)
    mensagem: str = ''
    status: int = 200
