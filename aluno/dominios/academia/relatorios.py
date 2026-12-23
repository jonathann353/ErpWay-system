"""Academia: relatorios CSV/PDF do admin, aluno e instrutor.
"""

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
import contextvars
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
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from supabase import create_client, Client
from ..core.decorators import login_required_custom
from ..pagamentos.mercadopago_diag import cpf_valido, resumir_erro_mp, tipo_credencial
from ..contas import autenticacao
from ..contas import convites
from ..core import escritas_orm
from ..core import leituras_orm
from ..core import tenant
from ..pagamentos import pix as pix_mod
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.cache import never_cache
from datetime import datetime
from zoneinfo import ZoneInfo
from django.contrib.auth.hashers import make_password, check_password
from django.contrib.auth import get_user_model
from django.core.validators import validate_email
from django.db import DatabaseError, IntegrityError, transaction
from django.core.exceptions import ValidationError
from django.core.cache import cache
from xml.sax.saxutils import escape as xml_escape



from ..core import base
from ..core.base import logger, nome_completo, pode_ver_aluno, so_admin, status_bool, status_texto


def relatorio_csv(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if not base._modulo_ativo(request, 'relatorios_pdf'):
        messages.error(
            request, 'Relatórios estão desativados nesta academia.')
        return redirect('dashboard')
    try:
        alunos = leituras_orm.alunos(
            lambda: base._api_dados(
                'https://api-flask-academia.onrender.com/listar/aluno'))
    except Exception:
        alunos = []
    try:
        instrutores = leituras_orm.instrutores(
            lambda: base._api_dados(
                'https://api-flask-academia.onrender.com/listar/instrutor'))
    except Exception:
        instrutores = []
    mapa = {i.get('cod_instrutor'): i.get('nome') for i in instrutores}
    carga = {}
    for aluno in alunos:
        cod = aluno.get('Cod_instrutor')
        if cod is not None:
            carga[cod] = carga.get(cod, 0) + 1
    pagamentos = []
    try:
        pagamentos = leituras_orm.pagamentos_recentes(
            500,
            lambda: base.supabase.table("pagamentos").select("*")
            .order("criado_em", desc=True).limit(500).execute().data or [])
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
                         status_texto(aluno.get('status')),
                         mapa.get(aluno.get('Cod_instrutor'), 'Não atribuído')])
    writer.writerow([])
    writer.writerow(['Pagamento', 'Aluno (código)', 'Valor', 'Status', 'Criado em'])
    for pag in pagamentos:
        writer.writerow([pag.get('mp_payment_id'), pag.get('aluno'), pag.get('valor'),
                         pag.get('status'), pag.get('criado_em')])
    return response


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

    def esc(valor):
        # Texto de usuario dentro de Paragraph e markup do ReportLab:
        # escapar sempre, senao "A & B <i>" derruba a geracao.
        return xml_escape(txt(valor))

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
        Paragraph(f"<b>Nome:</b> {esc(nome)}", corpo),
        Paragraph(f"<b>Email:</b> {esc(aluno_data.get('email'))}", corpo),
        Paragraph(f"<b>Telefone:</b> {esc(aluno_data.get('telefone'))}", corpo),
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
                f"{esc(treino.get('tipo_treino'))} - {esc(treino.get('data_inicio'))}",
                subsecao))
            story.append(Paragraph(
                f"<b>Objetivo:</b> {esc(treino.get('objetivo'))}<br/>"
                f"<b>Observações:</b> {esc(treino.get('observacoes'))}", corpo))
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
    if not base._modulo_ativo(request, 'relatorios_pdf'):
        return render(request, '403.html', status=403)

    try:
        # Leituras pelo ORM; escopo ja conferido em pode_ver_aluno
        # (instrutor so aluno dele, aluno so ele mesmo).
        aluno_data = leituras_orm.aluno_por_id(
            cod_aluno,
            lambda: (base.supabase.table("aluno").select("*")
                     .eq("cod_aluno", cod_aluno)
                     .execute().data or [{}])[0] or {})
        if not aluno_data:
            return HttpResponse("Aluno não encontrado.", status=404)
        treinos = leituras_orm.treinos_do_aluno(
            cod_aluno,
            lambda: base.supabase.table("treino").select("*")
            .eq("cod_aluno", cod_aluno).execute().data or [])
        exercicios = leituras_orm.exercicios_dos_treinos(
            [t["cod_treino"] for t in treinos],
            lambda: [ex for treino in treinos for ex in (
                base.supabase.table("exercicio").select("*")
                .eq("cod_treino", treino["cod_treino"])
                .execute().data or [])])
        por_treino = {}
        for exercicio in exercicios:
            por_treino.setdefault(
                exercicio.get("cod_treino"), []).append(exercicio)
        for treino in treinos:
            treino["exercicios"] = por_treino.get(treino["cod_treino"], [])
        avaliacoes = leituras_orm.avaliacoes_do_aluno(
            cod_aluno,
            lambda: base.supabase.table("avaliacao_fisica").select("*")
            .eq("cod_aluno", cod_aluno).execute().data or [])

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

    def esc(valor):
        # Texto de usuario dentro de Paragraph e markup do ReportLab:
        # escapar sempre, senao "A & B <i>" derruba a geracao.
        return xml_escape(txt(valor))

    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle('titulo_i', parent=estilos['Title'], fontSize=18,
                            textColor=colors.HexColor('#111114'), spaceAfter=14)
    secao = ParagraphStyle('secao_i', parent=estilos['Heading2'], fontSize=13,
                           textColor=colors.HexColor('#111114'),
                           spaceBefore=16, spaceAfter=8)
    corpo = estilos['BodyText']
    ativos = sum(1 for a in alunos if status_bool(a.get('status')) is True)
    story = [
        Paragraph("Relatório do Instrutor", titulo),
        Paragraph("Dados do Instrutor", secao),
        Paragraph(f"<b>Nome:</b> {esc(instrutor_data.get('nome'))}", corpo),
        Paragraph(f"<b>Email:</b> {esc(instrutor_data.get('email'))}", corpo),
        Paragraph(f"<b>Telefone:</b> {esc(instrutor_data.get('telefone'))}", corpo),
        Paragraph(f"<b>Num. Confef:</b> {esc(instrutor_data.get('num_confef'))}", corpo),
        Paragraph(f"<b>Função:</b> {esc(instrutor_data.get('funcao'))}", corpo),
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
             status_texto(a.get('status'))] for a in alunos]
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
    if not base._modulo_ativo(request, 'relatorios_pdf'):
        return render(request, '403.html', status=403)
    try:
        instrutor_data = base._linha('instrutor', 'cod_instrutor', cod_instrutor)
        if not instrutor_data:
            return HttpResponse("Instrutor não encontrado.", status=404)
        alunos = leituras_orm.alunos_do_instrutor(
            cod_instrutor,
            lambda: base.supabase.table("aluno").select("*").eq(
                "Cod_instrutor", cod_instrutor).execute().data or [])
        total_treinos = leituras_orm.contagem_treinos_instrutor(
            cod_instrutor,
            lambda: len(base.supabase.table("treino").select("cod_treino, academia_id").eq(
                "cod_instrutor", cod_instrutor).execute().data or []))
        total_avaliacoes = leituras_orm.contagem_avaliacoes_instrutor(
            cod_instrutor,
            lambda: len(base.supabase.table("avaliacao_fisica").select("id, academia_id").eq(
                "cod_instrutor", cod_instrutor).execute().data or []))
        pdf_bytes = _pdf_relatorio_instrutor(
            instrutor_data, alunos, total_treinos, total_avaliacoes)
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = (
            f'inline; filename="relatorio_instrutor_{cod_instrutor}.pdf"')
        return response
    except Exception:
        logger.exception("Erro ao gerar relatório PDF do instrutor %s", cod_instrutor)
        return HttpResponse(
            "Não foi possível gerar o relatório agora. Tente novamente em instantes.",
            status=500)
