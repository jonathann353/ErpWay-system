import React, { useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import {
  BarraProgresso,
  Botao,
  Card,
  Carregando,
  EstadoErro,
  GraficoBarras,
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

function Kpi({ valor, rotulo }: { valor: string; rotulo: string }) {
  return (
    <Card style={styles.kpi}>
      <Text style={styles.kpiValor}>{valor}</Text>
      <Text style={styles.kpiRotulo}>{rotulo}</Text>
    </Card>
  );
}

export default function HomeScreen({
  aoAbrirTreino,
  aoAbrirPagamento,
}: {
  aoAbrirTreino: () => void;
  aoAbrirPagamento: () => void;
}) {
  const buscar = useCallback(async () => {
    const [eu, avaliacoes] = await Promise.all([
      api.eu(),
      api.avaliacoes().catch(() => null),
    ]);
    return { eu, avaliacoes };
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

  return (
    <Tela
      titulo={`${saudacao()}, ${primeiroNome}`}
      subtitulo={eu.aluno.academia_nome}
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <View style={styles.kpis}>
        <Kpi valor={String(eu.kpis.treinos_concluidos)} rotulo="treinos concluídos" />
        <Kpi
          valor={`${eu.kpis.exercicios_concluidos}/${eu.kpis.exercicios_total}`}
          rotulo="exercícios feitos"
        />
        <Kpi
          valor={eu.kpis.dias_restantes_treino === null ? '—' : String(eu.kpis.dias_restantes_treino)}
          rotulo="dias restantes do treino"
        />
        <Kpi valor={String(eu.kpis.notificacoes_nao_lidas)} rotulo="avisos novos" />
      </View>

      <Card>
        <Text style={styles.cardTitulo}>Progresso do treino atual</Text>
        <BarraProgresso percentual={eu.kpis.progresso_percentual} />
        <Text style={ui.muted}>{Math.round(eu.kpis.progresso_percentual)}% concluído</Text>
      </Card>

      <Card>
        <Text style={styles.cardTitulo}>Treino de hoje</Text>
        {treino ? (
          <>
            <Text style={styles.destaque}>
              {treino.tipo_treino ?? 'Treino'}
              {treino.objetivo ? ` · ${treino.objetivo}` : ''}
            </Text>
            {typeof treino.exercicios_total === 'number' ? (
              <Text style={ui.muted}>
                {treino.exercicios_concluidos ?? 0} de {treino.exercicios_total} exercícios
                concluídos
              </Text>
            ) : null}
            <Botao texto="Abrir meu treino" aoTocar={aoAbrirTreino} />
          </>
        ) : (
          <Text style={ui.muted}>
            Nenhum treino ativo no momento. Fale com seu instrutor
            {eu.aluno.nome_instrutor ? ` (${eu.aluno.nome_instrutor})` : ''} para montar o próximo.
          </Text>
        )}
      </Card>

      {avaliacoes && avaliacoes.grafico.pesos.some((p) => p !== null) ? (
        <Card>
          <Text style={styles.cardTitulo}>Seu peso nas avaliações</Text>
          <GraficoBarras
            labels={avaliacoes.grafico.labels.slice(-6)}
            valores={avaliacoes.grafico.pesos.slice(-6)}
            unidade=" kg"
          />
        </Card>
      ) : null}

      <Card>
        <Text style={styles.cardTitulo}>Última avaliação</Text>
        {avaliacao ? (
          <Text style={ui.muted}>
            {formatarData(avaliacao.data_avaliacao)}
            {avaliacao.peso != null ? ` · ${avaliacao.peso} kg` : ''}
            {avaliacao.imc != null ? ` · IMC ${avaliacao.imc}` : ''}
            {avaliacao.meta ? `\nMeta: ${avaliacao.meta}` : ''}
          </Text>
        ) : (
          <Text style={ui.muted}>Você ainda não tem avaliação física registrada.</Text>
        )}
      </Card>

      <Card>
        <Text style={styles.cardTitulo}>Pagamento</Text>
        <Text style={ui.muted}>
          {eu.plano.nome ? `Plano ${eu.plano.nome}` : 'Sem plano ativo'}
          {eu.plano.valor_fmt ? ` · ${eu.plano.valor_fmt}` : ''}
          {eu.pagamento.status ? `\nSituação: ${eu.pagamento.status}` : ''}
          {eu.pagamento.pix_pendente ? '\nVocê tem um Pix pendente.' : ''}
        </Text>
        <Botao texto="Ver pagamento" aoTocar={aoAbrirPagamento} variante="secundario" />
      </Card>
    </Tela>
  );
}

const styles = StyleSheet.create({
  kpis: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  kpi: { flexBasis: '47%', flexGrow: 1 },
  kpiValor: { color: colors.accent, fontSize: 30, fontWeight: '900' },
  kpiRotulo: { color: colors.muted, fontSize: 13 },
  cardTitulo: { color: colors.text, fontSize: 17, fontWeight: '800' },
  destaque: { color: colors.text, fontSize: 16, fontWeight: '600' },
});
