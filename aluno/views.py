import uuid
import random
import logging
import mercadopago
import hashlib
import hmac
import json
import csv
import base64
import io
import re
import time
import unicodedata
import matplotlib
matplotlib.use('Agg')  # sem GUI: o servidor roda fora da thread principal
import matplotlib.pyplot as plt
from django.http import HttpResponse
from django.template.loader import render_to_string
# from weasyprint import HTML
from dateutil import parser
from django.conf import settings
from datetime import datetime, timedelta, date
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest, JsonResponse
from django.http import HttpResponseForbidden
import requests
from types import SimpleNamespace
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from supabase import create_client, Client
from .decorators import login_required_custom
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt
from datetime import datetime
from django.contrib.auth.hashers import make_password, check_password


sdk = mercadopago.SDK(settings.MERCADO_PAGO_ACCESS_TOKEN)
supabase: Client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY)
api = requests.Session()
api.headers.update({"X-API-Key": settings.API_FLASK_KEY})

logger = logging.getLogger(__name__)

def limpar_none(valor):
    # A API/banco pode devolver o texto 'None'; nunca exibir isso como nome.
    if valor is None:
        return ''
    texto = str(valor).strip()
    return '' if texto.lower() in ('none', 'null', 'undefined') else texto

def nome_completo(nome, sobrenome=None):
    return ' '.join(x for x in (limpar_none(nome), limpar_none(sobrenome)) if x)

CATALOGO_GIF_BASE = 'https://raw.githubusercontent.com/jonathann353/way-exercicios-catalogo/main/'
_catalogo_gif_cache = {'quando': 0, 'itens': []}

def _norm_exercicio(texto):
    texto = unicodedata.normalize('NFD', str(texto or '').lower())
    texto = ''.join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]', ' ', texto)).strip()

def _tokens_exercicio(texto):
    stop = {'de','da','do','das','dos','com','sem','na','no','nas','nos','em','e','a','o','barra','halteres','haltere','polia','cabo','maquina','banco','smith','guiado'}
    tokens = []
    for palavra in _norm_exercicio(texto).split():
        if len(palavra) > 3 and palavra.endswith('s'):
            palavra = palavra[:-1]
        if len(palavra) > 1 and palavra not in stop:
            tokens.append(palavra)
    return tokens

def _catalogo_gifs():
    agora = time.time()
    if _catalogo_gif_cache['itens'] and agora - _catalogo_gif_cache['quando'] < 600:
        return _catalogo_gif_cache['itens']
    try:
        resp = requests.get(CATALOGO_GIF_BASE + 'catalogo.json', timeout=5)
        resp.raise_for_status()
        dados = resp.json()
        itens = dados if isinstance(dados, list) else dados.get('exercicios', [])
        itens = [i for i in itens if isinstance(i, dict) and i.get('nome') and i.get('gif')]
        if itens:
            _catalogo_gif_cache.update(quando=agora, itens=itens)
        return itens
    except Exception:
        logger.exception('Falha ao buscar catalogo de GIFs')
        return _catalogo_gif_cache['itens']

def gif_do_exercicio(nome):
    """Resolve GIF/instrucao do catalogo Way no servidor, pelo nome."""
    alvo = _tokens_exercicio(nome)
    if not alvo:
        return '', ''
    discriminantes = {'reto','inclinado','declinado','sentado','deitado','frontal','lateral','curvada','curvado','alternada','alternado','unilateral','bilateral','livre','guiado'}
    ranking = []
    for item in _catalogo_gifs():
        tokens = _tokens_exercicio(item.get('nome', '') + ' ' + str(item.get('slug', '')).replace('-', ' '))
        if not tokens:
            continue
        if any(d in alvo and d not in tokens for d in discriminantes):
            continue
        inter = len([w for w in alvo if w in tokens])
        if not inter:
            continue
        score = (inter / min(len(alvo), len(tokens))) * 0.7 + (inter / (len(alvo) + len(tokens) - inter)) * 0.3
        if _norm_exercicio(nome) == _norm_exercicio(item.get('nome')):
            score = 1
        ranking.append((score, item))
    ranking.sort(key=lambda x: x[0], reverse=True)
    if ranking and ranking[0][0] >= 0.55 and (len(ranking) == 1 or ranking[0][0] - ranking[1][0] >= 0.08):
        item = ranking[0][1]
        return CATALOGO_GIF_BASE + item['gif'].lstrip('/'), item.get('instrucoes') or ''
    return '', ''

def so_admin(request):
    return request.session.get('papel') == 'admin'

def so_instrutor(request):
    return request.session.get('papel') == 'instrutor'

def aluno_do_instrutor(request, cod_aluno):
    if not so_instrutor(request):
        return False
    resp = supabase.table("aluno").select("Cod_instrutor").eq("cod_aluno", cod_aluno).execute()
    return bool(resp.data) and resp.data[0].get('Cod_instrutor') == request.session.get('cod_instrutor')

def pode_ver_aluno(request, cod_aluno):
    papel = request.session.get('papel')
    if papel == 'aluno':
        return request.session.get('cod_aluno') == cod_aluno
    return aluno_do_instrutor(request, cod_aluno)

def pode_agir_como_aluno(request, cod_aluno):
    return request.session.get('papel') == 'aluno' and request.session.get('cod_aluno') == cod_aluno

def pode_ver_instrutor(request, cod_instrutor):
    return so_instrutor(request) and request.session.get('cod_instrutor') == cod_instrutor

def treino_do_instrutor(request, cod_treino):
    if not so_instrutor(request):
        return False
    resp = supabase.table("treino").select("cod_instrutor").eq("cod_treino", cod_treino).execute()
    return bool(resp.data) and resp.data[0].get('cod_instrutor') == request.session.get('cod_instrutor')

