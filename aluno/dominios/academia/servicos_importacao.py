"""Servicos das telas de importacao e onboarding, sem request.

Admin importa so para a academia dele e valida a fila da
propria academia; instrutor da OK/sinaliza so aluno dele;
aluno/instrutor completam so o proprio cadastro. Trial
vencido somente leitura trava no contexto tambem.
"""

import secrets

from django.core.cache import cache
from django.db import DatabaseError

from ..core.servicos import ErroDominio, Resultado
from ..academia import importacao, onboarding
from ..core.base import nome_completo
from ...models_plataforma import LoteImportacao

def _notificar(contexto, destinatarios, *args, **kwargs):
    if contexto is not None and contexto.notificar is not None:
        try:
            contexto.notificar(destinatarios, *args, **kwargs)
        except Exception:
            pass  # notificacao nao derruba a operacao ja gravada


def _nome_registro(papel, codigo):
    reg = onboarding.registro(papel, codigo)
    if reg is None:
        return 'Aluno' if papel == 'aluno' else 'Instrutor', None
    return (nome_completo(reg.nome, getattr(reg, 'sobrenome', ''))
            or ('Aluno' if papel == 'aluno' else 'Instrutor')), reg


def _notificar_validado(contexto, conferencia):
    nome, reg = _nome_registro(
        conferencia.papel, conferencia.cod_registro)
    destinatarios = [(conferencia.papel, conferencia.cod_registro)]
    if conferencia.papel == 'aluno' and reg is not None:
        destinatarios.append(('instrutor', reg.cod_instrutor_id))
    _notificar(
        contexto, destinatarios, 'cadastro_validado',
        {conferencia.papel: 'Seu cadastro foi validado',
         'instrutor': 'Cadastro do seu aluno validado'},
        {conferencia.papel:
            'O seu cadastro foi validado e fechado pela '
            'administração. Está tudo certo por aqui.',
         'instrutor':
            f'O cadastro de {nome} foi validado e fechado pela '
            'administração. Nenhuma ação pendente na conferência.'},
        conferencia.papel, conferencia.cod_registro)


def contexto_importacao(academia):
    contexto = {
        "academia": academia,
        "disponivel": importacao.tabelas_disponiveis(),
        "previa": None,
        "token_previa": "",
        "lotes": [],
        "fila": [],
    }
    if academia is None:
        contexto["aviso"] = (
            "Importacao e da academia vinculada: sessao legada "
            "sem academia nao importa. Entre pelo convite da "
            "academia para implantar os dados dela.")
        return contexto
    if not contexto["disponivel"]:
        contexto["aviso"] = (
            "Importacao aguardando a migration 0008 ser aplicada "
            "no passo de migrations (backup, plano e "
            "autorizacao). Nada e gravado ate la.")
        return contexto
    contexto["lotes"] = list(
        LoteImportacao.objects.using(importacao.alias()).filter(
            academia=academia)[:10])
    contexto["fila"] = onboarding.fila(academia)
    return contexto


