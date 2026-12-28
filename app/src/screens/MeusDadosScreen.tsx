import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import * as ImagePicker from 'expo-image-picker';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import {
  Avatar,
  Botao,
  Card,
  Carregando,
  Dialogo,
  Entrada,
  EstadoErro,
  Secao,
  Selo,
  Tela,
  formatarData,
  styles as ui,
  useDados,
  vibrar,
  type DialogoDados,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';
import { comReais } from './HomeScreen';

function Linha({
  rotulo,
  valor,
}: {
  rotulo: string;
  valor: string | null | undefined;
}) {
  return (
    <View style={styles.linha}>
      <Text style={styles.rotulo}>{rotulo}</Text>
      <Text style={styles.valor}>{valor?.trim() ? valor : '—'}</Text>
    </View>
  );
}

function CampoEditavel({
  rotulo,
  valor,
  aoMudar,
  erro,
  teclado,
  placeholder,
}: {
  rotulo: string;
  valor: string;
  aoMudar: (texto: string) => void;
  erro?: string;
  teclado?: 'email-address' | 'phone-pad';
  placeholder: string;
}) {
  return (
    <View style={styles.campo}>
      <Text style={[styles.campoRotulo, erro ? styles.campoErroTexto : null]}>
        {rotulo}
      </Text>
      <TextInput
        value={valor}
        onChangeText={aoMudar}
        keyboardType={teclado}
        autoCapitalize="none"
        autoCorrect={false}
        placeholder={placeholder}
        placeholderTextColor={colors.mutedFraco}
        style={[styles.campoEntrada, erro ? styles.campoErroBorda : null]}
        accessibilityLabel={rotulo}
      />
      {erro ? <Text style={styles.campoErroTexto}>{erro}</Text> : null}
    </View>
  );
}

/**
 * Meus dados / meu cadastro: a mesma tela, completa. Aberta
 * pelo card de perfil (foto no cabecalho) ou pela Configuracao.
 * Documento vem mascarado do servidor. O aluno altera o
 * proprio e-mail, telefone e foto de perfil aqui; objetivo e
 * metrica do instrutor e nao aparece no cadastro dele.
 */
export default function MeusDadosScreen() {
  const { aluno } = useAuth();
  const buscar = useCallback(async (forcar: boolean) => {
    const inicio = await api.inicio(forcar);
    return { eu: inicio.eu };
  }, []);
  const { dados, carregando, atualizando, erro, recarregar } =
    useDados(buscar);
  const [email, setEmail] = useState('');
  const [telefone, setTelefone] = useState('');
  const [erros, setErros] = useState<{ email?: string; telefone?: string }>(
    {},
  );
  const [salvando, setSalvando] = useState(false);
  const [enviandoFoto, setEnviandoFoto] = useState(false);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);

  const emailServidor = dados?.eu.aluno.email ?? '';
  const telefoneServidor = dados?.eu.aluno.telefone ?? '';
  useEffect(() => {
    setEmail(emailServidor);
    setTelefone(telefoneServidor);
  }, [emailServidor, telefoneServidor]);

  if (carregando) return <Carregando texto="Carregando seus dados…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Meus dados">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }

  const { eu } = dados;
  const nome = eu.aluno.nome ?? aluno?.nome ?? 'Aluno';
  const alterado =
    email.trim().toLowerCase() !== emailServidor.trim().toLowerCase() ||
    telefone.trim() !== telefoneServidor.trim();

  const salvar = async () => {
    const novosErros: typeof erros = {};
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      novosErros.email = 'Informe um e-mail válido.';
    }
    const digitos = telefone.replace(/\D/g, '');
    if (digitos.length < 10 || digitos.length > 15) {
      novosErros.telefone = 'Informe um telefone válido com DDD.';
    }
    setErros(novosErros);
    if (Object.keys(novosErros).length > 0) return;
    setSalvando(true);
    try {
      const resposta = await api.atualizarContato(
        email.trim(),
        telefone.trim(),
      );
      vibrar();
      await recarregar(true);
      setDialogo({
        titulo: 'Dados atualizados',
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
  };

  const trocarFoto = async () => {
    const permissao = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permissao.granted) {
      setDialogo({
        titulo: 'Foto de perfil',
        mensagem:
          'Para trocar a foto, permita o acesso às suas fotos nas configurações do aparelho.',
        icone: '◎',
        somenteOk: true,
        textoConfirmar: 'OK',
      });
      return;
    }
    const escolha = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'],
      allowsEditing: true,
      aspect: [1, 1],
      quality: 0.85,
    });
    const uri = escolha.assets?.[0]?.uri;
    if (escolha.canceled || !uri) return;
    setEnviandoFoto(true);
    try {
      const resposta = await api.enviarFoto(uri);
      vibrar();
      await recarregar(true);
      setDialogo({
        titulo: 'Foto atualizada',
        mensagem: resposta.mensagem,
        icone: '✓',
        somenteOk: true,
        textoConfirmar: 'OK',
      });
    } catch (e) {
      setDialogo({
        titulo: 'Não foi possível enviar a foto',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '!',
        somenteOk: true,
        textoConfirmar: 'OK',
      });
    } finally {
      setEnviandoFoto(false);
    }
  };

  const removerFoto = () => {
    setDialogo({
      titulo: 'Remover foto?',
      mensagem: 'Sua foto de perfil será removida e voltam as iniciais.',
      icone: '◎',
      perigo: true,
      textoConfirmar: 'Remover',
      aoConfirmar: () => {
        setDialogo(null);
        void (async () => {
          setEnviandoFoto(true);
          try {
            await api.removerFoto();
            await recarregar(true);
          } catch (e) {
            setDialogo({
              titulo: 'Não foi possível remover',
              mensagem: e instanceof Error ? e.message : 'Tente de novo.',
              icone: '!',
              somenteOk: true,
              textoConfirmar: 'OK',
            });
          } finally {
            setEnviandoFoto(false);
          }
        })();
      },
    });
  };

  return (
    <Tela
      titulo="Meus dados"
      subtitulo="Seu cadastro na academia"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Entrada>
        <Card destaque style={styles.perfil}>
          <View style={styles.perfilBrilho} />
          <Pressable
            onPress={() => void trocarFoto()}
            disabled={enviandoFoto}
            accessibilityLabel="Trocar foto de perfil"
            style={styles.fotoToque}
          >
            <Avatar nome={nome} tamanho={84} fotoUrl={eu.aluno.foto_url} />
            <View style={styles.fotoSelo}>
              <Text style={styles.fotoSeloTexto}>
                {enviandoFoto ? '…' : '✎'}
              </Text>
            </View>
          </Pressable>
          <Text style={styles.nome}>{nome}</Text>
          <Text style={ui.muted}>{eu.aluno.academia_nome}</Text>
          <View style={styles.selos}>
            {eu.aluno.status ? (
              <Selo texto={eu.aluno.status} tom="neutro" />
            ) : null}
            {eu.plano.nome ? (
              <Selo
                texto={`Plano ${eu.plano.nome}${eu.plano.valor_fmt ? ` · ${comReais(eu.plano.valor_fmt)}` : ''}`}
                tom="amarelo"
              />
            ) : null}
          </View>
          <View style={styles.fotoAcoes}>
            <Text
              style={styles.fotoAcao}
              onPress={() => void trocarFoto()}
            >
              {eu.aluno.foto_url ? 'Trocar foto' : 'Adicionar foto'}
            </Text>
            {eu.aluno.foto_url ? (
              <Text style={styles.fotoRemover} onPress={removerFoto}>
                Remover foto
              </Text>
            ) : null}
          </View>
        </Card>
      </Entrada>

      <Entrada atraso={70}>
        <Secao titulo="Cadastro" />
        <Card style={styles.grupo}>
          <Linha rotulo="Nome completo" valor={nome} />
          <View style={styles.divisor} />
          <CampoEditavel
            rotulo="E-mail"
            valor={email}
            aoMudar={(texto) => {
              setEmail(texto);
              setErros((atual) => ({ ...atual, email: undefined }));
            }}
            erro={erros.email}
            teclado="email-address"
            placeholder="seu@email.com"
          />
          <CampoEditavel
            rotulo="Telefone"
            valor={telefone}
            aoMudar={(texto) => {
              setTelefone(texto);
              setErros((atual) => ({ ...atual, telefone: undefined }));
            }}
            erro={erros.telefone}
            teclado="phone-pad"
            placeholder="(51) 99999-9999"
          />
          <View style={styles.divisor} />
          <Linha
            rotulo="Documento"
            valor={eu.aluno.documento_mascarado}
          />
          <View style={styles.divisor} />
          <Linha
            rotulo="Nascimento"
            valor={
              eu.aluno.data_nascimento
                ? formatarData(eu.aluno.data_nascimento)
                : null
            }
          />
          <View style={styles.divisor} />
          <Linha rotulo="Aluno desde" valor={eu.aluno.data_cadastro} />
          {alterado ? (
            <Botao
              texto="Salvar alterações"
              aoTocar={() => void salvar()}
              carregando={salvando}
            />
          ) : null}
        </Card>
      </Entrada>

      <Entrada atraso={140}>
        <Secao titulo="Academia" />
        <Card style={styles.grupo}>
          <Linha rotulo="Academia" valor={eu.aluno.academia_nome} />
          <View style={styles.divisor} />
          <Linha rotulo="Instrutor" valor={eu.aluno.nome_instrutor} />
          <View style={styles.divisor} />
          <Linha rotulo="Situação" valor={eu.aluno.status} />
          <View style={styles.divisor} />
          <Linha
            rotulo="Plano"
            valor={
              eu.plano.nome
                ? `${eu.plano.nome}${eu.plano.valor_fmt ? ` · ${comReais(eu.plano.valor_fmt)}/mês` : ''}`
                : 'Sem plano ativo'
            }
          />
        </Card>
      </Entrada>

      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </Tela>
  );
}