def assinatura_webhook_valida(request, payment_id):
    segredo = settings.MERCADO_PAGO_WEBHOOK_SECRET
    if not segredo:
        return False

    x_signature = request.headers.get('x-signature', '')
    x_request_id = request.headers.get('x-request-id', '')

    partes = dict(
        item.split('=', 1) for item in x_signature.split(',') if '=' in item
    )
    ts = partes.get('ts')
    v1 = partes.get('v1')
    if not ts or not v1:
        return False

    manifest = f"id:{payment_id};request-id:{x_request_id};ts:{ts};"
    esperado = hmac.new(
        segredo.encode(), manifest.encode(), hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(esperado, v1)

@login_required_custom
def Aluno(request):

    if not so_admin(request):
        return render(request, '403.html', status=403)

    try:
        # Requisição GET para a API externa que lista os alunos
        response = api.get('https://api-flask-academia.onrender.com/listar/aluno')

        if response.status_code == 200:
            alunos = response.json().get('dados', [])
        else:
            alunos = []
            error_message = response.json().get('message', 'Erro desconhecido')
            messages.error(request, f"Erro ao buscar alunos: {error_message}")

    except requests.exceptions.RequestException as e:
        alunos = []
        messages.error(request, f"Erro de conexão com a API: {str(e)}")

    # Passa alunos para o template
    return render(request, 'aluno/aluno.html', {'alunos': alunos})

def editar_aluno(request, cod_aluno):
    """Admin edita qualquer aluno; instrutor, só aluno vinculado a ele.

    Ambos a partir da própria área (modal), sem impersonação.
    """
    eh_admin = so_admin(request)
    if not eh_admin and not aluno_do_instrutor(request, cod_aluno):
        return render(request, '403.html', status=403)
    destino = 'dashboard' if eh_admin else 'dashboard_instrutor'
    destino_kwargs = {} if eh_admin else {'cod_instrutor': request.session.get('cod_instrutor')}
    if request.method != "POST":
        return redirect(destino, **destino_kwargs)

    def inteiro(valor):
        try:
            return int(valor) if valor not in (None, '') else None
        except (TypeError, ValueError):
            return None

    nome_completo = (request.POST.get("nome") or '').strip()
    sobrenome = (request.POST.get("sobrenome") or '').strip()
    if "sobrenome" not in request.POST and ' ' in nome_completo:
        nome_completo, sobrenome = nome_completo.split(' ', 1)
    dados = {
        "nome": nome_completo,
        "sobrenome": sobrenome,
        "documento": (request.POST.get("cpf") or '').strip(),
        "email": (request.POST.get("email") or '').strip(),
        "telefone": (request.POST.get("telefone") or '').strip(),
        "status": request.POST.get("status") in ('Ativo', 'True', 'on', 'true'),
        "Cod_instrutor": inteiro(request.POST.get("Cod_instrutor")),
        "Cod_plano": inteiro(request.POST.get("plano")),
    }
    if not dados["nome"]:
        messages.error(request, 'Informe o nome do aluno.')
        return redirect(destino, **destino_kwargs)
    if not eh_admin:
        # Instrutor não transfere aluno nem troca plano pelo modal dele.
        dados.pop("Cod_instrutor", None)
        dados.pop("Cod_plano", None)
    dados = {k: v for k, v in dados.items() if v not in (None, '') or k == 'status'}
    try:
        supabase.table("aluno").update(dados).eq("cod_aluno", cod_aluno).execute()
        messages.success(request, 'Aluno atualizado com sucesso!')
    except Exception as e:
        messages.error(request, f'Erro ao atualizar aluno: {str(e)}')
    return redirect(destino, **destino_kwargs)


def editar_instrutor(request, cod_instrutor):
    """Admin edita o instrutor a partir da área dele (modal)."""
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != "POST":
        return redirect('dashboard')
    nome = (request.POST.get("nome") or '').strip()
    if not nome:
        messages.error(request, 'Informe o nome do instrutor.')
        return redirect('dashboard')
    dados = {
        "nome": nome,
        "num_confef": (request.POST.get("num_confef") or '').strip() or None,
        "telefone": (request.POST.get("telefone") or '').strip() or None,
        "email": (request.POST.get("email") or '').strip() or None,
        "funcao": (request.POST.get("funcao") or '').strip() or None,
        "status": request.POST.get("status") in ('Ativo', 'True', 'on', 'true'),
    }
    try:
        supabase.table("instrutor").update(dados).eq("cod_instrutor", cod_instrutor).execute()
        messages.success(request, 'Instrutor atualizado com sucesso!')
    except Exception as e:
        messages.error(request, f'Erro ao atualizar instrutor: {str(e)}')
    return redirect('dashboard')


def _excluir_com_fallback(tabela, coluna, codigo, rotulo):
    """Exclui de verdade; se vínculo (FK) impedir, inativa e avisa.

    Retorna (ok, mensagem). Nunca quebra vínculo nem apaga histórico
    financeiro/avaliativo ligado ao registro.
    """
    try:
        supabase.table(tabela).delete().eq(coluna, codigo).execute()
        return True, f'{rotulo} excluído com sucesso!'
    except Exception:
        try:
            supabase.table(tabela).update({"status": False}).eq(coluna, codigo).execute()
            return True, (f'{rotulo} tem registros vinculados (treinos, pagamentos ou '
                          'avaliações), então não foi apagado: foi inativado.')
        except Exception as e:
            return False, f'Erro ao excluir {rotulo.lower()}: {str(e)}'


def excluir_aluno(request, cod_aluno):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != "POST":
        return redirect('dashboard')
    ok, msg = _excluir_com_fallback("aluno", "cod_aluno", cod_aluno, 'Aluno')
    (messages.success if ok else messages.error)(request, msg)
    return redirect('dashboard')


def excluir_instrutor(request, cod_instrutor):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != "POST":
        return redirect('dashboard')
    ok, msg = _excluir_com_fallback("instrutor", "cod_instrutor", cod_instrutor, 'Instrutor')
    (messages.success if ok else messages.error)(request, msg)
    return redirect('dashboard')

def perfil(request, cod_aluno):
    aluno = {}
    treinos = []
    avaliacoes = []
    ultima_avaliacao = None
    mapa_instrutores = {}
    dia = datetime.now()
    data_formatada = dia.strftime('%d/%m/%Y')
    ano = datetime.now().year

    if not pode_ver_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    # 🔍 Buscar dados do aluno
    try:
        url_aluno = f'https://api-flask-academia.onrender.com/busca/aluno/{cod_aluno}'
        response = api.get(url_aluno)

        if response.status_code == 200:
            dados = response.json()
            dados_aluno = dados.get('dados', [])
            aluno = dados_aluno[0] if dados_aluno else {}
        else:
            messages.error(request, "Erro ao buscar dados do aluno.")
    except Exception as e:
        messages.error(request, f"Erro na API de aluno: {str(e)}")

    # 🔍 Buscar dados dos instrutores
    try:
        url_instrutor = 'https://api-flask-academia.onrender.com/listar/instrutor'
        response = api.get(url_instrutor)

        if response.status_code == 200:
            dados_instrutores_raw = response.json()
            dados_instrutores = dados_instrutores_raw.get('dados', [])

            mapa_instrutores = {
                int(instrutor.get('cod_instrutor')): instrutor.get('nome')
                for instrutor in dados_instrutores if isinstance(instrutor, dict)
            }

            print("Instrutores formatados:", mapa_instrutores)

        else:
            messages.error(request, "Erro ao buscar dados dos instrutores.")
    except Exception as e:
        messages.error(request, f"Erro na API de instrutores: {str(e)}")

    cod_instrutor = None  # Define fora do if para evitar UnboundLocalError

    if aluno:
        aluno['status'] = 'Ativo' if aluno.get('status') else 'Inativo'

        # Captura e força o tipo inteiro
        cod_instrutor_raw = aluno.get('Cod_instrutor') or aluno.get('cod_instrutor')
        try:
            cod_instrutor = int(cod_instrutor_raw) if cod_instrutor_raw else None
        except (ValueError, TypeError):
            cod_instrutor = None

        # Usa mapa_instrutores com int nas chaves
        aluno['nome_instrutor'] = mapa_instrutores.get(cod_instrutor, 'Não atribuído')
        print("dados_instrutores:", dados_instrutores)
        print("tipo dos itens:", [type(instrutor) for instrutor in dados_instrutores])
        dados_instrutores_raw = response.json()
        dados_instrutores = dados_instrutores_raw.get('dados', [])

        mapa_instrutores = {
            int(instrutor.get('cod_instrutor')): instrutor.get('nome')
            for instrutor in dados_instrutores if isinstance(instrutor, dict) and instrutor.get('cod_instrutor') is not None
        }

    # 🔍 Buscar treinos e exercícios
        try:
            url_treinos = f'https://api-flask-academia.onrender.com/detalhes/treino/aluno/{cod_aluno}'
            response = api.get(url_treinos)

            if response.status_code == 200:
                dados_treinos = response.json()

                if isinstance(dados_treinos, list):
                    for item in dados_treinos:
                        treino_data = item.get('treino', {})

                        # Conversão segura das datas
                        data_inicio = treino_data.get('data_inicio')
                        data_final = treino_data.get('data_final')

                        try:
                            data_inicio = datetime.strptime(data_inicio, '%Y-%m-%d').date() if data_inicio else None
                        except Exception:
                            data_inicio = None

                        try:
                            data_final = datetime.strptime(data_final, '%Y-%m-%d').date() if data_final else None
                        except Exception:
                            data_final = None

                        treino = {
                            'cod_treino': treino_data.get('cod_treino'),
                            'tipo_treino': treino_data.get('tipo_treino'),
                            'objetivo': treino_data.get('objetivo'),
                            'observacoes': treino_data.get('observacoes'),
                            'data_inicio': data_inicio,
                            'data_final': data_final,
                            'exercicios': []
                        }

                        exercicios = treino_data.get('exercicios', [])
                        for ex in exercicios:
                            # API Flask/tabela exercicio usam 'exercicio' e
                            # 'repeticao'; aceita tambem os nomes antigos.
                            nome_ex = (ex.get('exercicio') or ex.get('nome_exercicio')
                                       or ex.get('nome') or '')
                            if str(nome_ex).strip().lower() in ('none', 'null'):
                                nome_ex = ''
                            gif_url = ex.get('gif_url') or ex.get('gif') or ex.get('url_gif') or ex.get('imagem') or ''
                            gif_instrucao = ''
                            if not gif_url and nome_ex:
                                gif_url, gif_instrucao = gif_do_exercicio(nome_ex)
                            treino['exercicios'].append({
                                'cod_exercicio': ex.get('cod_exercicio'),
                                'nome_exercicio': nome_ex,
                                'serie': ex.get('serie'),
                                'repeticoes': ex.get('repeticao', ex.get('repeticoes')),
                                'carga': ex.get('carga'),
                                'intervalo': ex.get('intervalo'),
                                'observacao': ex.get('observacao'),
                                'concluido': ex.get('concluido', False),
                                'gif_url': gif_url,
                                'gif_instrucao': gif_instrucao
                            })

                        treinos.append(treino)
            else:
                messages.error(request, "Erro ao buscar dados dos treinos.")
        except Exception as e:
            messages.error(request, f"Erro na API de treinos: {str(e)}")

    # 🔍 Buscar avaliações
    try:
        url = f'https://api-flask-academia.onrender.com/avaliacoes/do/aluno/{cod_aluno}'
        response = api.get(url, timeout=10)

        if response.status_code == 200:
            dados = response.json()
            lista_avaliacoes = dados.get('avaliacoes', [])

            for item in lista_avaliacoes:
                avaliacao = SimpleNamespace(**item)
                if hasattr(avaliacao, 'data_avaliacao') and isinstance(avaliacao.data_avaliacao, str):
                    try:
                        avaliacao.data_avaliacao = datetime.strptime(avaliacao.data_avaliacao, '%Y-%m-%d').date()
                    except ValueError:
                        pass
                avaliacoes.append(avaliacao)

            avaliacoes = sorted(avaliacoes, key=lambda x: x.data_avaliacao, reverse=True)
            ultima_avaliacao = avaliacoes[0] if avaliacoes else None
        else:
            messages.error(request, "Erro ao buscar avaliações.")
    except Exception as e:
        messages.error(request, f"Erro na API de avaliações: {str(e)}")

    # 🔥 Buscar pagamentos no Supabase
    try:
        pagamentos_resp = supabase.table('pagamentos').select("*").eq("aluno", cod_aluno).order("criado_em", desc=True).execute()
        pagamentos = pagamentos_resp.data or []

        for pag in pagamentos:
            if 'criado_em' in pag and pag['criado_em']:
                pag['criado_em'] = parser.parse(pag['criado_em'])
    except Exception as e:
        messages.error(request, f"Erro ao buscar pagamentos: {str(e)}")
        pagamentos = []

    # 🔍 Pega o último pagamento (se tiver)
    ultimo_pagamento = pagamentos[0] if pagamentos else None

    # 🔥 Calcular progresso (peso e IMC)
    peso_diferenca = None
    peso_percentual = None
    imc_diferenca = None
    imc_percentual = None

    if len(avaliacoes) >= 2:
        atual = avaliacoes[0]
        anterior = avaliacoes[1]

        try:
            peso_diferenca = round(atual.peso - anterior.peso, 2)
            peso_percentual = round((peso_diferenca / anterior.peso) * 100, 2)

            imc_diferenca = round(atual.imc - anterior.imc, 2)
            imc_percentual = round((imc_diferenca / anterior.imc) * 100, 2)

        except (TypeError, ZeroDivisionError):
            peso_diferenca = None
            peso_percentual = None
            imc_diferenca = None
            imc_percentual = None

    # Extrair dados para gráfico
    meta = ultima_avaliacao.meta if ultima_avaliacao else None
    labels = [a.data_avaliacao.strftime('%d/%m') for a in avaliacoes if a.data_avaliacao]
    pesos = [a.peso for a in avaliacoes]
    imcs = [a.imc for a in avaliacoes]
    
    # 🔥 Contador decrescente do treino (dias restantes)
    dias_restantes_treino = None

    try:
        treino_ativo = None
        hoje = datetime.now().date()

        for treino in treinos:
            data_final = treino.get('data_final')
            if data_final:
                try:
                    data_final_convertida = datetime.strptime(data_final, '%Y-%m-%d').date()
                    if data_final_convertida >= hoje:
                        treino_ativo = treino
                        break
                except Exception:
                    continue

        if treino_ativo:
            data_final = datetime.strptime(treino_ativo.get('data_final'), '%Y-%m-%d').date()
            dias_restantes_treino = (data_final - hoje).days

    except Exception as e:
        dias_restantes_treino = None

    # 🔥 Treino do dia: o que começa hoje; senão o vigente hoje;
    # senão o mais recente, rotulado honestamente na tela.
    hoje = date.today()
    treino_hoje = None
    treino_hoje_eh_hoje = False
    for treino in treinos:
        if treino.get('data_inicio') == hoje:
            treino_hoje = treino
            treino_hoje_eh_hoje = True
            break
    if treino_hoje is None:
        for treino in treinos:
            inicio, fim = treino.get('data_inicio'), treino.get('data_final')
            if inicio and fim and inicio <= hoje <= fim:
                treino_hoje = treino
                treino_hoje_eh_hoje = True
                break
    if treino_hoje is None and treinos:
        treino_hoje = max(
            treinos,
            key=lambda t: t.get('data_inicio') or date.min)

    # 🔥 Contexto final
    contexto = {
        'cod_aluno': cod_aluno,
        'treinos': treinos,
        'treino_hoje': treino_hoje,
        'treino_hoje_eh_hoje': treino_hoje_eh_hoje,
        'aluno': aluno,
        'data_formatada': data_formatada,
        'ano': ano,
        'avaliacoes': avaliacoes,
        'ultima_avaliacao': ultima_avaliacao,
        'peso_diferenca': peso_diferenca,
        'peso_percentual': peso_percentual,
        'imc_diferenca': imc_diferenca,
        'imc_percentual': imc_percentual,
        'grafico_labels': labels,
        'grafico_pesos': pesos,
        'grafico_imcs': imcs,
        'meta_peso': meta,

        # 🔥 Pagamentos
        'pagamentos': pagamentos,
        'qr_code': ultimo_pagamento.get('qr_code') if ultimo_pagamento else None,
        'qr_code_base64': ultimo_pagamento.get('qr_code_base64') if ultimo_pagamento else None,
        'status': ultimo_pagamento.get('status') if ultimo_pagamento else None,
        'valor': ultimo_pagamento.get('valor') if ultimo_pagamento else None,

        # 🔥 Dias restantes do treino
        'dias_restantes_treino': dias_restantes_treino,
    }

    return render(request, 'aluno/perfil.html', contexto)


def listar_treinos_do_aluno(request, cod_aluno):

    if not pode_ver_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    if request.method != "GET":
        return JsonResponse({"message": "Método não permitido."}, status=405)

    try:
        url = f"{BASE_URL}/detalhes/treino/aluno/{cod_aluno}"
        response = api.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()

        return JsonResponse(data, safe=False)
    except requests.exceptions.RequestException as e:
        return JsonResponse({"message": "Erro ao consultar treinos.", "erro": str(e)}, status=400)

    
def atualizar_status(request, cod_exercicio, cod_aluno):

    if not pode_agir_como_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    if request.method == 'POST':
        status = request.POST.get('status') == 'on'  # Checkbox retorna 'on' se estiver marcado

        dados = {
            'concluido': status
        }

        url_api = f"https://api-flask-academia.onrender.com/atualizar/exercicio/{cod_exercicio}"

        try:
            response = requests.put(url_api, json=dados, timeout=5)

            if response.status_code == 200:
                messages.success(request, 'Status do exercício atualizado com sucesso!')
            else:
                erro = response.json().get('message', 'Erro desconhecido')
                messages.error(request, f"Erro da API: {erro}")
        except requests.exceptions.RequestException as e:
            messages.error(request, f"Erro ao conectar com API: {e}")

        return redirect('perfil', cod_aluno=cod_aluno)

    return render(request, 'aluno/perfil.html', {'cod_exercicio': cod_exercicio, 'cod_aluno': cod_aluno})



def cadastrar_aluno(request):

    if not so_admin(request):
        return render(request, '403.html', status=403)

    if request.method == 'POST':
        aluno = {
            'nome': request.POST.get('nome'),
            'sobrenome': request.POST.get('sobrenome', ''),
            'documento': request.POST.get('cpf'),
            'email': request.POST.get('email'),
            'telefone': request.POST.get('telefone'),
            'Cod_instrutor': request.POST.get('Cod_instrutor'),
            'status': request.POST.get('status') in ('Ativo', 'True', 'on'),
            'data_nascimento': request.POST.get('data_nascimento'),
            'sexo': request.POST.get('sexo'),
            'Cod_plano': request.POST.get('plano')
        }

        try:
            response = api.post('https://api-flask-academia.onrender.com/inserir/aluno', json=aluno)
            if response.status_code == 201:
                messages.success(request, 'Aluno cadastrado com sucesso!')
            else:
                messages.error(request, f'Erro ao cadastrar aluno: {response.json().get("erro", "Erro desconhecido")}')
        except requests.exceptions.RequestException as e:
            messages.error(request, f'Erro ao conectar com a API: {str(e)}')

    return redirect('dashboard')

def graficos(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    url = 'https://api-flask-academia.onrender.com/listar/aluno'

    try:
        response = api.get(url, timeout=10)
        response.raise_for_status()
        alunos = response.json()

        ativos = sum(1 for aluno in alunos if aluno.get('status') == True)
        inativos = sum(1 for aluno in alunos if aluno.get('status') == False)

        labels = ['Ativos', 'Inativos']
        data = [ativos, inativos]

    except Exception as e:
        print(f"Erro na API: {e}")
        labels = ['Ativos', 'Inativos']
        data = [0, 0]

    return render(request, 'aluno/dashboard.html', {
        'labels': labels,
        'data': data
    })  

@login_required_custom
def dashboard(request):
    alunos = []
    dados_api = []
    mapa_instrutores = {}

    if not so_admin(request):
        return render(request, '403.html', status=403)

    # --- Consulta de alunos ---
    try:
        response = api.get('https://api-flask-academia.onrender.com/listar/aluno', timeout=10)

        if response.status_code == 200:
            dados_api = response.json().get('dados', [])
        else:
            dados_api = []
            error_message = response.json().get('message', 'Erro desconhecido')
            messages.error(request, f"Erro ao buscar alunos: {error_message}")

    except requests.exceptions.RequestException as e:
        dados_api = []
        messages.error(request, f"Erro de conexão com a API: {str(e)}")

    # --- Consulta de instrutores ---
    instrutores = []
    try:
        response_instrutor = api.get('https://api-flask-academia.onrender.com/listar/instrutor', timeout=10)

        if response_instrutor.status_code == 200:
            dados_instrutor = response_instrutor.json().get('dados', [])
            instrutores = dados_instrutor

            mapa_instrutores = {
                instrutor['cod_instrutor']: instrutor['nome']
                for instrutor in instrutores
            }

        else:
            error_message = response_instrutor.json().get('message', 'Erro desconhecido')
            messages.error(request, f"Erro ao buscar instrutores: {error_message}")

    except requests.exceptions.RequestException as e:
        messages.error(request, f"Erro de conexão com a API (instrutores): {str(e)}")

    # --- Processa os alunos ---
    total_inativos = 0  # Variável para contar inativos

    for aluno in dados_api:
        status = 'Ativo' if aluno.get('status') else 'Inativo'
        aluno['status'] = status

        if status == 'Inativo':
            total_inativos += 1  # Incrementa se for inativo

        aluno['nome'] = limpar_none(aluno.get('nome'))
        aluno['sobrenome'] = limpar_none(aluno.get('sobrenome'))
        aluno['documento'] = limpar_none(aluno.get('documento') or aluno.get('cpf'))
        cod_instrutor = aluno.get('Cod_instrutor')
        aluno['nome_instrutor'] = mapa_instrutores.get(cod_instrutor, 'Não atribuído')

        alunos.append(aluno)

    total_alunos = len(alunos)
    total_instrutores = len(instrutores)

    # --- Pagamentos reais (tabela pagamentos) ---
    pagamentos_recentes = []
    faturamento_aprovado = 0
    faturamento_pendente = 0
    qtd_aprovados = 0
    qtd_pendentes = 0
    try:
        resp_pag = supabase.table("pagamentos").select("*").order("criado_em", desc=True).limit(50).execute()
        pagamentos_recentes = resp_pag.data or []
        for pag in pagamentos_recentes:
            valor_pag = float(pag.get('valor') or 0)
            status_pag = str(pag.get('status') or '').lower()
            if status_pag in ('approved', 'aprovado'):
                faturamento_aprovado += valor_pag
                qtd_aprovados += 1
            elif status_pag in ('pending', 'pendente', 'in_process'):
                faturamento_pendente += valor_pag
                qtd_pendentes += 1
    except Exception:
        pagamentos_recentes = []

    soma_valores = faturamento_aprovado
    ultimo_valor_pago = float(pagamentos_recentes[0].get('valor') or 0) if pagamentos_recentes else 0

    # --- Carga de alunos por instrutor ---
    carga = {}
    for aluno in alunos:
        cod = aluno.get('Cod_instrutor')
        if cod is not None:
            carga[cod] = carga.get(cod, 0) + 1
    for instrutor in instrutores:
        instrutor['total_alunos'] = carga.get(instrutor.get('cod_instrutor'), 0)
    instrutor_menor_carga = min(instrutores, key=lambda i: i.get('total_alunos', 0), default=None)

    # --- Avaliações por instrutor (relatório) ---
    avaliacoes_por_instrutor = {}
    try:
        resp_aval = supabase.table("avaliacao_fisica").select("cod_instrutor").limit(1000).execute()
        for aval in (resp_aval.data or []):
            cod = aval.get('cod_instrutor')
            if cod is not None:
                avaliacoes_por_instrutor[cod] = avaliacoes_por_instrutor.get(cod, 0) + 1
    except Exception:
        avaliacoes_por_instrutor = {}
    for instrutor in instrutores:
        instrutor['total_avaliacoes'] = avaliacoes_por_instrutor.get(instrutor.get('cod_instrutor'), 0)

    # --- Agenda de aulas experimentais (tabela nova, pode ainda não existir) ---
    aulas_experimentais = []
    agenda_disponivel = True
    try:
        resp_agenda = supabase.table("aulas_experimentais").select("*").order("data_aula", desc=False).limit(20).execute()
        aulas_experimentais = resp_agenda.data or []
        for aula in aulas_experimentais:
            aula['nome_instrutor'] = mapa_instrutores.get(aula.get('cod_instrutor'), 'Não atribuído')
    except Exception:
        agenda_disponivel = False
        aulas_experimentais = []

    planos = consultar_planos_supabase()
    return render(request, 'aluno/dashboard.html', {
        'alunos': alunos,
        'total_alunos': total_alunos,
        'total_instrutores': total_instrutores,
        'total_inativos': total_inativos,
        'total_ativos': total_alunos - total_inativos,
        'instrutores': instrutores,
        'instrutores_carga': sorted(instrutores, key=lambda i: i.get('total_alunos', 0), reverse=True),
        'instrutor_menor_carga': instrutor_menor_carga,
        'soma_valores': soma_valores,
        'ultimo_pagamento': ultimo_valor_pago,
        'planos': planos,
        'pagamentos_recentes': pagamentos_recentes,
        'faturamento_aprovado': faturamento_aprovado,
        'faturamento_pendente': faturamento_pendente,
        'qtd_aprovados': qtd_aprovados,
        'qtd_pendentes': qtd_pendentes,
        'aulas_experimentais': aulas_experimentais,
        'agenda_disponivel': agenda_disponivel,
    })
    
def cadastrar_instrutor(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    nome = (request.POST.get('nome') or '').strip()
    if not nome:
        messages.error(request, 'Informe o nome do instrutor.')
        return redirect('dashboard')
    try:
        supabase.table("instrutor").insert({
            "nome": nome,
            "num_confef": request.POST.get('num_confef') or None,
            "telefone": request.POST.get('telefone') or None,
            "funcao": request.POST.get('funcao') or None,
            "email": request.POST.get('email') or None,
            "status": True,
        }).execute()
        messages.success(request, 'Instrutor cadastrado com sucesso!')
    except Exception as e:
        messages.error(request, f'Erro ao cadastrar instrutor: {str(e)}')
    return redirect('dashboard')

def gerenciar_plano(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    nome = (request.POST.get('nome') or '').strip()
    try:
        valor_mensal = float((request.POST.get('valor_mensal') or '0').replace(',', '.'))
        matricula = float((request.POST.get('matricula') or '0').replace(',', '.'))
    except ValueError:
        messages.error(request, 'Valor do plano inválido.')
        return redirect('dashboard')
    if not nome or valor_mensal <= 0:
        messages.error(request, 'Informe nome e valor mensal do plano.')
        return redirect('dashboard')
    dados = {"nome": nome, "valor_mensal": valor_mensal, "matricula": matricula}
    plano_id = request.POST.get('plano_id')
    try:
        if plano_id:
            supabase.table("planos").update(dados).eq("id", int(plano_id)).execute()
            messages.success(request, 'Plano atualizado com sucesso!')
        else:
            supabase.table("planos").insert(dados).execute()
            messages.success(request, 'Plano criado com sucesso!')
    except Exception as e:
        messages.error(request, f'Erro ao salvar plano: {str(e)}')
    return redirect('dashboard')

def agendar_aula_experimental(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    nome = (request.POST.get('nome') or '').strip()
    cod_instrutor = request.POST.get('cod_instrutor')
    data_aula = request.POST.get('data_aula')
    hora_aula = request.POST.get('hora_aula')
    if not (nome and cod_instrutor and data_aula and hora_aula):
        messages.error(request, 'Preencha nome, instrutor, data e horário da aula experimental.')
        return redirect('dashboard')
    try:
        supabase.table("aulas_experimentais").insert({
            "nome": nome,
            "email": request.POST.get('email') or None,
            "telefone": request.POST.get('telefone') or None,
            "tipo": request.POST.get('tipo') or 'visitante',
            "cod_plano_interesse": int(request.POST['cod_plano_interesse']) if request.POST.get('cod_plano_interesse') else None,
            "cod_instrutor": int(cod_instrutor),
            "data_aula": data_aula,
            "hora_aula": hora_aula,
            "objetivo": request.POST.get('objetivo') or None,
            "observacoes": request.POST.get('observacoes') or None,
            "status": "agendada",
        }).execute()
        messages.success(request, 'Aula experimental agendada com sucesso!')
    except Exception:
        messages.error(request, 'Não foi possível agendar: a tabela aulas_experimentais ainda não existe no Supabase. Rode o SQL de criação uma vez e tente de novo.')
    return redirect('dashboard')

def relatorio_csv(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    alunos = []
    instrutores = []
    try:
        resp = api.get('https://api-flask-academia.onrender.com/listar/aluno', timeout=10)
        if resp.status_code == 200:
            alunos = resp.json().get('dados', [])
    except requests.exceptions.RequestException:
        alunos = []
    try:
        resp = api.get('https://api-flask-academia.onrender.com/listar/instrutor', timeout=10)
        if resp.status_code == 200:
            instrutores = resp.json().get('dados', [])
    except requests.exceptions.RequestException:
        instrutores = []
    mapa = {i.get('cod_instrutor'): i.get('nome') for i in instrutores}
    carga = {}
    for aluno in alunos:
        cod = aluno.get('Cod_instrutor')
        if cod is not None:
            carga[cod] = carga.get(cod, 0) + 1
    pagamentos = []
    try:
        pagamentos = supabase.table("pagamentos").select("*").order("criado_em", desc=True).limit(500).execute().data or []
    except Exception:
        pagamentos = []
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="relatorio-academia.csv"'
    writer = csv.writer(response, delimiter=';')
    writer.writerow(['Relatório da academia', date.today().isoformat()])
    writer.writerow([])
    writer.writerow(['Instrutor', 'Alunos vinculados'])
    for instrutor in instrutores:
        writer.writerow([instrutor.get('nome'), carga.get(instrutor.get('cod_instrutor'), 0)])
    writer.writerow([])
    writer.writerow(['Aluno', 'Email', 'Telefone', 'Status', 'Instrutor'])
    for aluno in alunos:
        writer.writerow([aluno.get('nome'), aluno.get('email'), aluno.get('telefone'),
                         'Ativo' if aluno.get('status') else 'Inativo',
                         mapa.get(aluno.get('Cod_instrutor'), 'Não atribuído')])
    writer.writerow([])
    writer.writerow(['Pagamento', 'Aluno (código)', 'Valor', 'Status', 'Criado em'])
    for pag in pagamentos:
        writer.writerow([pag.get('mp_payment_id'), pag.get('aluno'), pag.get('valor'),
                         pag.get('status'), pag.get('criado_em')])
    return response


def buscar_global(request):

    if not so_admin(request):
        return render(request, '403.html', status=403)

    q = request.GET.get('q', '')
    resultados = Aluno.objects.filter(
        q(nome__icontains=q) | q(cpf__icontains=q) | q(email__icontains=q)
    )
    return render(request, 'resultados_busca.html', {'resultados': resultados})

def filtrar_alunos(request):

    if not so_admin(request):
        return render(request, '403.html', status=403)

    status = request.GET.get('status')
    

    alunos = Aluno.objects.all()

    if status:
        alunos = alunos.filter(status=status)

    return render(request, 'alunos_filtrados.html', {'alunos': alunos})

    
def logout_view(request):
    request.session.flush()
    return redirect('login')

def login_view(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')

        try:
            # Buscar usuário no Supabase
            response = supabase.table("auth_user").select("*").eq("username", username).execute()
            user_data = response.data

            if user_data:
                user = user_data[0]
                stored_password_hash = user['password']

                senha_ok = check_password(password, stored_password_hash)
                if not senha_ok and len(stored_password_hash) == 64:
                    # Hash antigo em SHA-256 puro: confere e migra para hash forte
                    if hmac.compare_digest(
                        hashlib.sha256(password.encode()).hexdigest(),
                        stored_password_hash,
                    ):
                        senha_ok = True
                        supabase.table("auth_user").update(
                            {"password": make_password(password)}
                        ).eq("id", user['id']).execute()

                if senha_ok:
                    request.session.flush()
                    # Salvar dados na sessão
                    request.session['username'] = user['username']
                    request.session['user_id'] = user['id']

                    # Verifica se é superusuário
                    if user.get('is_superuser', False):
                        request.session['papel'] = 'admin'
                        return redirect('dashboard')

                    # Verifica se é instrutor
                    instrutor_response = supabase.table("instrutor").select("cod_instrutor").eq("ID_auth", user['id']).execute()
                    instrutor_data = instrutor_response.data

                    if instrutor_data:
                        cod_instrutor = instrutor_data[0]['cod_instrutor']
                        request.session['papel'] = 'instrutor'
                        request.session['cod_instrutor'] = cod_instrutor
                        return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

                    # Verifica se é aluno
                    aluno_response = supabase.table("aluno").select("cod_aluno").eq("ID_auth", user['id']).execute()
                    aluno_data = aluno_response.data

                    if aluno_data:
                        cod_aluno = aluno_data[0]['cod_aluno']
                        request.session['papel'] = 'aluno'
                        request.session['cod_aluno'] = cod_aluno
                        return redirect('perfil', cod_aluno=cod_aluno)

                    request.session.flush()
                    messages.error(request, "Usuário autenticado, mas não vinculado como aluno ou instrutor.")
                    return redirect('login')

                else:
                    request.session.flush()
                    return render(request, 'accounts/login.html', {'error': 'Senha incorreta.'})
            else:
                request.session.flush()
                return render(request, 'accounts/login.html', {'error': 'Usuário não encontrado.'})

        except Exception as e:
            return render(request, 'accounts/login.html', {'error': f'Erro no login: {str(e)}'})

    return render(request, 'accounts/login.html')

##################instrutor########################
# URL base da API Flask hospedada no Render
BASE_URL = 'https://api-flask-academia.onrender.com'

def obter_nome_instrutor(data):
    """Extrai o nome do instrutor, tentando vários formatos conhecidos."""
    try:
        nome = (
            (data.get('instrutor') or {}).get('nome') or
            (data.get('instrutor') or {}).get('nome_instrutor') or
            data.get('instrutor_nome') or
            data.get('nome_instrutor')
        )
        if not nome:
            logger.warning(f'Nome do instrutor não encontrado nos dados: {data}')
            return 'Nome não disponível'
        return nome
    except Exception as e:
        logger.error(f'Erro ao obter nome do instrutor: {e}')
        return 'Nome não disponível'


def dashboard_instrutor(request, cod_instrutor):
    dia = datetime.today().strftime('%d/%m/%Y')

    if not pode_ver_instrutor(request, cod_instrutor):
        return render(request, '403.html', status=403)

    # Primeiro busca os dados dos alunos do instrutor
    try:
        url = f'{BASE_URL}/alunos/do/instrutor/{cod_instrutor}'
        response = api.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()

        print(f"DEBUG dashboard instrutor cod_instrutor={cod_instrutor}: {data}")

        alunos = data.get('alunos', [])

        for aluno in alunos:
            cod_aluno = aluno.get('cod_aluno')

            # Tenta usar o status da API primeiro
            status_api = aluno.get('status')

            if status_api in ['Ativo', 'Inativo']:
                aluno['status'] = status_api
            else:
                try:
                    result = supabase.table('pagamentos') \
                        .select('status') \
                        .eq('aluno', cod_aluno) \
                        .order('criado_em', desc=True) \
                        .limit(1) \
                        .execute()

                    pagamentos = result.data or []
                    status_pagamento = pagamentos[0]['status'] if pagamentos else None
                    aluno['status'] = 'Ativo' if status_pagamento == 'aprovado' else 'Inativo'

                except Exception as e:
                    print(f"Erro ao buscar status do aluno {cod_aluno}: {e}")
                    aluno['status'] = 'Inativo'


        instrutor_id = data.get('instrutor_id') or cod_instrutor
        mapa_alunos = {aluno['cod_aluno']: aluno['nome'] for aluno in alunos}
        alunos_ids = list(mapa_alunos.keys())

    except requests.exceptions.RequestException as e:
        return render(request, 'instrutor/dashboard.html', {
            'cod_instrutor': cod_instrutor,
            'instrutor_nome': 'Nome não disponível',
            'alunos': [],
            'dia': dia,
            'year': datetime.now().year,
            'treino_count': 0,
            'avaliacao_count': 0,
            'ultimos_treinos': [],
            'ultimas_avaliacoes': [],
            'mapa_alunos': {},
            'alunos_ids': [],
            'avaliacoes_mes': 0,
            'alunos_ativos': 0,
            'alunos_inativos': 0,
            'treinos_semana_labels': [],
            'treinos_semana_valores': [],
            'error': 'Erro ao se comunicar com a API.',
            'exception': str(e)
        })

    # Busca a lista de instrutores para obter o nome
    try:
        url_instrutor = 'https://api-flask-academia.onrender.com/listar/instrutor'
        resp_instrutor = api.get(url_instrutor, timeout=10)
        resp_instrutor.raise_for_status()

        dados_instrutor = resp_instrutor.json().get('dados', [])
        mapa_instrutores = {
            instrutor.get('cod_instrutor'): instrutor.get('nome')
            for instrutor in dados_instrutor
        }

        instrutor_nome = mapa_instrutores.get(instrutor_id, 'Nome não disponível')

    except requests.exceptions.RequestException as e:
        instrutor_nome = 'Nome não disponível'
        print(f"Erro ao buscar instrutor: {e}")
    
    # Últimos 5 treinos do instrutor
    try:
        treinos_resp = supabase \
            .table('treino') \
            .select('cod_treino, tipo_treino, data_inicio, cod_aluno') \
            .eq('cod_instrutor', cod_instrutor) \
            .order('data_inicio', desc=True) \
            .limit(5) \
            .execute()
        ultimos_treinos = treinos_resp.data or []
    except Exception as e:
        print(f"Erro ao buscar treinos: {e}")
        ultimos_treinos = []

    # Últimas 5 avaliações físicas do instrutor
    try:
        aval_resp = supabase \
            .table('avaliacao_fisica') \
            .select('id, data_avaliacao, cod_aluno') \
            .eq('cod_instrutor', cod_instrutor) \
            .order('data_avaliacao', desc=True) \
            .limit(5) \
            .execute()
        ultimas_avaliacoes = aval_resp.data or []
    except Exception as e:
        print(f"Erro ao buscar avaliações: {e}")
        ultimas_avaliacoes = []

    # ➕ Contador de treinos do instrutor
    try:
        treino_resp = supabase.table('treino').select('cod_treino', count='exact').eq('cod_instrutor', cod_instrutor).execute()
        treino_count = treino_resp.count or 0
    except Exception as e:
        print(f"Erro ao contar treinos: {e}")
        treino_count = 0

    # ➕ Contador de avaliações físicas feitas pelo instrutor
    try:
        aval_resp = supabase.table('avaliacao_fisica').select('id', count='exact').eq('cod_instrutor', cod_instrutor).execute()
        avaliacao_count = aval_resp.count or 0
    except Exception as e:
        print(f"Erro ao contar avaliações: {e}")
        avaliacao_count = 0

    # --- Dados reais para os gráficos ---
    alunos_ativos = sum(1 for a in alunos if a.get('status') == 'Ativo')
    alunos_inativos = len(alunos) - alunos_ativos
    hoje = date.today()
    treinos_semana_labels = []
    treinos_semana_valores = []
    treinos_por_dia = {}
    try:
        inicio_semana = (hoje - timedelta(days=6)).isoformat()
        resp_semana = supabase.table('treino').select('data_inicio').eq('cod_instrutor', cod_instrutor).gte('data_inicio', inicio_semana).execute()
        for treino in (resp_semana.data or []):
            dia_treino = str(treino.get('data_inicio') or '')[:10]
            treinos_por_dia[dia_treino] = treinos_por_dia.get(dia_treino, 0) + 1
    except Exception:
        treinos_por_dia = {}
    for i in range(6, -1, -1):
        dia_ref = hoje - timedelta(days=i)
        treinos_semana_labels.append(dia_ref.strftime('%d/%m'))
        treinos_semana_valores.append(treinos_por_dia.get(dia_ref.isoformat(), 0))
    avaliacoes_mes = 0
    try:
        inicio_mes = hoje.replace(day=1).isoformat()
        resp_mes = supabase.table('avaliacao_fisica').select('id', count='exact').eq('cod_instrutor', cod_instrutor).gte('data_avaliacao', inicio_mes).execute()
        avaliacoes_mes = resp_mes.count or 0
    except Exception:
        avaliacoes_mes = 0

    context = {
        'cod_instrutor': cod_instrutor,
        'instrutor_nome': instrutor_nome,
        'alunos': alunos,
        'dia': dia,
        'year': datetime.now().year,
        'treino_count': treino_count,
        'avaliacao_count': avaliacao_count,
        'avaliacoes_mes': avaliacoes_mes,
        'alunos_ativos': alunos_ativos,
        'alunos_inativos': alunos_inativos,
        'treinos_semana_labels': treinos_semana_labels,
        'treinos_semana_valores': treinos_semana_valores,
        'ultimos_treinos': ultimos_treinos,
        'ultimas_avaliacoes': ultimas_avaliacoes,
        'mapa_alunos': mapa_alunos,
        'alunos_ids': alunos_ids,
    }

    return render(request, 'instrutor/dashboard.html', context)




def salvar_avaliacao(request, cod_instrutor):

    if not pode_ver_instrutor(request, cod_instrutor):
        return render(request, '403.html', status=403)

    if request.method == 'POST':
        try:
            cod_aluno = request.POST.get('cod_aluno')
            data_avaliacao = request.POST.get('data_avaliacao')
            peso = request.POST.get('peso')
            altura = request.POST.get('altura')
            imc = request.POST.get('imc')
            meta = request.POST.get('meta')
            observacoes = request.POST.get('observacoes', '')

            if not (cod_aluno and data_avaliacao and peso and altura and imc):
                messages.error(request, 'Preencha todos os campos obrigatórios.')
                return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

            if not aluno_do_instrutor(request, int(cod_aluno)):
                return render(request, '403.html', status=403)

            avaliacao = {
                "cod_aluno": int(cod_aluno),
                "data_avaliacao": data_avaliacao,
                "peso": float(peso),
                "altura": float(altura),
                "imc": float(imc),
                "meta": float(meta), 
                "observacoes": observacoes
            }

            url = f"https://api-flask-academia.onrender.com/avaliacao/do/instrutor/{cod_instrutor}"
            response = api.post(url, json=avaliacao, timeout=10)

            if response.status_code == 201:
                messages.success(request, 'Avaliação salva com sucesso!')
            else:
                erro_msg = response.json().get('message', 'Erro desconhecido ao salvar avaliação.')
                messages.error(request, f'Erro ao salvar avaliação: {erro_msg}')
        except Exception as e:
            messages.error(request, f'Erro inesperado: {str(e)}')

        return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

    messages.error(request, 'Método não permitido.')
    return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

def listar_avaliacoes(request, cod_aluno):

    if not pode_ver_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)
    try:
        url = f'https://api-flask-academia.onrender.com/avaliacoes/do/aluno/{cod_aluno}'
        response = api.get(url, timeout=10)

        if response.status_code == 200:
            dados = response.json()
            lista_avaliacoes = dados.get('avaliacoes', [])

            if isinstance(lista_avaliacoes, list):
                avaliacoes = []

                for item in lista_avaliacoes:
                    avaliacao = SimpleNamespace(**item)
                    if hasattr(avaliacao, 'data_avaliacao') and isinstance(avaliacao.data_avaliacao, str):
                        try:
                            avaliacao.data_avaliacao = datetime.strptime(avaliacao.data_avaliacao, '%Y-%m-%d').date()
                        except ValueError:
                            pass
                    avaliacoes.append(avaliacao)

                avaliacoes = sorted(
                    avaliacoes,
                    key=lambda x: x.data_avaliacao,
                    reverse=True
                )

                # 🔥 Salvar na sessão para usar na view perfil
                request.session['avaliacoes'] = [
                    {
                        'data_avaliacao': str(av.data_avaliacao),
                        'peso': av.peso,
                        'altura': av.altura,
                        'imc': av.imc,
                        'cod_instrutor': av.cod_instrutor,
                        'cod_aluno': av.cod_aluno,
                        'observacoes': getattr(av, 'observacoes', '')
                    }
                    for av in avaliacoes
                ]

                request.session['ultima_avaliacao'] = request.session['avaliacoes'][0] if avaliacoes else None

        else:
            messages.error(request, "Erro ao buscar avaliações.")
    except Exception:
        messages.error(request, "Erro de conexão com a API de avaliações.")

    # ✅ Corrigido — envia apenas o código do aluno
    return redirect('perfil', cod_aluno=cod_aluno)


def adicionar_treino(request):

    if not so_instrutor(request):
        return render(request, '403.html', status=403)

    if request.method != 'POST':
        return JsonResponse({"message": "Método não permitido."}, status=405)

    try:
        data = json.loads(request.body)

        cod_aluno = data.get('cod_aluno')
        cod_instrutor = request.session.get('cod_instrutor')
        tipo_treino = data.get('tipo_treino')
        data_inicio = data.get('data_inicio')
        dia_semana = data.get('dia_semana')

        if not all([cod_aluno, cod_instrutor, tipo_treino, data_inicio, dia_semana]):
            return JsonResponse({"message": "Todos os campos obrigatórios devem ser preenchidos."}, status=400)

        if not aluno_do_instrutor(request, int(cod_aluno)):
            return JsonResponse({"message": "Aluno não vinculado a este instrutor."}, status=403)

        cod_treino = data.get('cod_treino') or int(uuid.uuid4().int % 1000000)  # número simples único

        treino_payload = {
            "cod_treino": cod_treino,
            "tipo_treino": tipo_treino,
            "cod_aluno": int(cod_aluno),
            "cod_instrutor": int(cod_instrutor),
            "objetivo": data.get('objetivo', ''),
            "observacoes": data.get('observacoes', ''),
            "data_inicio": data_inicio,
            "data_final": data.get('data_final') or None,
            "dia_semana": dia_semana
        }

        response = api.post(f"{BASE_URL}/criar/treino/aluno", json=treino_payload, timeout=10)

        # 🔍 DEBUG: veja o que a API retorna
        print("=== RESPOSTA DA API ===")
        print("Status code:", response.status_code)
        print("Response text:", response.text)
        print("=======================")

        if response.status_code not in [200, 201]:
            return JsonResponse({
                "message": "Erro ao criar treino.",
                "erro": response.text,
                "payload": treino_payload
            }, status=400)

        return JsonResponse({
            "status": "success",
            "cod_treino": cod_treino,
            "api_response": response.json()  # mostra a resposta retornada pela API
        })

    except json.JSONDecodeError:
        return JsonResponse({"message": "Dados inválidos no corpo da requisição."}, status=400)
    except Exception as e:
        return JsonResponse({"message": f"Erro inesperado: {str(e)}"}, status=500)


def adicionar_exercicios_ao_treino(request):

    if not so_instrutor(request):
        return render(request, '403.html', status=403)

    if request.method != 'POST':
        return JsonResponse({"message": "Método não permitido."}, status=405)

    try:
        data = json.loads(request.body)
        exercicios = data.get('exercicios', [])

        if not exercicios or not isinstance(exercicios, list):
            return JsonResponse({"message": "A lista de exercícios é obrigatória."}, status=400)

        for ex in exercicios:
            if not treino_do_instrutor(request, ex.get('cod_treino')):
                return JsonResponse({"message": "Treino não vinculado a este instrutor."}, status=403)

        for ex in exercicios:
            campos_obrigatorios = ['cod_treino', 'exercicio', 'serie', 'repeticao', 'intervalo']
            for campo in campos_obrigatorios:
                if campo not in ex:
                    return JsonResponse({"message": f"O campo {campo} é obrigatório."}, status=400)

            payload = {
                "cod_treino": ex["cod_treino"],
                "exercicio": ex["exercicio"],
                "serie": int(ex["serie"]),
                "repeticao": int(ex["repeticao"]),
                "intervalo": ex["intervalo"],
                "carga": float(ex.get("carga") or 0),
            }

            response = api.post(f"{BASE_URL}/criar/exercicio/treino", json=payload, timeout=10)
            print(">>> ENVIANDO:", payload)
            print(">>> RESPOSTA:", response.status_code, response.text)

            if response.status_code not in [200, 201]:
                return JsonResponse({
                    "message": "Erro ao criar exercício na API Flask.",
                    "erro": response.text
                }, status=400)

        return JsonResponse({"status": "success", "message": "Exercícios cadastrados com sucesso."})

    except json.JSONDecodeError as e:
        return JsonResponse({"message": "Erro ao processar JSON.", "erro": str(e)}, status=400)
    except Exception as e:
        return JsonResponse({"message": f"Erro inesperado: {str(e)}"}, status=500)

def _grafico_imc_png(avaliacoes):
    """PNG (bytes) da evolução do IMC, ou None sem dados suficientes."""
    pontos = []
    for a in avaliacoes or []:
        if a.get("imc") in (None, ""):
            continue
        rotulo = str(a.get("data_avaliacao") or "")
        try:
            rotulo = datetime.strptime(rotulo[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
        except (ValueError, TypeError):
            pass
        try:
            pontos.append((rotulo, float(a["imc"])))
        except (ValueError, TypeError):
            continue
    if not pontos:
        return None
    fig = plt.figure(figsize=(6, 3))
    try:
        plt.plot([p[0] for p in pontos], [p[1] for p in pontos],
                 marker='o', linestyle='-', color='#b8860b')
        plt.title("Evolução do IMC")
        plt.xlabel("Data")
        plt.ylabel("IMC")
        plt.grid(True)
        plt.tight_layout()
        buf = io.BytesIO()
        plt.savefig(buf, format="png", dpi=130)
        return buf.getvalue()
    finally:
        plt.close(fig)


def _pdf_relatorio_aluno(aluno_data, treinos, avaliacoes, grafico_png):
    """Monta o PDF do relatório em memória com ReportLab."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    def txt(valor):
        return str(valor) if valor not in (None, "") else "-"

    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle('titulo', parent=estilos['Title'], fontSize=18,
                            textColor=colors.HexColor('#111114'), spaceAfter=14)
    secao = ParagraphStyle('secao', parent=estilos['Heading2'], fontSize=13,
                           textColor=colors.HexColor('#111114'),
                           spaceBefore=16, spaceAfter=8)
    subsecao = ParagraphStyle('subsecao', parent=estilos['Heading3'], fontSize=11,
                              spaceBefore=12, spaceAfter=6)
    corpo = estilos['BodyText']

    def tabela(cabecalho, linhas):
        dados = [cabecalho] + linhas
        tab = Table(dados, repeatRows=1, hAlign='LEFT')
        tab.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#111114')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#ffd000')),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cccccc')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1),
             [colors.white, colors.HexColor('#f5f5f5')]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]))
        return tab

    nome = txt(aluno_data.get("nome"))
    nome = nome_completo(nome, aluno_data.get("sobrenome"))
    story = [
        Paragraph("Relatório Completo do Aluno", titulo),
        Paragraph("Dados do Aluno", secao),
        Paragraph(f"<b>Nome:</b> {nome}", corpo),
        Paragraph(f"<b>Email:</b> {txt(aluno_data.get('email'))}", corpo),
        Paragraph(f"<b>Telefone:</b> {txt(aluno_data.get('telefone'))}", corpo),
        Paragraph("Avaliações Físicas", secao),
    ]
    if avaliacoes:
        story.append(tabela(
            ["Data", "Peso (kg)", "Altura (m)", "IMC", "Observações"],
            [[txt(a.get("data_avaliacao")), txt(a.get("peso")),
              txt(a.get("altura")), txt(a.get("imc")),
              txt(a.get("observacoes"))] for a in avaliacoes]))
        if grafico_png:
            story.append(Spacer(1, 10))
            story.append(Paragraph("<b>Evolução do IMC ao longo do tempo:</b>", corpo))
            story.append(Image(io.BytesIO(grafico_png), width=15 * cm, height=7.5 * cm))
    else:
        story.append(Paragraph("Sem avaliações registradas.", corpo))

    story.append(Paragraph("Treinos", secao))
    if treinos:
        for treino in treinos:
            story.append(Paragraph(
                f"{txt(treino.get('tipo_treino'))} - {txt(treino.get('data_inicio'))}",
                subsecao))
            story.append(Paragraph(
                f"<b>Objetivo:</b> {txt(treino.get('objetivo'))}<br/>"
                f"<b>Observações:</b> {txt(treino.get('observacoes'))}", corpo))
            story.append(Spacer(1, 6))
            exercicios = treino.get("exercicios") or []
            if exercicios:
                story.append(tabela(
                    ["Exercício", "Séries", "Repetições", "Intervalo"],
                    [[txt(e.get("exercicio") or e.get("nome_exercicio")),
                      txt(e.get("serie")), txt(e.get("repeticao") or e.get("repeticoes")),
                      txt(e.get("intervalo"))] for e in exercicios]))
            else:
                story.append(Paragraph("Sem exercícios cadastrados.", corpo))
    else:
        story.append(Paragraph("Sem treinos cadastrados.", corpo))

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title=f"Relatório do aluno {nome}",
                      leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                      topMargin=1.6 * cm, bottomMargin=1.6 * cm).build(story)
    return buf.getvalue()


def gerar_relatorio_pdf(request, cod_aluno):
    if not (so_admin(request) or pode_ver_aluno(request, cod_aluno)):
        return render(request, '403.html', status=403)

    try:
        # Aluno direto do banco; o escopo já foi conferido em pode_ver_aluno
        # (instrutor só aluno dele, aluno só ele mesmo).
        aluno_resp = supabase.table("aluno").select("*").eq("cod_aluno", cod_aluno).execute()
        if not aluno_resp.data:
            return HttpResponse("Aluno não encontrado.", status=404)
        aluno_data = aluno_resp.data[0]

        treinos_resp = supabase.table("treino").select("*").eq("cod_aluno", cod_aluno).execute()
        treinos = treinos_resp.data or []
        for treino in treinos:
            exercicios_resp = supabase.table("exercicio").select("*").eq("cod_treino", treino["cod_treino"]).execute()
            treino["exercicios"] = exercicios_resp.data or []

        avaliacoes_resp = supabase.table("avaliacao_fisica").select("*").eq("cod_aluno", cod_aluno).execute()
        avaliacoes = avaliacoes_resp.data or []

        pdf_bytes = _pdf_relatorio_aluno(
            aluno_data, treinos, avaliacoes, _grafico_imc_png(avaliacoes))
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'inline; filename="relatorio_aluno_{cod_aluno}.pdf"'
        return response
    except Exception:
        logger.exception("Erro ao gerar relatório PDF do aluno %s", cod_aluno)
        return HttpResponse(
            "Não foi possível gerar o relatório agora. Tente novamente em instantes.",
            status=500)


def _pdf_relatorio_instrutor(instrutor_data, alunos, total_treinos, total_avaliacoes):
    """PDF do instrutor: dados, carga e alunos vinculados."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer,
                                    Table, TableStyle)

    def txt(valor):
        return str(valor) if valor not in (None, "") else "-"

    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle('titulo_i', parent=estilos['Title'], fontSize=18,
                            textColor=colors.HexColor('#111114'), spaceAfter=14)
    secao = ParagraphStyle('secao_i', parent=estilos['Heading2'], fontSize=13,
                           textColor=colors.HexColor('#111114'),
                           spaceBefore=16, spaceAfter=8)
    corpo = estilos['BodyText']
    ativos = sum(1 for a in alunos if a.get('status'))
    story = [
        Paragraph("Relatório do Instrutor", titulo),
        Paragraph("Dados do Instrutor", secao),
        Paragraph(f"<b>Nome:</b> {txt(instrutor_data.get('nome'))}", corpo),
        Paragraph(f"<b>Email:</b> {txt(instrutor_data.get('email'))}", corpo),
        Paragraph(f"<b>Telefone:</b> {txt(instrutor_data.get('telefone'))}", corpo),
        Paragraph(f"<b>Num. Confef:</b> {txt(instrutor_data.get('num_confef'))}", corpo),
        Paragraph(f"<b>Função:</b> {txt(instrutor_data.get('funcao'))}", corpo),
        Paragraph("Carga e desempenho", secao),
        Paragraph(f"<b>Alunos vinculados:</b> {len(alunos)} ({ativos} ativo(s))", corpo),
        Paragraph(f"<b>Treinos criados:</b> {total_treinos}", corpo),
        Paragraph(f"<b>Avaliações realizadas:</b> {total_avaliacoes}", corpo),
        Paragraph("Alunos vinculados", secao),
    ]
    if alunos:
        dados = [["Aluno", "Email", "Telefone", "Status"]] + [
            [txt(nome_completo(a.get('nome'), a.get('sobrenome'))),
             txt(a.get('email')), txt(a.get('telefone')),
             'Ativo' if a.get('status') else 'Inativo'] for a in alunos]
        tab = Table(dados, repeatRows=1, hAlign='LEFT')
        tab.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#111114')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#ffd000')),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cccccc')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1),
             [colors.white, colors.HexColor('#f5f5f5')]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(tab)
    else:
        story.append(Paragraph("Nenhum aluno vinculado.", corpo))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4,
                      title=f"Relatório do instrutor {txt(instrutor_data.get('nome'))}",
                      leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                      topMargin=1.6 * cm, bottomMargin=1.6 * cm).build(story)
    return buf.getvalue()


def gerar_relatorio_pdf_instrutor(request, cod_instrutor):
    """Admin gera o PDF do instrutor a partir da área dele."""
    if not so_admin(request):
        return render(request, '403.html', status=403)
    try:
        resp = supabase.table("instrutor").select("*").eq(
            "cod_instrutor", cod_instrutor).execute()
        if not resp.data:
            return HttpResponse("Instrutor não encontrado.", status=404)
        instrutor_data = resp.data[0]
        alunos = supabase.table("aluno").select("*").eq(
            "Cod_instrutor", cod_instrutor).execute().data or []
        treinos = supabase.table("treino").select("cod_treino").eq(
            "cod_instrutor", cod_instrutor).execute().data or []
        avaliacoes = supabase.table("avaliacao_fisica").select("id").eq(
            "cod_instrutor", cod_instrutor).execute().data or []
        pdf_bytes = _pdf_relatorio_instrutor(
            instrutor_data, alunos, len(treinos), len(avaliacoes))
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = (
            f'inline; filename="relatorio_instrutor_{cod_instrutor}.pdf"')
        return response
    except Exception:
        logger.exception("Erro ao gerar relatório PDF do instrutor %s", cod_instrutor)
        return HttpResponse(
            "Não foi possível gerar o relatório agora. Tente novamente em instantes.",
            status=500)

###########

def register_view(request):
    if request.method == "POST":
        username = request.POST.get("username")
        email = request.POST.get("email")
        password1 = request.POST.get("password1")
        password2 = request.POST.get("password2")

        if password1 != password2:
            messages.error(request, "As senhas não coincidem.")
            return render(request, "accounts/register.html")

        try:
            existente = supabase.table("auth_user").select("id").eq("username", username).execute()
            if existente.data:
                messages.error(request, "Usuário já existe.")
                return render(request, "accounts/register.html")

            supabase.table("auth_user").insert({
                "username": username,
                "email": email,
                "password": make_password(password1),
                "is_superuser": False,
                "is_staff": False,
                "is_active": True,
                "first_name": "",
                "last_name": "",
                "date_joined": datetime.now().isoformat(),
            }).execute()

            messages.success(request, "Registro realizado com sucesso! Faça login.")
            return redirect("login")
        except Exception:
            messages.error(request, "Erro ao registrar. Verifique os dados ou tente novamente.")

    return render(request, "accounts/register.html")
    
def listar_instrutores(request):

    if not so_admin(request):
        return render(request, '403.html', status=403)

    try:
        response = api.get('https://api-flask-academia.onrender.com/listar/instrutor')

        if response.status_code == 200:
            dados_api = response.json().get('dados', [])
            print("Dados da API instrutores:", dados_api)  # <-- Debug

            instrutores = []

            for instrutor in dados_api:
                status = 'Ativo' if instrutor.get('ativo', False) else 'Inativo'
                instrutor['status'] = status
                instrutores.append(instrutor)
        else:
            instrutores = []
            error_message = response.json().get('message', 'Erro desconhecido')
            print(f"Erro ao buscar instrutores: {error_message}")
            messages.error(request, f"Erro ao buscar instrutores: {error_message}")

    except requests.exceptions.RequestException as e:
        instrutores = []
        print(f"Erro de conexão com a API: {str(e)}")
        messages.error(request, f"Erro de conexão com a API: {str(e)}")

    total_instrutores = len(instrutores)
    print(f"Total instrutores encontrados: {total_instrutores}")

    return render(request, 'aluno/dashboard.html', {
    'instrutores': instrutores,
    'total_instrutores': total_instrutores
})
    
def criar_pagamento_pix(request, cod_aluno):

    if not pode_agir_como_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    quer_json = request.headers.get('X-Requested-With') == 'fetch'

    if request.method == 'POST':
        nome = request.POST.get('nome')
        email = request.POST.get('email')
        documento_tipo = request.POST.get('identificationType')
        documento_numero = request.POST.get('identificationNumber')
        aluno_resp = supabase.table('aluno').select('Cod_plano').eq('cod_aluno', cod_aluno).single().execute()
        cod_plano = aluno_resp.data.get('Cod_plano') if aluno_resp.data else None

        if not cod_plano:
            if quer_json:
                return JsonResponse({'error': 'Aluno sem plano definido. Fale com a academia.'}, status=400)
            messages.error(request, 'Aluno sem plano definido. Fale com a academia.')
            return redirect('perfil', cod_aluno=cod_aluno)

        plano_resp = supabase.table('planos').select('valor_mensal').eq('id', cod_plano).single().execute()
        valor = plano_resp.data.get('valor_mensal') if plano_resp.data else None

        if not valor or float(valor) <= 0:
            if quer_json:
                return JsonResponse({'error': 'Valor do plano não definido. Fale com a academia.'}, status=400)
            messages.error(request, 'Valor do plano não definido. Fale com a academia.')
            return redirect('perfil', cod_aluno=cod_aluno)

        valor = round(float(valor), 2)
        pagamento_data = {
    "transaction_amount": valor,
    "description": "Mensalidade Academia",
    "payment_method_id": "pix",
    "payer": {
        "email": email,
        "first_name": nome,
        "last_name": "",
        "identification": {
            "type": documento_tipo,
            "number": (documento_numero or '').replace('.', '').replace('-', '').replace('/', '')
        }
    },
        #     "back_urls": {
        #     "success": request.build_absolute_uri(reverse('pagamento_sucesso')),
        #     "pending": request.build_absolute_uri(reverse('pagamento_pendente')),
        #     "failure": request.build_absolute_uri(reverse('pagamento_falha')),
        # },
        # "auto_return": "approved"
        }

        pagamento_response = sdk.payment().create(pagamento_data)
        pagamento = pagamento_response["response"]

        if pagamento.get('id'):
            qr_code = pagamento["point_of_interaction"]["transaction_data"]["qr_code"]
            qr_code_base64 = pagamento["point_of_interaction"]["transaction_data"]["qr_code_base64"]
            status = pagamento["status"]
            mp_payment_id = str(pagamento["id"])

            # Salva no Supabase
            supabase.table('pagamentos').insert({
                "aluno": cod_aluno,
                "email": email,
                "valor": valor,
                "status": status,
                "mp_payment_id": mp_payment_id,
                "qr_code": qr_code,
                "qr_code_base64": qr_code_base64,
            }).execute()

            if quer_json:
                return JsonResponse({
                    'qr_code': qr_code,
                    'qr_code_base64': qr_code_base64,
                    'status': status,
                    'valor': valor,
                })

            return render(request, 'pagamento_qrcode.html', {
                'qr_code': qr_code,
                'qr_code_base64': qr_code_base64,
                'status': status,
                'valor': valor,
                'cod_aluno': cod_aluno
            })

        return JsonResponse({'error': 'Erro ao criar pagamento.'}, status=400)

    return redirect('perfil', cod_aluno=cod_aluno)


@csrf_exempt
def webhook_mercadopago(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            payment_id = data.get('data', {}).get('id')
            if not payment_id:
                return JsonResponse({"error": "ID do pagamento ausente"}, status=400)
            payment_id = str(payment_id)

            if not assinatura_webhook_valida(request, payment_id):
                return JsonResponse({"error": "Assinatura inválida"}, status=401)

            pagamento = sdk.payment().get(payment_id)
            status = pagamento["response"].get("status")

            if status:
                supabase.table('pagamentos').update({"status": status}).eq("mp_payment_id", payment_id).execute()
                return JsonResponse({"status": "updated"})
            else:
                return JsonResponse({"error": "Status não encontrado"}, status=400)

        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)

    return JsonResponse({"message": "Only POST allowed"}, status=400)


def listar_pagamentos(request, cod_aluno):
    if not pode_agir_como_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    pagamentos_resp = supabase.table('pagamentos').select("*").eq("aluno", cod_aluno).execute()
    pagamentos = pagamentos_resp.data or []

    # Converter strings de criado_em para datetime
    for pag in pagamentos:
        if 'criado_em' in pag and pag['criado_em']:
            pag['criado_em'] = parser.parse(pag['criado_em'])

    aluno_resp = supabase.table('aluno').select("*").eq('cod_aluno', cod_aluno).single().execute()
    aluno = aluno_resp.data

    return render(request, 'dashboard_pagamentos.html', {
        'pagamentos': pagamentos,
        'aluno': aluno,
        'cod_aluno': cod_aluno
    })
    
def atualizar_status_pagamento(request, payment_id):

    if not so_admin(request):
        return render(request, '403.html', status=403)

    try:
        pagamento = sdk.payment().get(payment_id)
        status = pagamento["response"]["status"]

        supabase.table('pagamentos').update({"status": status}).eq("mp_payment_id", payment_id).execute()

        # ✅ Redireciona para o perfil do aluno depois de atualizar
        cod_aluno = request.GET.get('cod_aluno')
        return redirect('perfil', cod_aluno=cod_aluno)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)
   
def consultar_planos_supabase():
    url = "https://pgdldfqzqgxowqedrldh.supabase.co/rest/v1/planos"
    headers = {
        "apikey": settings.SUPABASE_SECRET_KEY,
        "Authorization": f"Bearer {settings.SUPABASE_SECRET_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    try:
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            planos = response.json()
            print("✔ Planos retornados do Supabase:")
            for plano in planos:
                print(f"- ID: {plano.get('id')} | Nome: {plano.get('nome')} | Valor: R$ {plano.get('valor_mensal')}")
            return planos
        else:
            print(f"❌ Erro ao buscar planos: {response.status_code}")
            return []
    except Exception as e:
        print(f"❌ Erro de conexão com Supabase: {str(e)}")
        return []

