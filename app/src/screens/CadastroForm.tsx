import React, { useEffect, useState } from 'react';
import { Linking, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { api, API_URL } from '../api/client';
import type { Cadastro, PapelApp } from '../api/types';
import {
  Botao,
  Card,
  Dialogo,
  formatarData,
  mascaraDataBR,
  styles as ui,
  vibrar,
  type DialogoDados,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';

type Campo =
  | 'nome' | 'sobrenome' | 'documento' | 'data_nascimento'
  | 'sexo' | 'num_confef' | 'funcao' | 'telefone' | 'email';

const ROTULOS: Record<Campo, string> = {
  nome: 'Nome',
  sobrenome: 'Sobrenome',
  documento: 'CPF',
  data_nascimento: 'Data de nascimento (dd/mm/aaaa)',
  sexo: 'Sexo',
  num_confef: 'Registro profissional (Confef)',
  funcao: 'Função',
  telefone: 'Telefone / WhatsApp',
  email: 'E-mail',
};

function dataParaCampo(iso: string | null): string {
  if (!iso) return '';
  const partes = iso.slice(0, 10).split('-');
  if (partes.length !== 3) return iso;
  return `${partes[2]}/${partes[1]}/${partes[0]}`;
}

/**
 * Meu cadastro no mesmo formato do modal web "Complete seu
 * cadastro": grade de dois campos por linha, rotulos em caixa
 * alta, campo focado com borda amarela e o checkbox de ciencia
 * da Politica de Privacidade e dos Termos de Uso. Ciencia ja
 * dada volta marcada e desabilitada, sem pedir de novo.
 * CPF vem mascarado do servidor: deixar vazio mantem o atual.
 */
export default function CadastroForm({
  papel,
  cadastro,
  academiaNome,
  aoSalvar,
}: {
  papel: PapelApp;
  cadastro: Cadastro;
  academiaNome?: string | null;
  aoSalvar: () => void;
}) {
  const [valores, setValores] = useState<Record<Campo, string>>({
    nome: cadastro.nome ?? '',
    sobrenome: cadastro.sobrenome ?? '',
    documento: '',
    data_nascimento: dataParaCampo(cadastro.data_nascimento),
    sexo: cadastro.sexo ?? '',
    num_confef: cadastro.num_confef ?? '',
    funcao: cadastro.funcao ?? '',
    telefone: cadastro.telefone ?? '',
    email: cadastro.email ?? '',
  });
  const [ciencia, setCiencia] = useState(false);
  const [erroCiencia, setErroCiencia] = useState(false);
  const [erros, setErros] = useState<Partial<Record<Campo, string>>>({});
  const [foco, setFoco] = useState<Campo | null>(null);
  const [salvando, setSalvando] = useState(false);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);

  // Dado novo do servidor (pull-to-refresh) repovoa o formulario.
  useEffect(() => {
    setValores({
      nome: cadastro.nome ?? '',
      sobrenome: cadastro.sobrenome ?? '',
      documento: '',
      data_nascimento: dataParaCampo(cadastro.data_nascimento),
      sexo: cadastro.sexo ?? '',
      num_confef: cadastro.num_confef ?? '',
      funcao: cadastro.funcao ?? '',
      telefone: cadastro.telefone ?? '',
      email: cadastro.email ?? '',
    });
  }, [cadastro]);

  const campos: Campo[] = papel === 'aluno'
    ? ['nome', 'sobrenome', 'documento', 'data_nascimento',
       'sexo', 'telefone', 'email']
    : ['nome', 'sobrenome', 'num_confef', 'funcao',
       'telefone', 'email'];
  const cienciaDada = cadastro.ciencia.dada;

  function mudar(campo: Campo, texto: string) {
    const valor = campo === 'data_nascimento'
      ? mascaraDataBR(texto) : texto;
    setValores((atual) => ({ ...atual, [campo]: valor }));
    setErros((atual) => ({ ...atual, [campo]: undefined }));
  }

  function validar(): boolean {
    const novos: Partial<Record<Campo, string>> = {};
    if (!valores.nome.trim()) novos.nome = 'Informe seu nome.';
    if (valores.email.trim()
        && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(valores.email.trim())) {
      novos.email = 'Informe um e-mail válido.';
    }
    const digitosTelefone = valores.telefone.replace(/\D/g, '');
    if (valores.telefone.trim()
        && (digitosTelefone.length < 10 || digitosTelefone.length > 15)) {
      novos.telefone = 'Informe um telefone válido com DDD.';
    }
    const digitosCpf = valores.documento.replace(/\D/g, '');
    if (digitosCpf && digitosCpf.length !== 11) {
      novos.documento = 'Informe um CPF válido.';
    }
    if (valores.data_nascimento.trim()
        && !/^\d{2}\/\d{2}\/\d{4}$/.test(valores.data_nascimento.trim())) {
      novos.data_nascimento = 'Use dd/mm/aaaa.';
    }
    setErros(novos);
    const faltaCiencia = !cienciaDada && !ciencia;
    setErroCiencia(faltaCiencia);
    return Object.keys(novos).length === 0 && !faltaCiencia;
  }

  async function enviar(acao?: 'pular') {
    if (!acao && !validar()) return;
    setSalvando(true);
    try {
      const resposta = await api.salvarCadastro(
        acao
          ? { acao }
          : {
              nome: valores.nome.trim(),
              sobrenome: valores.sobrenome.trim(),
              documento: valores.documento.trim(),
              data_nascimento: valores.data_nascimento.trim(),
              sexo: valores.sexo.trim(),
              num_confef: valores.num_confef.trim(),
              funcao: valores.funcao.trim(),
              telefone: valores.telefone.trim(),
              email: valores.email.trim(),
              ciencia_privacidade: cienciaDada || ciencia,
            });
      vibrar();
      aoSalvar();
      setDialogo({
        titulo: acao ? 'Tudo bem' : 'Cadastro salvo',
        mensagem: resposta.mensagem,
        icone: '✓',
        somenteOk: true,
        textoConfirmar: 'OK',
      });
    } catch (e) {
      setDialogo({
        titulo: 'Não foi possível salvar',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '!',
        somenteOk: true,
        textoConfirmar: 'OK',
      });
    } finally {
      setSalvando(false);
    }
  }

  function campo(campoNome: Campo) {
    const erro = erros[campoNome];
    const placeholder = campoNome === 'documento'
      ? (cadastro.documento_mascarado
          ? `${cadastro.documento_mascarado} (vazio mantém)`
          : 'Somente números')
      : campoNome === 'data_nascimento'
        ? '31/12/2000'
        : campoNome === 'email'
          ? 'seu@email.com'
          : campoNome === 'telefone'
            ? '(51) 99999-9999'
            : ROTULOS[campoNome];
    return (
      <View key={campoNome} style={styles.campo}>
        <Text style={[styles.rotulo, erro ? styles.erroTexto : null]}>
          {ROTULOS[campoNome]}
        </Text>
        <TextInput
          value={valores[campoNome]}
          onChangeText={(texto) => mudar(campoNome, texto)}
          onFocus={() => setFoco(campoNome)}
          onBlur={() => setFoco(null)}
          keyboardType={
            campoNome === 'email'
              ? 'email-address'
              : campoNome === 'data_nascimento'
                ? 'numeric'
                : campoNome === 'telefone' || campoNome === 'documento'
                  ? 'phone-pad'
                : 'default'}
          autoCapitalize={campoNome === 'email' ? 'none' : 'words'}
          autoCorrect={false}
          placeholder={placeholder}
          placeholderTextColor={colors.mutedFraco}
          style={[
            styles.entrada,
            foco === campoNome ? styles.entradaFoco : null,
            erro ? styles.entradaErro : null,
          ]}
          accessibilityLabel={ROTULOS[campoNome]}
        />
        {erro ? <Text style={styles.erroTexto}>{erro}</Text> : null}
      </View>
    );
  }

  return (
    <Card style={styles.card}>
      <Text style={styles.eyebrow}>
        {(academiaNome ? `${academiaNome} · ` : '') + 'Primeiro acesso'}
      </Text>
      <Text style={styles.titulo}>Complete seu cadastro</Text>
      <Text style={ui.muted}>
        Essencial primeiro. Você usa o sistema normal enquanto
        completa; pode pular e voltar depois pelo lembrete. CPF,
        telefone e e-mail novos só valem depois da validação da
        administração.
      </Text>
      {cadastro.faltantes_rotulos.length > 0 ? (
        <Text style={ui.muted}>
          Ainda faltam: {cadastro.faltantes_rotulos.join(', ')}.
        </Text>
      ) : null}
      {cadastro.pendentes_validacao.length > 0 ? (
        <Text style={styles.pendente}>
          Aguardando validação da administração:{' '}
          {cadastro.pendentes_validacao.join(', ')}.
        </Text>
      ) : null}
      {cadastro.divergencia ? (
        <Text style={styles.erroTexto}>
          Divergência sinalizada: {cadastro.divergencia}
        </Text>
      ) : null}

      <View style={styles.grade}>{campos.map(campo)}</View>

      <Pressable
        style={styles.cienciaLinha}
        disabled={cienciaDada}
        onPress={() => {
          setCiencia((atual) => !atual);
          setErroCiencia(false);
        }}
        accessibilityRole="checkbox"
        accessibilityState={{
          checked: cienciaDada || ciencia,
          disabled: cienciaDada,
        }}
        accessibilityLabel="Ciência da Política de Privacidade e dos Termos de Uso"
      >
        <View
          style={[
            styles.checkbox,
            (cienciaDada || ciencia) ? styles.checkboxMarcado : null,
            erroCiencia ? styles.checkboxErro : null,
          ]}
        >
          {(cienciaDada || ciencia) ? (
            <Text style={styles.checkboxMarca}>✓</Text>
          ) : null}
        </View>
        <Text
          style={[
            styles.cienciaTexto,
            erroCiencia ? styles.erroTexto : null,
          ]}
        >
          {cienciaDada ? (
            <>
              Você já deu ciência da{' '}
              <Text
                style={styles.link}
                onPress={() => void Linking.openURL(`${API_URL}/privacidade/`)}
              >
                Política de Privacidade
              </Text>{' '}
              e dos{' '}
              <Text
                style={styles.link}
                onPress={() => void Linking.openURL(`${API_URL}/termos/`)}
              >
                Termos de Uso
              </Text>{' '}
              em {formatarData(cadastro.ciencia.data)} (versão{' '}
              {cadastro.ciencia.versao}). Não precisa marcar de novo.
            </>
          ) : (
            <>
              Li e estou ciente da{' '}
              <Text
                style={styles.link}
                onPress={() => void Linking.openURL(`${API_URL}/privacidade/`)}
              >
                Política de Privacidade
              </Text>{' '}
              e dos{' '}
              <Text
                style={styles.link}
                onPress={() => void Linking.openURL(`${API_URL}/termos/`)}
              >
                Termos de Uso
              </Text>{' '}
              (versão {cadastro.ciencia.versao_atual}; obrigatório
              para salvar; pular não é consentimento).
            </>
          )}
        </Text>
      </Pressable>
      {erroCiencia ? (
        <Text style={styles.erroTexto}>
          Confirme que leu a Política de Privacidade e os Termos
          de Uso.
        </Text>
      ) : null}

      <View style={styles.acoes}>
        <View style={styles.acaoPrincipal}>
          <Botao
            texto="Salvar cadastro"
            aoTocar={() => void enviar()}
            carregando={salvando}
          />
        </View>
        <View style={styles.acaoSecundaria}>
          <Botao
            texto="Pular por agora"
            variante="secundario"
            aoTocar={() => void enviar('pular')}
            desabilitado={salvando}
          />
        </View>
      </View>
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </Card>
  );
}

const styles = StyleSheet.create({
  card: { gap: spacing.sm },
  eyebrow: {
    color: colors.accent,
    fontSize: 12,
    fontWeight: '900',
    letterSpacing: 1,
    textTransform: 'uppercase',
  },
  titulo: { color: colors.text, fontSize: 24, fontWeight: '900' },
  pendente: { color: colors.accent, fontSize: 14, fontWeight: '700' },
  grade: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    columnGap: spacing.sm,
    rowGap: spacing.sm,
  },
  campo: { width: '48%', flexGrow: 1, gap: spacing.xs },
  rotulo: {
    color: colors.muted,
    fontSize: 12,
    fontWeight: '800',
    letterSpacing: 0.6,
    textTransform: 'uppercase',
  },
  entrada: {
    color: colors.text,
    fontSize: 15,
    fontWeight: '700',
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    minHeight: 50,
  },
  entradaFoco: { borderColor: colors.accent },
  entradaErro: { borderColor: colors.danger },
  erroTexto: { color: colors.danger, fontSize: 13, fontWeight: '700' },
  cienciaLinha: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
    paddingTop: spacing.xs,
  },
  checkbox: {
    width: 24,
    height: 24,
    borderRadius: 6,
    borderWidth: 2,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 2,
  },
  checkboxMarcado: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
  },
  checkboxErro: { borderColor: colors.danger },
  checkboxMarca: {
    color: colors.onAccent,
    fontSize: 15,
    fontWeight: '900',
  },
  cienciaTexto: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 20,
    flex: 1,
  },
  link: { color: colors.accent, fontWeight: '900' },
  acoes: { flexDirection: 'row', gap: spacing.sm },
  acaoPrincipal: { flex: 1.2 },
  acaoSecundaria: { flex: 1 },
});
