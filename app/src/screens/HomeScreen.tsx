import React, { useCallback } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import {
  AnelProgresso,
  Avatar,
  Botao,
  Card,
  Carregando,
  Entrada,
  EstadoErro,
  GraficoLinha,
  Pressionavel,
  Secao,
  Tela,
  formatarData,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, spacing } from '../theme';

function saudacao(): string {
  const hora = new Date().getHours();
  if (hora < 12) return 'Bom dia';
  if (hora < 18) return 'Boa tarde';
  return 'Boa noite';
}

function Kpi({
  icone,
  valor,
  rotulo,
}: {
  icone: string;
  valor: string;
  rotulo: string;
}) {
  return (
    <Card style={styles.kpi}>
      <Text style={styles.kpiIcone}>{icone}</Text>
      <Text style={styles.kpiValor}>{valor}</Text>
      <Text style={styles.kpiRotulo}>{rotulo}</Text>
    </Card>
  );
}

export default function HomeScreen({
  aoAbrirTreino,
  aoAbrirPagamento,
  aoAbrirEvolucao,
}: {
  aoAbrirTreino: () => void;
  aoAbrirPagamento: () => void;
  aoAbrirEvolucao: () => void;
}) {
  const buscar = useCallback(async (forcar: boolean) => {
    // Uma chamada alimenta todas as telas (cache no cliente):
    // abrir o app nao le mais o perfil inteiro por aba.
    const dados = await api.inicio(forcar);
    return { eu: dados.eu, avaliacoes: dados.avaliacoes };
  }, []);
  const { dados, carregando, atualizando, erro, recarregar } = useDados(buscar);

  if (carregando) return <Carregando texto="Carregando seu resumo…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Início">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }

  const { eu, avaliacoes } = dados;
  const primeiroNome = eu.aluno.nome.split(' ')[0] ?? eu.aluno.nome;
  const treino = eu.treino_hoje;
  const avaliacao = eu.ultima_avaliacao;
  const percentual = Math.round(eu.kpis.progresso_percentual);

  return (
    <Tela
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Entrada>
        <View style={styles.topo}>
          <Avatar nome={eu.aluno.nome} />
          <View style={styles.topoTexto}>
            <Text style={styles.saudacao}>
              {saudacao()}, {primeiroNome}
            </Text>
            <Text style={ui.muted}>{eu.aluno.academia_nome}</Text>
          </View>
          {eu.kpis.notificacoes_nao_lidas > 0 ? (
            <View style={styles.seloAvisos}>
              <Text style={styles.seloAvisosTexto}>
                🔔 {eu.kpis.notificacoes_nao_lidas}
              </Text>
            </View>
          ) : null}
        </View>
      </Entrada>

      <Entrada atraso={70}>
        <Card destaque style={styles.hero}>
          <View style={styles.heroBrilho} />
          <AnelProgresso percentual={eu.kpis.progresso_percentual} tamanho={138}>
            <Text style={styles.anelValor}>{percentual}%</Text>
            <Text style={styles.anelRotulo}>do treino</Text>
          </AnelProgresso>
          <View style={styles.heroTexto}>
            <Text style={styles.heroTitulo}>
              {treino ? treino.tipo_treino ?? 'Treino de hoje' : 'Sem treino ativo'}
            </Text>
            <Text style={ui.muted}>
              {treino
                ? `${treino.objetivo ? `${treino.objetivo}\n` : ''}${
                    typeof treino.exercicios_total === 'number'
                      ? `${treino.exercicios_concluidos ?? 0} de ${treino.exercicios_total} exercícios feitos`
                      : 'Seu treino está pronto'
                  }`
                : `Fale com seu instrutor${
                    eu.aluno.nome_instrutor ? ` (${eu.aluno.nome_instrutor})` : ''
                  } para montar o próximo.`}
            </Text>
            {treino ? (
              <Botao texto="▶  Treinar agora" aoTocar={aoAbrirTreino} />
            ) : null}
          </View>
        </Card>
      </Entrada>

      <Entrada atraso={140}>
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.kpis}
        >
          <Kpi
            icone="🏆"
            valor={String(eu.kpis.treinos_concluidos)}
            rotulo="treinos concluídos"
          />
          <Kpi
            icone="✓"
            valor={`${eu.kpis.exercicios_concluidos}/${eu.kpis.exercicios_total}`}
            rotulo="exercícios feitos"
          />
          <Kpi
            icone="◷"
            valor={
              eu.kpis.dias_restantes_treino === null
                ? '—'
                : String(eu.kpis.dias_restantes_treino)
            }
            rotulo="dias restantes do treino"
          />
          <Kpi
            icone="🔔"
            valor={String(eu.kpis.notificacoes_nao_lidas)}
            rotulo="avisos novos"
          />
        </ScrollView>
      </Entrada>

      {avaliacoes && avaliacoes.grafico.pesos.some((p) => p !== null) ? (
        <Entrada atraso={210}>
          <Secao titulo="Sua evolução" acao="Ver tudo" aoTocarAcao={aoAbrirEvolucao} />
          <Pressionavel aoTocar={aoAbrirEvolucao}>
            <Card>
              <Text style={styles.cardTitulo}>Peso nas avaliações</Text>
              <GraficoLinha
                labels={avaliacoes.grafico.labels.slice(-6)}
                valores={avaliacoes.grafico.pesos.slice(-6)}
                unidade=" kg"
              />
            </Card>
          </Pressionavel>
        </Entrada>
      ) : null}

      <Entrada atraso={280}>
        <View style={styles.dupla}>
          <Pressionavel aoTocar={aoAbrirEvolucao} style={styles.duplaItem}>
            <Card style={styles.duplaCard}>
              <Text style={styles.duplaIcone}>↗</Text>
              <Text style={styles.cardTitulo}>Última avaliação</Text>
              <Text style={ui.muted}>
                {avaliacao
                  ? `${formatarData(avaliacao.data_avaliacao)}${
                      avaliacao.peso != null ? `\n${avaliacao.peso} kg` : ''
                    }${avaliacao.imc != null ? ` · IMC ${avaliacao.imc}` : ''}${
                      avaliacao.meta ? `\nMeta: ${avaliacao.meta}` : ''
                    }`
                  : 'Nenhuma avaliação registrada ainda.'}
              </Text>
            </Card>
          </Pressionavel>
          <Pressionavel aoTocar={aoAbrirPagamento} style={styles.duplaItem}>
            <Card style={styles.duplaCard}>
              <Text style={styles.duplaIcone}>◉</Text>
              <Text style={styles.cardTitulo}>Pagamento</Text>
              <Text style={ui.muted}>
                {eu.plano.nome ? `Plano ${eu.plano.nome}` : 'Sem plano ativo'}
                {eu.plano.valor_fmt ? `\n${eu.plano.valor_fmt}` : ''}
                {eu.pagamento.status ? `\n${eu.pagamento.status}` : ''}
                {eu.pagamento.pix_pendente ? '\nPix pendente esperando você.' : ''}
              </Text>
              <Text style={styles.link}>Ver pagamento ›</Text>
            </Card>
          </Pressionavel>
        </View>
      </Entrada>
    </Tela>
  );
}

