import React, { useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import {
  Avatar,
  Card,
  Carregando,
  Entrada,
  EstadoErro,
  Secao,
  Selo,
  Tela,
  formatarData,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, spacing } from '../theme';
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

/**
 * Meus dados / meu cadastro: a mesma tela, completa. Aberta
 * pelo card de perfil (foto no cabecalho) ou pela Configuracao.
 * Documento vem mascarado do servidor.
 */
export default function MeusDadosScreen({
  aoAbrirPagamento,
}: {
  aoAbrirPagamento?: () => void;
}) {
  const { aluno } = useAuth();
  const buscar = useCallback(async (forcar: boolean) => {
    const inicio = await api.inicio(forcar);
    return { eu: inicio.eu };
  }, []);
  const { dados, carregando, atualizando, erro, recarregar } =
    useDados(buscar);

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
          <Avatar nome={nome} tamanho={76} />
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
        </Card>
      </Entrada>

      <Entrada atraso={70}>
        <Secao titulo="Cadastro" />
        <Card style={styles.grupo}>
          <Linha rotulo="Nome completo" valor={nome} />
          <View style={styles.divisor} />
          <Linha rotulo="E-mail" valor={eu.aluno.email} />
          <View style={styles.divisor} />
          <Linha rotulo="Telefone" valor={eu.aluno.telefone} />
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
          <Linha rotulo="Objetivo" valor={eu.aluno.objetivo} />
          <View style={styles.divisor} />
          <Linha rotulo="Aluno desde" valor={eu.aluno.data_cadastro} />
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

      <Entrada atraso={210}>
        <Card>
          <Text style={styles.notaTitulo}>Algum dado errado?</Text>
          <Text style={ui.muted}>
            Para corrigir nome, contato ou documento, fale com a
            recepção ou com seu instrutor: a alteração é feita no
            cadastro da academia e aparece aqui.
          </Text>
          {aoAbrirPagamento ? (
            <Text style={styles.link} onPress={aoAbrirPagamento}>
              Ver mensalidade e pagamentos ›
            </Text>
          ) : null}
        </Card>
      </Entrada>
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
  notaTitulo: { color: colors.text, fontSize: 16, fontWeight: '800' },
  link: { color: colors.accent, fontSize: 15, fontWeight: '900' },
});
