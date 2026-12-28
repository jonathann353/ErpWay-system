import React, { useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import {
  AnelProgresso,
  BarrasSemana,
  Botao,
  Card,
  Carregando,
  Delta,
  Entrada,
  EstadoErro,
  GraficoLinha,
  Pressionavel,
  Secao,
  Selo,
  Tela,
  formatarData,
  styles as ui,
  useDados,
} from '../components/ui';
import {
  diasAte,
  duracaoEstimadaMin,
  formatarDelta,
  frequenciaDaSemana,
  maiorCarga,
  metaSemanal,
  numeroReal,
  treinosDoMes,
} from '../lib/derivados';
import { colors, glowAmarelo, radius, spacing } from '../theme';

export function rotuloStatusPagamento(status: string | null | undefined): string {
  const s = (status ?? '').toLowerCase();
  if (!s) return 'Sem pagamento registrado';
  if (s.includes('aprov') || s.includes('pago') || s.includes('paid') || s === 'paga')
    return 'Pago';
  if (s.includes('pend')) return 'Pendente';
  if (s.includes('cancel')) return 'Cancelado';
  if (s.includes('recus') || s.includes('rejeit')) return 'Recusado';
  if (s.includes('expir')) return 'Expirado';
  if (s.includes('estorn')) return 'Estornado';
  return status ?? '';
}

export function comReais(valorFmt: string | null | undefined): string {
  if (!valorFmt) return '';
  return valorFmt.trim().startsWith('R$') ? valorFmt : `R$ ${valorFmt}`;
}

function Kpi({
  valor,
  rotulo,
  deltaTexto,
  deltaValor,
  bomQuando = 'neutro',
  detalhe,
  aoTocar,
}: {
  valor: string;
  rotulo: string;
  deltaTexto?: string | null;
  deltaValor?: number | null;
  bomQuando?: 'sobe' | 'desce' | 'neutro';
  detalhe?: string;
  aoTocar?: () => void;
}) {
  const conteudo = (
    <Card style={styles.kpi}>
      <Text style={styles.kpiValor}>{valor}</Text>
      <Text style={styles.kpiRotulo}>{rotulo}</Text>
      <Delta texto={deltaTexto ?? null} valor={deltaValor ?? null} bomQuando={bomQuando} />
      {detalhe ? <Text style={styles.kpiDetalhe}>{detalhe}</Text> : null}
    </Card>
  );
  return (
    <View style={styles.kpiCaixa}>
      {aoTocar ? (
        <Pressionavel aoTocar={aoTocar} style={styles.kpiToque}>
          {conteudo}
        </Pressionavel>
      ) : (
        conteudo
      )}
    </View>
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
    return {
      eu: dados.eu,
      avaliacoes: dados.avaliacoes,
      treinos: dados.treinos ?? [],
      pagamentos: dados.pagamentos,
    };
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

  const { eu, avaliacoes, treinos, pagamentos } = dados;
  const treino = eu.treino_hoje;
  const ehHoje = eu.treino_hoje_eh_hoje !== false;
  const treinoCompleto =
    treinos.find((t) => t.cod_treino === treino?.cod_treino) ?? null;
  const avaliacao = eu.ultima_avaliacao;
  const feitos = treinoCompleto
    ? treinoCompleto.exercicios.filter((e) => e.concluido).length
    : (treino?.exercicios?.filter((e) => e.concluido).length ?? 0);
  const totalExercicios = treinoCompleto
    ? treinoCompleto.exercicios.length
    : (treino?.exercicios?.length ?? 0);
  const duracao = treinoCompleto ? duracaoEstimadaMin(treinoCompleto) : null;
  const meta = metaSemanal(treinos);
  const semana = frequenciaDaSemana(treinos);
  const treinosSemana = semana.reduce((soma, d) => soma + d.total, 0);
  const concluidosSemana = semana.reduce((soma, d) => soma + d.concluidos, 0);
  const doMes = treinosDoMes(treinos);
  const cargaMaxima = maiorCarga(treinos);
  const peso = numeroReal(avaliacao?.peso);
  const metaPeso = numeroReal(avaliacao?.meta);
  const difPeso = numeroReal(avaliacoes?.peso_diferenca);
  const pixPendente = eu.pagamento.pix_pendente ?? pagamentos?.pix_pendente;
  const vencimento =
    pixPendente?.vencimento ??
    pagamentos?.boleto_pendente?.vencimento ??
    pagamentos?.cartao_salvo?.proxima_cobranca ??
    null;
  const diasParaVencer = diasAte(vencimento);
  const hora = new Date().getHours();
  const saudacao = hora < 12 ? 'Bom dia' : hora < 18 ? 'Boa tarde' : 'Boa noite';
  const primeiroNome = eu.aluno.nome.split(' ')[0] ?? eu.aluno.nome;

  return (
    <Tela atualizando={atualizando} aoAtualizar={() => void recarregar(true)}>
      <Entrada>
        <Text style={styles.saudacao}>
          {saudacao}, {primeiroNome}
        </Text>
        <Text style={styles.tituloGrande}>
          {treino?.tipo_treino
            ? ehHoje
              ? `Hoje é dia de ${treino.tipo_treino}`
              : `Próximo treino: ${treino.tipo_treino}`
            : 'Sem treino ativo'}
        </Text>
      </Entrada>

      <Entrada atraso={60}>
        {treino ? (
          <View style={styles.cardAmarelo}>
            <View style={styles.amareloBrilho} />
            <Selo
              texto={ehHoje ? 'Treino de hoje' : 'Próximo treino'}
              tom="escuro"
            />
            <Text style={styles.amareloNome}>
              {treino.tipo_treino ?? 'Treino de hoje'}
            </Text>
            <Text style={styles.amareloDetalhe}>
              {[
                totalExercicios > 0
                  ? `${totalExercicios} exercícios${feitos > 0 ? ` · ${feitos} feitos` : ''}`
                  : null,
                duracao ? `~${duracao} min de descanso` : null,
                eu.aluno.nome_instrutor
                  ? `com ${eu.aluno.nome_instrutor}`
                  : null,
                treino.objetivo,
              ]
                .filter(Boolean)
                .join(' · ')}
            </Text>
            <Botao
              texto={
                totalExercicios > 0 && feitos >= totalExercicios
                  ? '✓ Ver treino concluído'
                  : feitos > 0
                    ? '▶  Continuar treino'
                    : '▶  Começar treino'
              }
              variante="escuro"
              aoTocar={aoAbrirTreino}
            />
          </View>
        ) : (
          <Card destaque>
            <Text style={styles.cardTitulo}>Nenhum treino ativo</Text>
            <Text style={ui.muted}>
              Fale com seu instrutor
              {eu.aluno.nome_instrutor ? ` (${eu.aluno.nome_instrutor})` : ''}{' '}
              para montar o próximo treino.
            </Text>
          </Card>
        )}
      </Entrada>

      {meta ? (
        <Entrada atraso={110}>
          <Card style={styles.metaCard}>
            <AnelProgresso percentual={meta.percentual} tamanho={96} espessura={11}>
              <Text style={styles.anelValor}>{meta.percentual}%</Text>
            </AnelProgresso>
            <View style={styles.metaTexto}>
              <Text style={styles.cardTitulo}>
                {meta.daSemana ? 'Meta da semana' : 'Meta do plano'}
              </Text>
              <Text style={ui.muted}>
                {meta.concluidos} de {meta.total} treino(s) concluído(s)
                {meta.daSemana ? ' nesta semana' : ' no seu plano'}.
              </Text>
              <Selo
                texto={meta.percentual >= 100 ? '✓ Meta batida' : `${meta.total - meta.concluidos} restante(s)`}
                tom={meta.percentual >= 100 ? 'verde' : 'neutro'}
              />
            </View>
          </Card>
        </Entrada>
      ) : null}

      <Entrada atraso={160}>
        <View style={styles.kpis}>
          <Kpi
            valor={peso !== null ? `${String(peso).replace('.', ',')} kg` : '—'}
            rotulo="peso atual"
            deltaTexto={
              difPeso !== null
                ? `${formatarDelta(difPeso, ' kg', 1)} nas avaliações`
                : null
            }
            deltaValor={difPeso}
            bomQuando={
              peso !== null && metaPeso !== null && metaPeso !== peso
                ? metaPeso < peso
                  ? 'desce'
                  : 'sobe'
                : 'neutro'
            }
            detalhe={peso === null ? 'sem avaliação ainda' : undefined}
            aoTocar={aoAbrirEvolucao}
          />
          <Kpi
            valor={String(doMes.atual)}
            rotulo="treinos no mês"
            deltaTexto={`${formatarDelta(doMes.delta)} vs mês anterior`}
            deltaValor={doMes.delta}
            bomQuando="sobe"
            aoTocar={aoAbrirTreino}
          />
          {cargaMaxima !== null ? (
            <Kpi
              valor={`${String(cargaMaxima).replace('.', ',')} kg`}
              rotulo="maior carga"
              detalhe="do seu plano atual"
              aoTocar={aoAbrirTreino}
            />
          ) : (
            <Kpi
              valor={`${eu.kpis.exercicios_concluidos}/${eu.kpis.exercicios_total}`}
              rotulo="exercícios feitos"
              detalhe={`${Math.round(eu.kpis.progresso_percentual)}% do total`}
              aoTocar={aoAbrirTreino}
            />
          )}
          {diasParaVencer !== null ? (
            <Kpi
              valor={String(Math.abs(diasParaVencer))}
              rotulo={diasParaVencer >= 0 ? 'dias para vencer' : 'dias vencida'}
              deltaTexto={
                vencimento ? `vence em ${formatarData(vencimento)}` : null
              }
              deltaValor={diasParaVencer >= 0 ? 1 : -1}
              bomQuando="sobe"
              aoTocar={aoAbrirPagamento}
            />
          ) : (
            <Kpi
              valor={
                eu.plano.valor_fmt ? comReais(eu.plano.valor_fmt) : '—'
              }
              rotulo="mensalidade"
              detalhe={rotuloStatusPagamento(eu.pagamento.status)}
              aoTocar={aoAbrirPagamento}
            />
          )}
        </View>
      </Entrada>

      <Entrada atraso={210}>
        <Card>
          <View style={styles.cardTopo}>
            <Text style={styles.cardTitulo}>Frequência da semana</Text>
            <Selo
              texto={
                treinosSemana > 0
                  ? `${concluidosSemana}/${treinosSemana} treinos`
                  : 'sem treino na semana'
              }
              tom="neutro"
            />
          </View>
          <BarrasSemana dias={semana} />
          <Text style={styles.legenda}>
            {treinosSemana > 0
              ? 'Barra cheia: treino do dia concluído. Parcial: parte dos exercícios feitos.'
              : 'Nenhum treino marcado de segunda a domingo nesta semana.'}
          </Text>
        </Card>
      </Entrada>

      {avaliacoes && avaliacoes.grafico.pesos.some((p) => p !== null) ? (
        <Entrada atraso={260}>
          <Pressionavel aoTocar={aoAbrirEvolucao}>
            <Card>
              <View style={styles.cardTopo}>
                <Text style={styles.cardTitulo}>Evolução do peso</Text>
                {difPeso !== null ? (
                  <Selo
                    texto={`${formatarDelta(difPeso, ' kg', 1)} no total`}
                    tom="amarelo"
                  />
                ) : null}
              </View>
              <GraficoLinha
                labels={avaliacoes.grafico.labels.slice(-6)}
                valores={avaliacoes.grafico.pesos.slice(-6)}
                unidade=" kg"
                area
              />
            </Card>
          </Pressionavel>
        </Entrada>
      ) : null}

      <Entrada atraso={310}>
        <Secao titulo="Mensalidade" />
        <Card destaque={Boolean(pixPendente)}>
          <View style={styles.cardTopo}>
            <Text style={styles.cardTitulo}>
              {eu.plano.nome ?? 'Sem plano ativo'}
            </Text>
            <Selo
              texto={
                pixPendente
                  ? 'Pix pendente'
                  : rotuloStatusPagamento(eu.pagamento.status)
              }
              tom={pixPendente ? 'amarelo' : 'neutro'}
            />
          </View>
          {eu.plano.valor_fmt ? (
            <Text style={styles.mensalidadeValor}>
              {comReais(eu.plano.valor_fmt)}
            </Text>
          ) : null}
          <Text style={ui.muted}>
            {vencimento
              ? `Vence em ${formatarData(vencimento)}.`
              : 'Pague pelo app; a baixa é automática após a confirmação.'}
          </Text>
          {eu.plano.nome ? (
            <Botao
              texto={pixPendente ? '◆  Ver Pix pendente' : '◆  Pagar com Pix'}
              aoTocar={aoAbrirPagamento}
            />
          ) : null}
        </Card>
      </Entrada>
    </Tela>
  );
}

const styles = StyleSheet.create({
  saudacao: { color: colors.muted, fontSize: 16, fontWeight: '700' },
  tituloGrande: {
    color: colors.text,
    fontSize: 34,
    fontWeight: '900',
    letterSpacing: -0.8,
    lineHeight: 40,
  },
  cardAmarelo: {
    backgroundColor: colors.accent,
    borderRadius: radius.xl,
    padding: spacing.lg,
    gap: spacing.sm,
    overflow: 'hidden',
    ...glowAmarelo,
  },
  amareloBrilho: {
    position: 'absolute',
    right: -60,
    bottom: -90,
    width: 220,
    height: 220,
    borderRadius: 110,
    backgroundColor: '#FFFFFF',
    opacity: 0.16,
  },
  amareloNome: {
    color: colors.onAccent,
    fontSize: 28,
    fontWeight: '900',
    letterSpacing: -0.5,
  },
  amareloDetalhe: { color: 'rgba(22,19,0,0.78)', fontSize: 15, lineHeight: 21 },
  metaCard: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  metaTexto: { flex: 1, gap: spacing.xs },
  anelValor: { color: colors.text, fontSize: 24, fontWeight: '900' },
  kpis: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  kpiCaixa: { flexBasis: '48%', flexGrow: 1 },
  kpiToque: { flex: 1 },
  kpi: { flex: 1, minHeight: 118, justifyContent: 'center' },
  kpiValor: { color: colors.text, fontSize: 28, fontWeight: '900' },
  kpiRotulo: { color: colors.muted, fontSize: 13, lineHeight: 17 },
  kpiDetalhe: { color: colors.mutedFraco, fontSize: 12, fontWeight: '700' },
  cardTitulo: { color: colors.text, fontSize: 17, fontWeight: '800', flex: 1 },
  cardTopo: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  legenda: { color: colors.mutedFraco, fontSize: 12, lineHeight: 17 },
  mensalidadeValor: { color: colors.accent, fontSize: 34, fontWeight: '900' },
});