def acao_importacao(contexto, academia, acao, dados_post, arquivo,
                    ator):
    """Executa a acao do POST; Resultado com redirect ou previa."""
    contexto.exigir_escrita()
    try:
        if acao == "previa":
            if arquivo is None:
                raise importacao.ErroImportacao(
                    "Escolha a planilha para a previa.")
            linhas, arquivo_hash = importacao.ler_arquivo(arquivo)
            previa = importacao.validar(academia, linhas)
            token = secrets.token_urlsafe(24)
            cache.set(f"importacao_previa:{token}", {
                "academia_id": academia.pk,
                "ator_id": contexto.usuario_id,
                "arquivo_hash": arquivo_hash,
                "nome_arquivo": arquivo.name,
                "linhas": linhas,
            }, timeout=900)
            return Resultado(dados={"previa": previa,
                                    "token_previa": token})
        if acao == "confirmar":
            token = dados_post.get("token_previa") or ""
            guardado = cache.get(f"importacao_previa:{token}")
            if not guardado or guardado["academia_id"] != \
                    academia.pk or guardado["ator_id"] != \
                    contexto.usuario_id:
                raise importacao.ErroImportacao(
                    "Previa expirada. Envie a planilha de novo "
                    "para conferir antes de gravar.")
            lote = importacao.importar(
                academia, guardado["linhas"],
                guardado["arquivo_hash"],
                guardado["nome_arquivo"], ator,
                contexto.username or "")
            cache.delete(f"importacao_previa:{token}")
            conferencia = lote.conferencia
            return Resultado(
                mensagem=(
                    f"Importacao concluida (lote {lote.pk}): "
                    f"{conferencia['alunos_ativos']} alunos "
                    f"ativos, mensalidades somando R$ "
                    f"{conferencia['soma_mensalidades']}, "
                    f"{conferencia['vencimentos_7_dias']} "
                    "vencimento(s) em 7 dias, dividas abertas "
                    f"R$ {conferencia['dividas_abertas']}. "
                    "Acesso dos importados nasce por convite, "
                    "sem senha migrada."),
                dados={"redirect": "importacao"})
        if acao == "desfazer":
            lote = LoteImportacao.objects.using(
                importacao.alias()).filter(
                    pk=dados_post.get("lote_id"),
                    academia=academia).first()
            if lote is None:
                raise importacao.ErroImportacao(
                    "Lote fora da sua academia.")
            importacao.desfazer_lote(
                academia, lote, ator, contexto.username or "")
            return Resultado(mensagem=f"Lote {lote.pk} desfeito.",
                             dados={"redirect": "importacao"})
        if acao == "validar":
            conferencia = onboarding.validar_admin(
                academia, dados_post.get("conferencia_id"), ator)
            _notificar_validado(contexto, conferencia)
            return Resultado(mensagem="Cadastro validado.",
                             dados={"redirect": "importacao"})
        if acao == "validar_lote":
            antes = {item["conferencia"].pk: item["conferencia"]
                     for item in onboarding.fila(academia)}
            validados, recusados = onboarding.validar_lote_admin(
                academia, ator)
            # So quem saiu da fila neste lote foi validado agora.
            depois = {item["conferencia"].pk
                      for item in onboarding.fila(academia)}
            for pk, conferencia in antes.items():
                if pk not in depois:
                    _notificar_validado(contexto, conferencia)
            return Resultado(
                mensagem=f"{validados} cadastro(s) validado(s) em lote.",
                dados={"redirect": "importacao",
                       "avisos": list(recusados)})
        if acao == "avisar":
            conferencia = onboarding.obter_ou_criar(
                academia, dados_post.get("papel"),
                int(dados_post.get("cod_registro") or 0))
            if conferencia is None:
                raise onboarding.ErroOnboarding(
                    "Cadastro fora da sua academia.")
            nome, _reg = _nome_registro(
                conferencia.papel, conferencia.cod_registro)
            pendentes = ", ".join(
                conferencia.campos_pendentes or []) or "dados do cadastro"
            _notificar(
                contexto,
                [(conferencia.papel, conferencia.cod_registro)],
                'cadastro_pendente',
                'Falta completar seu cadastro',
                f'A administração avisou que faltam dados no seu '
                f'cadastro ({pendentes}). Abra Meu cadastro e '
                'complete para a conferência andar.',
                conferencia.papel, conferencia.cod_registro)
            return Resultado(
                mensagem=f"Aviso enviado para {nome}.",
                dados={"redirect": "importacao"})
        if acao in ("resolver", "devolver"):
            conferencia = onboarding.resolver_ou_devolver(
                academia, dados_post.get("conferencia_id"), acao, ator)
            nome, reg = _nome_registro(
                conferencia.papel, conferencia.cod_registro)
            if acao == "resolver":
                # Volta para o instrutor dar o OK; aluno nao age.
                if reg is not None and conferencia.papel == "aluno":
                    _notificar(
                        contexto,
                        [('instrutor', reg.cod_instrutor_id)],
                        'cadastro_resolvido',
                        'Divergência resolvida pela administração',
                        f'A administração resolveu a divergência do '
                        f'cadastro de {nome}. Confira de novo e '
                        'registre seu OK ou sinalize outra divergência.',
                        'aluno', conferencia.cod_registro)
            else:
                # Devolvido: quem corrige e o aluno; instrutor
                # acompanha. Admin ja agiu, nao recebe de volta.
                destinatarios = [(conferencia.papel,
                                  conferencia.cod_registro)]
                if reg is not None and conferencia.papel == "aluno":
                    destinatarios.append(
                        ('instrutor', reg.cod_instrutor_id))
                _notificar(
                    contexto, destinatarios, 'cadastro_devolvido',
                    {conferencia.papel:
                        'Seu cadastro foi devolvido para correção',
                     'instrutor':
                        'Cadastro do seu aluno devolvido'},
                    {conferencia.papel:
                        'A administração devolveu o seu cadastro '
                        'para correção. Corrija pelo Meu cadastro.',
                     'instrutor':
                        f'A administração devolveu o cadastro de '
                        f'{nome} para correção pelo aluno.'},
                    conferencia.papel, conferencia.cod_registro)
            return Resultado(mensagem="Divergencia tratada na fila.",
                             dados={"redirect": "importacao"})
    except (importacao.ErroImportacao,
            onboarding.ErroOnboarding) as erro:
        raise ErroDominio(str(erro))
    except DatabaseError:
        raise ErroDominio(
            "Nao foi possivel concluir agora. Nada foi "
            "gravado pela metade: a importacao e transacional.")
    return Resultado()


def contexto_conferencia(academia, cod_instrutor):
    contexto = {"academia": academia, "fila": [],
                "disponivel": onboarding.disponivel()}
    if academia is None or not cod_instrutor:
        contexto["aviso"] = (
            "Fila de conferencia e da academia vinculada.")
        return contexto
    contexto["fila"] = onboarding.fila(
        academia, cod_instrutor=cod_instrutor)
    return contexto


