"""Servicos de relatorios: CSV e PDFs, sem request.

Flag relatorios_pdf trava no servico (contexto); a view
autoriza o papel e monta a resposta HTTP. Presenca nao
existe no sistema: relatorio nao inventa esse dado.
"""

import io
import logging
import math
from datetime import date, datetime
from xml.sax.saxutils import escape as xml_escape

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from ..core import base, imagens, leituras_orm
from ..core.base import nome_completo, status_bool, status_texto
from ..core.servicos import ErroDominio

logger = logging.getLogger(__name__)


class _EscritorLinhas:
    """writerow acumulando linhas (a view serializa o CSV)."""

    def __init__(self, linhas):
        self.linhas = linhas

    def writerow(self, linha):
        if len(self.linhas) >= 10000:
            return
        seguras = []
        for celula in linha:
            if isinstance(celula, str) and celula[:1] in ('=', '+', '-', '@', '\t', '\r'):
                celula = "'" + celula
            seguras.append(celula)
        self.linhas.append(seguras)

def linhas_relatorio_csv(contexto):
    contexto.exigir_modulo(
        'relatorios_pdf',
        'Relatórios estão desativados nesta academia.')
    try:
        alunos = leituras_orm.alunos(
            lambda: base._fallback_linhas('aluno'))
    except Exception:
        alunos = []
    try:
        instrutores = leituras_orm.instrutores(
            lambda: base._fallback_linhas('instrutor'))
    except Exception:
        instrutores = []
    mapa = {int(i['cod_instrutor']): nome_completo(i.get('nome'), i.get('sobrenome')) for i in instrutores if str(i.get('cod_instrutor') or '').strip().isdigit()}
    carga = {}
    for aluno in alunos:
        cod = aluno.get('Cod_instrutor')
        if isinstance(cod, str) and cod.strip().isdigit():
            cod = int(cod.strip())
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
    linhas = []
    writer = _EscritorLinhas(linhas)
    nome_academia = getattr(getattr(contexto, 'academia', None), 'nome', None)
    writer.writerow([f'Relatório da academia {nome_academia}' if nome_academia else 'Relatório da academia', date.today().isoformat()])
    writer.writerow([])
    writer.writerow(['Instrutor', 'Alunos vinculados'])
    for instrutor in instrutores:
        writer.writerow([nome_completo(instrutor.get('nome'), instrutor.get('sobrenome')), carga.get(int(instrutor['cod_instrutor']) if str(instrutor.get('cod_instrutor') or '').strip().isdigit() else instrutor.get('cod_instrutor'), 0)])
    writer.writerow([])
    writer.writerow(['Aluno', 'Email', 'Telefone', 'Status', 'Instrutor'])
    for aluno in alunos:
        writer.writerow([nome_completo(aluno.get('nome'), aluno.get('sobrenome')), aluno.get('email'), aluno.get('telefone'),
                         status_texto(aluno.get('status')),
                         mapa.get(int(aluno['Cod_instrutor']) if str(aluno.get('Cod_instrutor') or '').strip().isdigit() else aluno.get('Cod_instrutor'), 'Não atribuído')])
    writer.writerow([])
    writer.writerow(['Pagamento', 'Aluno (código)', 'Valor', 'Status', 'Criado em'])
    for pag in pagamentos:
        writer.writerow([pag.get('mp_payment_id'), pag.get('aluno'), pag.get('valor'),
                         pag.get('status'), pag.get('criado_em')])
    return linhas


