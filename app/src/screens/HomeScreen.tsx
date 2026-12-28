import React, { useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import {
  AnelProgresso,
  BarraProgresso,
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
  icone,
  valor,
  rotulo,
  detalhe,
  aoTocar,
}: {
  icone: string;
  valor: string;
  rotulo: string;
  detalhe?: string;
  aoTocar?: () => void;
}) {
  const conteudo = (
    <Card style={styles.kpi}>
      <Text style={styles.kpiIcone}>{icone}</Text>
      <Text style={styles.kpiValor}>{valor}</Text>
      <Text style={styles.kpiRotulo}>{rotulo}</Text>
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

function LinhaInfo({ rotulo, valor }: { rotulo: string; valor: string }) {
  return (
    <View style={styles.linhaInfo}>
      <Text style={styles.linhaRotulo}>{rotulo}</Text>
      <Text style={styles.linhaValor}>{valor}</Text>
    </View>
  );
}

export default function HomeScreen({
  aoAbrirTreino,
  aoAbrirPagamento,
  aoAbrirEvolucao,
  aoAbrirCatalogo,
  aoAbrirAvisos,
}: {
  aoAbrirTreino: () => void;
  aoAbrirPagamento: () => void;
  aoAbrirEvolucao: () => void;
  aoAbrirCatalogo: () => void;
  aoAbrirAvisos: () => void;
}) {
  const buscar = useCallback(async (forcar: boolean) => {
    // Uma chamada alimenta todas as telas (cache no cliente):
    // abrir o app nao le mais o perfil inteiro por aba.
    const dados = await api.inicio(forcar);
    return {
      eu: dados.eu,
      avaliacoes: dados.avaliacoes,
      treinos: dados.treinos ?? [],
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

  const { eu, avaliacoes, treinos } = dados;
  const treino = eu.treino_hoje;
  const treinoCompleto =
    treinos.find((t) => t.cod_treino === treino?.cod_treino) ?? null;
  const avaliacao = eu.ultima_avaliacao;
  const percentual = Math.round(eu.kpis.progresso_percentual);
  const feitos = treinoCompleto
    ? treinoCompleto.exercicios.filter((e) => e.concluido).length
    : (treino?.exercicios_concluidos ?? 0);
  const totalExercicios = treinoCompleto
    ? treinoCompleto.exercicios.length
    : (treino?.exercicios_total ?? 0);
  const pixPendente = eu.pagamento.pix_pendente;

  return (
    <Tela atualizando={atualizando} aoAtualizar={() => void recarregar(true)}>
      <Entrada>
        <Card destaque style={styles.hero}>
          <View style={styles.heroBrilho} />
          <View style={styles.heroTopo}>
            <AnelProgresso percentual={eu.kpis.progresso_percentual} tamanho={124}>
              <Text style={styles.anelValor}>{percentual}%</Text>
              <Text style={styles.anelRotulo}>do treino</Text>
            </AnelProgresso>
            <View style={styles.heroTexto}>
              <Text style={styles.heroRotulo}>Treino atual</Text>
              <Text style={styles.heroTitulo}>
                {treino ? treino.tipo_treino ?? 'Treino de hoje' : 'Sem treino ativo'}
              </Text>
              <Text style={ui.muted}>
                {treino
                  ? [
                      treino.objetivo,
                      totalExercicios > 0
                        ? `${feitos} de ${totalExercicios} exercícios feitos`
                        : null,
                      treino.data_final
                        ? `Válido até ${formatarData(treino.data_final)}`
                        : null,
                    ]
                      .filter(Boolean)
                      .join('\n')
                  : `Fale com seu instrutor${
                      eu.aluno.nome_instrutor
                        ? ` (${eu.aluno.nome_instrutor})`
                        : ''
                    } para montar o próximo.`}
              </Text>
            </View>
          </View>
          <BarraProgresso percentual={eu.kpis.progresso_percentual} />
          {treino ? (
            <Botao
              texto={
                totalExercicios > 0 && feitos >= totalExercicios
                  ? '✓ Ver treino concluído'
                  : feitos > 0
                    ? '▶  Continuar treino'
                    : '▶  Treinar agora'
              }
              aoTocar={aoAbrirTreino}
            />
          ) : null}
        </Card>
      </Entrada>

      <Entrada atraso={80}>
        <Secao titulo="Seu resumo" />
        <View style={styles.kpis}>
          <Kpi
            icone="🏆"
            valor={String(eu.kpis.treinos_concluidos)}
            rotulo="treinos concluídos"
            detalhe={`de ${treinos.length} treino(s) no seu plano`}
            aoTocar={aoAbrirTreino}
          />
          <Kpi
            icone="✓"
            valor={`${eu.kpis.exercicios_concluidos}/${eu.kpis.exercicios_total}`}
            rotulo="exercícios feitos"
            detalhe={`${percentual}% do total`}
            aoTocar={aoAbrirTreino}
          />
          <Kpi
            icone="◷"
            valor={
              eu.kpis.dias_restantes_treino === null
                ? '—'
                : String(eu.kpis.dias_restantes_treino)
            }
            rotulo="dias restantes do treino"
            detalhe={
              treino?.data_final
                ? `até ${formatarData(treino.data_final)}`
                : undefined
            }
            aoTocar={aoAbrirTreino}
          />
          <Kpi
            icone="🔔"
            valor={String(eu.kpis.notificacoes_nao_lidas)}
            rotulo="avisos novos"
            detalhe={
              eu.kpis.notificacoes_nao_lidas > 0
                ? 'toque para abrir'
                : 'você está em dia'
            }
            aoTocar={aoAbrirAvisos}
          />
        </View>
      </Entrada>

      <Entrada atraso={150}>
        <Secao titulo="Acesso rápido" />
        <View style={styles.atalhos}>
          {[
            { icone: '🏋', rotulo: 'Treino', aoTocar: aoAbrirTreino },
            { icone: '▦', rotulo: 'Catálogo', aoTocar: aoAbrirCatalogo },
            { icone: '↗', rotulo: 'Evolução', aoTocar: aoAbrirEvolucao },
            { icone: '◆', rotulo: 'Pagamento', aoTocar: aoAbrirPagamento },
          ].map((atalho) => (
            <View key={atalho.rotulo} style={styles.atalhoCaixa}>
              <Pressionavel aoTocar={atalho.aoTocar} style={styles.kpiToque}>
                <Card style={styles.atalho}>
                  <Text style={styles.atalhoIcone}>{atalho.icone}</Text>
                  <Text style={styles.atalhoRotulo}>{atalho.rotulo}</Text>
                </Card>
              </Pressionavel>
            </View>
          ))}
        </View>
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

      <Entrada atraso={270}>
        <Secao titulo="Avaliação e pagamento" />
        <View style={styles.lista}>
          <Pressionavel aoTocar={aoAbrirEvolucao}>
            <Card>
              <View style={styles.cardTopo}>
                <Text style={styles.cardIcone}>↗</Text>
                <Text style={styles.cardTitulo}>Última avaliação</Text>
                <Text style={styles.link}>Ver ›</Text>
              </View>
              {avaliacao ? (
                <>
                  <LinhaInfo
                    rotulo="Data"
                    valor={formatarData(avaliacao.data_avaliacao)}
                  />
                  {avaliacao.peso != null ? (
                    <LinhaInfo rotulo="Peso" valor={`${avaliacao.peso} kg`} />
                  ) : null}
                  {avaliacao.imc != null ? (
                    <LinhaInfo rotulo="IMC" valor={String(avaliacao.imc)} />
                  ) : null}
                  {avaliacao.meta ? (
                    <LinhaInfo rotulo="Meta" valor={`${avaliacao.meta} kg`} />
                  ) : null}
                  {avaliacao.validade_ate ? (
                    <LinhaInfo
                      rotulo="Validade"
                      valor={`${formatarData(avaliacao.validade_ate)}${
                        avaliacao.validade_status
                          ? ` · ${avaliacao.validade_status}`
                          : ''
                      }`}
                    />
                  ) : null}
                </>
              ) : (
                <Text style={ui.muted}>
                  Nenhuma avaliação registrada ainda. Quando seu instrutor
                  avaliar você, peso, IMC e meta aparecem aqui.
                </Text>
              )}
            </Card>
          </Pressionavel>

          <Pressionavel aoTocar={aoAbrirPagamento}>
            <Card destaque={Boolean(pixPendente)}>
              <View style={styles.cardTopo}>
                <Text style={styles.cardIcone}>◆</Text>
                <Text style={styles.cardTitulo}>Pagamento</Text>
                <Text style={styles.link}>Ver ›</Text>
              </View>
              <LinhaInfo
                rotulo="Plano"
                valor={eu.plano.nome ?? 'Sem plano ativo'}
              />
              {eu.plano.valor_fmt ? (
                <LinhaInfo
                  rotulo="Mensalidade"
                  valor={comReais(eu.plano.valor_fmt)}
                />
              ) : null}
              <LinhaInfo
                rotulo="Situação"
                valor={
                  pixPendente
                    ? 'Pix pendente esperando você'
                    : rotuloStatusPagamento(eu.pagamento.status)
                }
              />
              {eu.aluno.nome_instrutor ? (
                <LinhaInfo rotulo="Instrutor" valor={eu.aluno.nome_instrutor} />
              ) : null}
              {pixPendente ? (
                <Text style={styles.pixAviso}>
                  ◆ Toque para ver o QR Code e pagar sua mensalidade.
                </Text>
              ) : null}
            </Card>
          </Pressionavel>
        </View>
      </Entrada>
    </Tela>
  );
}

const styles = StyleSheet.create({
  hero: { overflow: 'hidden', paddingVertical: spacing.lg },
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
  heroTopo: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  heroTexto: { flex: 1, gap: spacing.xs },
  heroRotulo: {
    color: colors.accent,
    fontSize: 11,
    fontWeight: '900',
    letterSpacing: 1.2,
    textTransform: 'uppercase',
  },
  heroTitulo: { color: colors.text, fontSize: 22, fontWeight: '900' },
  anelValor: { color: colors.text, fontSize: 28, fontWeight: '900' },
  anelRotulo: { color: colors.muted, fontSize: 12, fontWeight: '700' },
  kpis: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  kpiCaixa: { flexBasis: '48%', flexGrow: 1 },
  kpiToque: { flex: 1 },
  kpi: { flex: 1, minHeight: 132 },
  kpiIcone: { color: colors.accent, fontSize: 19 },
  kpiValor: { color: colors.text, fontSize: 29, fontWeight: '900' },
  kpiRotulo: { color: colors.muted, fontSize: 13, lineHeight: 17 },
  kpiDetalhe: { color: colors.mutedFraco, fontSize: 12, fontWeight: '700' },
  atalhos: { flexDirection: 'row', gap: spacing.sm },
  atalhoCaixa: { flex: 1 },
  atalho: { flex: 1, alignItems: 'center', paddingVertical: spacing.md },
  atalhoIcone: { fontSize: 22 },
  atalhoRotulo: { color: colors.text, fontSize: 12, fontWeight: '800' },
  cardTitulo: { color: colors.text, fontSize: 17, fontWeight: '800', flex: 1 },
  cardTopo: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  cardIcone: { color: colors.accent, fontSize: 20, fontWeight: '900' },
  lista: { gap: spacing.sm },
  linhaInfo: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.md,
    paddingVertical: 3,
  },
  linhaRotulo: { color: colors.muted, fontSize: 14 },
  linhaValor: {
    color: colors.text,
    fontSize: 14,
    fontWeight: '800',
    textAlign: 'right',
    flexShrink: 1,
  },
  link: { color: colors.accent, fontWeight: '800' },
  pixAviso: { color: colors.accent, fontWeight: '800', fontSize: 14 },
});