def acao_conferencia(contexto, academia, cod_instrutor, dados_post,
                     ator):
    contexto.exigir_escrita()
    try:
        cod_aluno = int(dados_post.get("cod_aluno") or 0)
        if dados_post.get("acao") == "avisar":
            nome, reg = _nome_registro("aluno", cod_aluno)
            if reg is None or reg.cod_instrutor_id != cod_instrutor:
                raise onboarding.ErroOnboarding(
                    "Aluno nao esta vinculado a este instrutor.")
            conferencia = onboarding.obter_ou_criar(
                academia, "aluno", cod_aluno)
            pendentes = ", ".join(
                (conferencia.campos_pendentes if conferencia else [])
                or []) or "dados do cadastro"
            _notificar(
                contexto, [('aluno', cod_aluno)],
                'cadastro_pendente',
                'Falta completar seu cadastro',
                f'Seu instrutor avisou que faltam dados no seu '
                f'cadastro ({pendentes}). Abra Meu cadastro e '
                'complete para ele conferir.',
                'aluno', cod_aluno)
            return Resultado(
                mensagem=f"Aviso enviado para {nome}.")
        if dados_post.get("acao") == "ok":
            onboarding.ok_instrutor(
                academia, cod_aluno, cod_instrutor, ator)
            nome, _reg = _nome_registro("aluno", cod_aluno)
            _notificar(
                contexto, [('admin', None)],
                'cadastro_ok_instrutor',
                'Instrutor deu OK no cadastro do aluno',
                f'O instrutor conferiu o cadastro de {nome} e deu '
                'OK. Valide para fechar a conferência.',
                'aluno', cod_aluno)
            return Resultado(
                mensagem="OK registrado; o admin valida e "
                         "fecha o cadastro.")
        if dados_post.get("acao") == "sinalizar":
            divergencia = (dados_post.get("divergencia", "")
                           or "").strip()
            onboarding.sinalizar(
                academia, cod_aluno, cod_instrutor,
                divergencia, ator)
            nome, _reg = _nome_registro("aluno", cod_aluno)
            _notificar(
                contexto, [('admin', None), ('aluno', cod_aluno)],
                'cadastro_sinalizado',
                {'admin': 'Divergência sinalizada no cadastro',
                 'aluno': 'Divergência no seu cadastro'},
                {'admin':
                    f'O instrutor sinalizou uma divergência no '
                    f'cadastro de {nome}: {divergencia} '
                    'Resolva ou devolva na fila.',
                 'aluno':
                    f'Seu instrutor sinalizou uma divergência no '
                    f'seu cadastro: {divergencia} '
                    'Corrija pelo Meu cadastro.'},
                'aluno', cod_aluno)
            return Resultado(
                mensagem="Divergencia sinalizada para o "
                         "admin e o aluno corrigirem.")
        return Resultado()
    except (ValueError, onboarding.ErroOnboarding) as erro:
        raise ErroDominio(str(erro))


def completar_cadastro(contexto, academia, papel, codigo, dados_post,
                       ator):
    """Resultado com mensagem/nivel, ou ErroDominio do onboarding."""
    contexto.exigir_escrita()
    try:
        if dados_post.get("acao") == "pular":
            onboarding.adiar_lembrete(academia, papel, codigo, ator)
            return Resultado(
                mensagem="Tudo bem: voce usa o sistema normal e "
                         "completa depois pelo lembrete.",
                dados={"nivel": "info"})
        antes = onboarding.obter_ou_criar(academia, papel, codigo)
        estado_antes = antes.estado if antes else None
        conferencia = onboarding.completar(
            academia, papel, codigo, dados_post, ator)
        if conferencia.estado == "completado" and \
                estado_antes != "completado":
            nome, reg = _nome_registro(papel, codigo)
            if papel == "aluno":
                # So o instrutor dele confere; admin entra depois
                # do OK, nao recebe ciencia agora.
                if reg is not None:
                    _notificar(
                        contexto,
                        [('instrutor', reg.cod_instrutor_id)],
                        'cadastro_completado',
                        'Aluno completou o cadastro',
                        f'{nome} completou o cadastro. Confira '
                        'plano/treino e registre seu OK ou sinalize '
                        'a divergência na Conferência.',
                        'aluno', codigo)
            else:
                _notificar(
                    contexto, [('admin', None)],
                    'cadastro_completado',
                    'Instrutor completou o cadastro',
                    f'{nome} completou o cadastro de instrutor. '
                    'Valide para fechar a conferência.',
                    'instrutor', codigo)
        if conferencia.estado == "completado":
            return Resultado(mensagem=(
                "Cadastro completado. O instrutor confere e "
                "o admin valida; dado sensivel novo so vale "
                "depois da validacao."))
        return Resultado(
            mensagem="Dados salvos. Ainda faltam: "
                     + ", ".join(conferencia.campos_pendentes)
                     + ". Voce pode completar depois.",
            dados={"nivel": "info"})
    except onboarding.ErroOnboarding as erro:
        raise ErroDominio(str(erro))