def _grafico_imc_png(avaliacoes):
    """PNG (bytes) da evolução do IMC, ou None sem dados suficientes."""
    pontos = []
    for a in (avaliacoes or [])[:500]:
        if a.get("imc") in (None, ""):
            continue
        rotulo = str(a.get("data_avaliacao") or "")
        try:
            rotulo = datetime.strptime(rotulo[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
        except (ValueError, TypeError):
            pass
        try:
            imc = float(a["imc"])
        except (ValueError, TypeError):
            continue
        if math.isfinite(imc) and 5 <= imc <= 100:
            pontos.append((rotulo, imc))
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


def _logo_pdf(logo):
    """Flowable do logo (bytes, mime, hash) ou None, sem distorcer."""
    if not logo:
        return None
    from reportlab.lib.units import cm
    from reportlab.platypus import Image

    dados = logo[0] if isinstance(logo, (tuple, list)) else logo
    try:
        from PIL import Image as PilImage
        with PilImage.open(io.BytesIO(dados)) as imagem:
            largura, altura = imagem.size
    except Exception:
        return None
    if not largura or not altura:
        return None
    escala = min(4 * cm / largura, 2.5 * cm / altura)
    return Image(io.BytesIO(dados), width=largura * escala,
                 height=altura * escala, hAlign="LEFT")


def _pdf_relatorio_aluno(aluno_data, treinos, avaliacoes, grafico_png, academia_nome=None, logo=None):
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
    logo_flow = _logo_pdf(logo)
    story = [
        *([logo_flow, Spacer(1, 8)] if logo_flow else []),
        Paragraph("Relatório Completo do Aluno", titulo),
        *([Paragraph(esc(academia_nome), corpo)] if academia_nome else []),
        Paragraph("Dados do Aluno", secao),
        Paragraph(f"<b>Nome:</b> {esc(nome)}", corpo),
        Paragraph(f"<b>Email:</b> {esc(aluno_data.get('email'))}", corpo),
        Paragraph(f"<b>Telefone:</b> {esc(aluno_data.get('telefone'))}", corpo),
        Paragraph("Avaliações Físicas", secao),
    ]
    if avaliacoes:
        story.append(tabela(
            ["Data", "Validade", "Peso (kg)", "Altura (m)", "IMC", "Observações"],
            [[txt(a.get("data_avaliacao")),
              txt(a.get("validade_ate") or "sem validade"),
              txt(a.get("peso")),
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
                f"{esc(treino.get('tipo_treino'))} - {esc(treino.get('data_inicio'))} "
                f"a {esc(treino.get('data_final') or 'sem validade')}",
                subsecao))
            story.append(Paragraph(
                f"<b>Objetivo:</b> {esc(treino.get('objetivo'))}<br/>"
                f"<b>Observações:</b> {esc(treino.get('observacoes'))}", corpo))
            story.append(Spacer(1, 6))
            exercicios = treino.get("exercicios") or []
            if exercicios:
                story.append(tabela(
                    ["Exercício", "Séries", "Repetições", "Intervalo", "Carga (kg)"],
                    [[txt(e.get("exercicio") or e.get("nome_exercicio")),
                      txt(e.get("serie")), txt(e.get("repeticao") or e.get("repeticoes")),
                      txt(e.get("intervalo")),
                      txt(e.get("carga"))] for e in exercicios]))
            else:
                story.append(Paragraph("Sem exercícios cadastrados.", corpo))
    else:
        story.append(Paragraph("Sem treinos cadastrados.", corpo))

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title=f"Relatório do aluno {nome}",
                      leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                      topMargin=1.6 * cm, bottomMargin=1.6 * cm).build(story)
    return buf.getvalue()


def pdf_relatorio_aluno(contexto, cod_aluno):
    contexto.exigir_modulo('relatorios_pdf', '')
    try:
        # Leituras pelo ORM; escopo ja conferido em pode_ver_aluno
        # (instrutor so aluno dele, aluno so ele mesmo).
        aluno_data = leituras_orm.aluno_por_id(
            cod_aluno,
            lambda: (base.supabase.table("aluno").select("*")
                     .eq("cod_aluno", cod_aluno)
                     .execute().data or [{}])[0] or {})
        if not aluno_data:
            raise ErroDominio("Aluno não encontrado.", status=404)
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

        return _pdf_relatorio_aluno(
            aluno_data, treinos, avaliacoes, _grafico_imc_png(avaliacoes),
            academia_nome=getattr(getattr(contexto, 'academia', None), 'nome', None),
            logo=imagens.logo_bytes(
                getattr(getattr(contexto, 'academia', None),
                        'pk', None)))
    except ErroDominio:
        raise
    except Exception:
        logger.exception("Erro ao gerar relatório PDF do aluno %s", cod_aluno)
        raise ErroDominio(
            "Não foi possível gerar o relatório agora. Tente novamente em instantes.",
            status=500)


def _pdf_relatorio_instrutor(instrutor_data, alunos, total_treinos, total_avaliacoes, academia_nome=None, logo=None):
    """PDF do instrutor: dados, carga e alunos vinculados."""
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
    titulo = ParagraphStyle('titulo_i', parent=estilos['Title'], fontSize=18,
                            textColor=colors.HexColor('#111114'), spaceAfter=14)
    secao = ParagraphStyle('secao_i', parent=estilos['Heading2'], fontSize=13,
                           textColor=colors.HexColor('#111114'),
                           spaceBefore=16, spaceAfter=8)
    corpo = estilos['BodyText']
    ativos = sum(1 for a in alunos if status_bool(a.get('status')) is True)
    logo_flow = _logo_pdf(logo)
    story = [
        *([logo_flow, Spacer(1, 8)] if logo_flow else []),
        Paragraph("Relatório do Instrutor", titulo),
        *([Paragraph(esc(academia_nome), corpo)] if academia_nome else []),
        Paragraph("Dados do Instrutor", secao),
        Paragraph(f"<b>Nome:</b> {esc(nome_completo(instrutor_data.get('nome'), instrutor_data.get('sobrenome')))}", corpo),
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
                      title=f"Relatório do instrutor {txt(nome_completo(instrutor_data.get('nome'), instrutor_data.get('sobrenome')))}",
                      leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                      topMargin=1.6 * cm, bottomMargin=1.6 * cm).build(story)
    return buf.getvalue()


def pdf_relatorio_instrutor(contexto, cod_instrutor):
    """Admin gera o PDF do instrutor a partir da área dele."""
    contexto.exigir_modulo('relatorios_pdf', '')
    try:
        instrutor_data = base._linha('instrutor', 'cod_instrutor', cod_instrutor)
        if not instrutor_data:
            raise ErroDominio("Instrutor não encontrado.", status=404)
        alunos = leituras_orm.alunos_do_instrutor(
            cod_instrutor,
            lambda: base.supabase.table("aluno").select("*").eq(
                "Cod_instrutor", cod_instrutor).execute().data or [])
        total_treinos = leituras_orm.contagem_treinos_instrutor(
            cod_instrutor,
            lambda: len(base.supabase.table("treino").select('*').eq(
                "cod_instrutor", cod_instrutor).execute().data or []))
        total_avaliacoes = leituras_orm.contagem_avaliacoes_instrutor(
            cod_instrutor,
            lambda: len(base.supabase.table("avaliacao_fisica").select('*').eq(
                "cod_instrutor", cod_instrutor).execute().data or []))
        return _pdf_relatorio_instrutor(
            instrutor_data, alunos, total_treinos, total_avaliacoes,
            academia_nome=getattr(getattr(contexto, 'academia', None), 'nome', None),
            logo=imagens.logo_bytes(
                getattr(getattr(contexto, 'academia', None),
                        'pk', None)))
    except ErroDominio:
        raise
    except Exception:
        logger.exception("Erro ao gerar relatório PDF do instrutor %s", cod_instrutor)
        raise ErroDominio(
            "Não foi possível gerar o relatório agora. Tente novamente em instantes.",
            status=500)