const styles = StyleSheet.create({
  perfil: {
    alignItems: 'center',
    overflow: 'hidden',
    paddingVertical: spacing.lg,
  },
  perfilBrilho: {
    position: 'absolute',
    left: -70,
    top: -90,
    width: 220,
    height: 220,
    borderRadius: 110,
    backgroundColor: colors.accent,
    opacity: 0.1,
  },
  fotoToque: { position: 'relative' },
  fotoSelo: {
    position: 'absolute',
    right: -2,
    bottom: -2,
    width: 28,
    height: 28,
    borderRadius: 14,
    backgroundColor: colors.accent,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colors.surface,
  },
  fotoSeloTexto: { color: colors.onAccent, fontSize: 14, fontWeight: '900' },
  fotoAcoes: {
    flexDirection: 'row',
    gap: spacing.lg,
    justifyContent: 'center',
  },
  fotoAcao: { color: colors.accent, fontSize: 15, fontWeight: '900' },
  fotoRemover: { color: colors.danger, fontSize: 15, fontWeight: '800' },
  nome: {
    color: colors.text,
    fontSize: 25,
    fontWeight: '900',
    textAlign: 'center',
  },
  selos: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  grupo: { paddingVertical: spacing.xs },
  linha: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    paddingVertical: spacing.sm,
    minHeight: 52,
  },
  rotulo: { color: colors.muted, fontSize: 14, fontWeight: '700', width: 118 },
  valor: { color: colors.text, fontSize: 15, fontWeight: '700', flex: 1 },
  divisor: { height: 1, backgroundColor: colors.border },
  campo: { paddingVertical: spacing.sm, gap: spacing.xs },
  campoRotulo: { color: colors.muted, fontSize: 14, fontWeight: '700' },
  campoEntrada: {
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
  campoErroBorda: { borderColor: colors.danger },
  campoErroTexto: { color: colors.danger, fontSize: 13, fontWeight: '700' },
});