const styles = StyleSheet.create({
  topo: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  topoTexto: { flex: 1, gap: 2 },
  saudacao: { color: colors.text, fontSize: 24, fontWeight: '900', letterSpacing: -0.4 },
  seloAvisos: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 7,
  },
  seloAvisosTexto: { color: colors.accent, fontWeight: '800' },
  hero: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    overflow: 'hidden',
    paddingVertical: spacing.lg,
  },
  heroBrilho: {
    position: 'absolute',
    right: -70,
    top: -70,
    width: 190,
    height: 190,
    borderRadius: 95,
    backgroundColor: colors.accent,
    opacity: 0.09,
  },
  anelValor: { color: colors.text, fontSize: 30, fontWeight: '900' },
  anelRotulo: { color: colors.muted, fontSize: 12, fontWeight: '700' },
  heroTexto: { flex: 1, gap: spacing.sm },
  heroTitulo: { color: colors.text, fontSize: 21, fontWeight: '900' },
  kpis: { gap: spacing.sm, paddingRight: spacing.md },
  kpi: { width: 142, minHeight: 118 },
  kpiIcone: { color: colors.accent, fontSize: 19 },
  kpiValor: { color: colors.text, fontSize: 29, fontWeight: '900' },
  kpiRotulo: { color: colors.muted, fontSize: 13, lineHeight: 17 },
  cardTitulo: { color: colors.text, fontSize: 17, fontWeight: '800' },
  dupla: { flexDirection: 'row', gap: spacing.sm },
  duplaItem: { flex: 1 },
  duplaCard: { flex: 1, minHeight: 168 },
  duplaIcone: { color: colors.accent, fontSize: 22, fontWeight: '900' },
  link: { color: colors.accent, fontWeight: '800', marginTop: 'auto' },
});
