"""Formularios da area do dono da plataforma.

Validacao sempre no servidor: a tela pode sugerir slug e mascaras,
mas quem decide e este modulo. Nenhum campo fora da lista entra
(sem mass assignment): status, modulos e convite tem rotas proprias.
"""

import re

from django import forms
from django.utils.text import slugify

from ..plataforma import plataforma
from ...models_plataforma import Academia, ConfiguracaoAcademia

PLANOS_SAAS = ("Essencial", "Profissional", "Premium")

# Módulos exibidos no perfil da academia: pagamentos e os
# operacionais implementados, todos alternáveis pelo dono (M02).
MODULOS_PAGAMENTO = (
    ("pix_manual", "Pix manual", "Atual",
     "QR Pix gerado na hora, como já funciona hoje."),
    ("pix_automatico", "Pix Automático", "Fase seguinte",
     "Débito recorrente autorizado no banco do aluno."),
    ("cartao_recorrente", "Cartão recorrente", "Fase seguinte",
     "Mensalidade no cartão, cobrada todo mês."),
    ("boleto_hibrido", "Boleto híbrido", "Fase seguinte",
     "Boleto com QR Pix para pagar do jeito que preferir."),
    ("cartao_parcelado", "Cartão parcelado", "Fase seguinte",
     "Plano longo parcelado no cartão de crédito."),
    ("baixa_manual", "Baixa manual", "Fase seguinte",
     "Recebimento fora do sistema registrado na recepção."),
    ("aulas_experimentais", "Aulas experimentais", "Atual",
     "Agenda, presença, falta e conversão em aluno."),
    ("notificacoes", "Notificações", "Atual",
     "Avisos internos entre admin, instrutor e aluno."),
    ("relatorios_pdf", "Relatórios", "Atual",
     "Relatório CSV e PDFs da academia."),
)


def _digitos(valor):
    return re.sub(r"\D", "", valor or "")


class AcademiaForm(forms.Form):
    """Dados da academia: cadastro e edicao usam o mesmo formulario."""

    nome = forms.CharField(max_length=160)
    slug = forms.SlugField(max_length=80, required=False)
    documento = forms.CharField(max_length=20, required=False)
    nome_responsavel = forms.CharField(max_length=160)
    email_responsavel = forms.EmailField()
    telefone = forms.CharField(max_length=30, required=False)
    plano_saas = forms.ChoiceField(
        choices=[(plano, plano) for plano in PLANOS_SAAS],
        initial="Profissional")

    def __init__(self, *args, academia=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.academia = academia

    def clean_nome(self):
        return self.cleaned_data["nome"].strip()

    def clean_nome_responsavel(self):
        return self.cleaned_data["nome_responsavel"].strip()

    def clean_email_responsavel(self):
        return self.cleaned_data["email_responsavel"].strip().lower()

    def clean_documento(self):
        documento = _digitos(self.cleaned_data["documento"])
        if documento and len(documento) not in (11, 14):
            raise forms.ValidationError(
                "Documento deve ser CPF (11 digitos) ou CNPJ (14 digitos).")
        return documento

    def clean_telefone(self):
        telefone = _digitos(self.cleaned_data["telefone"])
        if telefone and not 8 <= len(telefone) <= 15:
            raise forms.ValidationError("Telefone inválido.")
        return telefone

    def clean_slug(self):
        slug = (self.cleaned_data["slug"] or "").strip().lower()
        if not slug:
            slug = slugify(self.cleaned_data.get("nome") or "")[:80]
        if not slug:
            raise forms.ValidationError(
                "Informe um slug ou um nome que gere um slug válido.")
        existente = Academia.objects.filter(slug=slug)
        if self.academia is not None:
            existente = existente.exclude(pk=self.academia.pk)
        if existente.exists():
            raise forms.ValidationError(
                "Já existe uma academia com esse slug. Ajuste o slug.")
        return slug


class ConfiguracaoForm(forms.Form):
    """Politicas de trabalho de uma academia (aba Configuracao)."""

    vencimento = forms.ChoiceField(
        choices=ConfiguracaoAcademia.Vencimento.choices)
    vencimento_dia_fixo = forms.IntegerField(
        required=False, min_value=1, max_value=31)
    assinaturas = forms.ChoiceField(
        choices=ConfiguracaoAcademia.Assinaturas.choices)
    cobranca = forms.ChoiceField(
        choices=ConfiguracaoAcademia.Cobranca.choices)
    cadastro = forms.ChoiceField(
        choices=ConfiguracaoAcademia.Cadastro.choices)
    matricula_cobrada = forms.BooleanField(required=False)
    tolerancia_atraso_dias = forms.IntegerField(min_value=0, max_value=90)
    bloqueio_acesso_dias = forms.IntegerField(
        required=False, min_value=0, max_value=365)

    def clean(self):
        dados = super().clean()
        if dados.get("vencimento") == "dia_fixo" \
                and not dados.get("vencimento_dia_fixo"):
            self.add_error(
                "vencimento_dia_fixo",
                "Informe o dia fixo de vencimento (1 a 31).")
        if dados.get("vencimento") != "dia_fixo":
            dados["vencimento_dia_fixo"] = None
        return dados


def configuracao_inicial(academia):
    """Valores da aba Configuracao a partir do efetivo da academia."""
    return academia.configuracao_efetiva()


def modulos_pagamento_efetivos(academia):
    efetivos = academia.modulos_efetivos()
    return [
        {"nome": nome, "rotulo": rotulo, "tag": tag,
         "descricao": descricao,
         "implementado": plataforma.modulo_implementado(nome),
         "ativo": plataforma.modulo_ativo(efetivos, nome)}
        for nome, rotulo, tag, descricao in MODULOS_PAGAMENTO
    ]
