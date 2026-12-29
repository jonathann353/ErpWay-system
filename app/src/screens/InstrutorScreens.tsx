import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { Image } from 'expo-image';
import * as ImagePicker from 'expo-image-picker';
import * as LocalAuthentication from 'expo-local-authentication';
import * as SecureStore from 'expo-secure-store';
import { api, CHAVE_BIOMETRIA } from '../api/client';
import type {
  AlunoDoInstrutor,
  AulaExperimental,
  CatalogoExercicio,
  ExercicioMontado,
  ExercicioTreino,
  InstrutorInicio,
  Treino,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import {
  Avatar,
  BarraProgresso,
  Botao,
  Card,
  Carregando,
  Chip,
  Dialogo,
  Entrada,
  EstadoErro,
  EstadoVazio,
  GraficoBarras,
  GraficoLinha,
  Pressionavel,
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

// App do instrutor (previa aprovada): inicio com KPIs e grafico,
// alunos dele, agenda experimental e configuracao. Sem documento
// e sem financeiro em nenhuma tela; montar treino e avaliacao
// acontecem aqui, na area do instrutor, sem impersonacao.

function isoData(data: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${data.getFullYear()}-${pad(data.getMonth() + 1)}-${pad(data.getDate())}`;
}
function hojeIso(): string {
  return isoData(new Date());
}
function daquiDias(dias: number): string {
  const data = new Date();
  data.setDate(data.getDate() + dias);
  return isoData(data);
}
function numero(texto: string): number | null {
  const valor = Number(texto.replace(',', '.'));
  return texto.trim() && Number.isFinite(valor) ? valor : null;
}
function semAcento(texto: string): string {
  return texto.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
}

function useInicio() {
  const buscar = useCallback(
    (forcar: boolean) => api.instrutorInicio(forcar),
    [],
  );
  return useDados(buscar);
}

function Kpi({
  rotulo,
  valor,
  detalhe,
}: {
  rotulo: string;
  valor: string;
  detalhe?: string;
}) {
  return (
    <Card style={styles.kpi}>
      <Text style={styles.kpiRotulo}>{rotulo}</Text>
      <Text style={styles.kpiValor}>{valor}</Text>
      {detalhe ? <Text style={styles.kpiDetalhe}>{detalhe}</Text> : null}
    </Card>
  );
}


function IndicadorTendencia({ delta }: { delta: number | undefined }) {
  if (!delta) return null;
  return (
    <Text style={delta > 0 ? styles.tendenciaSobe : styles.tendenciaDesce}>
      {delta > 0 ? '▲' : '▼'}
    </Text>
  );
}

/**
 * KPI agrupado: total em destaque e os subitens menores abaixo,
 * cada um com indicador de aumento/diminuicao (tendencia real
 * de 7 dias calculada no servidor).
 */
function KpiAgrupado({
  rotulo,
  total,
  subitens,
}: {
  rotulo: string;
  total: string;
  subitens: { rotulo: string; valor: number; delta?: number }[];
}) {
  return (
    <Card style={styles.kpi}>
      <Text style={styles.kpiRotulo}>{rotulo}</Text>
      <Text style={styles.kpiValor}>{total}</Text>
      <View style={styles.kpiSubGrade}>
        {subitens.map((sub) => (
          <View key={sub.rotulo} style={styles.kpiSubColuna}>
            <Text style={styles.kpiSub}>
              {sub.rotulo}: {sub.valor}
            </Text>
            <IndicadorTendencia delta={sub.delta} />
          </View>
        ))}
      </View>
      <Text style={styles.kpiNota}>▲▼ vs. 7 dias atrás</Text>
    </Card>
  );
}

/**
 * KPIs em grade de 2 linhas e 2 colunas por pagina, com rolagem
 * lateral (swipe) e pontinhos indicativos abaixo.
 */
function GradeKpis({ paginas }: { paginas: React.ReactNode[][] }) {
  const [largura, setLargura] = useState(0);
  const [pagina, setPagina] = useState(0);
  const rolagem = useRef<React.ElementRef<typeof ScrollView>>(null);
  return (
    <View onLayout={(e) => setLargura(e.nativeEvent.layout.width)}>
      {largura > 0 ? (
        <ScrollView
          ref={rolagem}
          horizontal
          pagingEnabled
          showsHorizontalScrollIndicator={false}
          onMomentumScrollEnd={(e) =>
            setPagina(Math.round(e.nativeEvent.contentOffset.x / largura))}
        >
          {paginas.map((cards, i) => (
            <View key={i} style={[styles.paginaKpi, { width: largura }]}>
              {cards}
            </View>
          ))}
        </ScrollView>
      ) : null}
      {paginas.length > 1 ? (
        <View style={styles.pontinhos}>
          {paginas.map((_, i) => (
            <Pressable
              key={i}
              hitSlop={10}
              accessibilityLabel={`Página ${i + 1} dos KPIs`}
              onPress={() => {
                setPagina(i);
                rolagem.current?.scrollTo({ x: i * largura, animated: true });
              }}
            >
              <View
                style={[
                  styles.pontinho,
                  i === pagina && styles.pontinhoAtivo,
                ]}
              />
            </Pressable>
          ))}
        </View>
      ) : null}
    </View>
  );
}

/** Alunos por status em pizza/rosca, como na tela web. */
function GraficoPizzaStatus({
  labels,
  valores,
}: {
  labels: string[];
  valores: number[];
}) {
  const total = valores.reduce((soma, v) => soma + v, 0);
  const corDe = (rotulo: string) =>
    rotulo.toLowerCase().startsWith('ativ')
      ? colors.success
      : rotulo.toLowerCase().startsWith('inativ')
        ? colors.danger
        : colors.mutedFraco;
  const pontos = 72;
  const raio = 58;
  const centro = 72;
  const fatias: { inicio: number; fim: number; cor: string }[] = [];
  let acumulado = 0;
  labels.forEach((rotulo, i) => {
    const fracao = total > 0 ? (valores[i] ?? 0) / total : 0;
    fatias.push({
      inicio: acumulado,
      fim: acumulado + fracao,
      cor: corDe(rotulo),
    });
    acumulado += fracao;
  });
  return (
    <View style={styles.pizzaLinha}>
      <View style={styles.pizzaCaixa}>
        {Array.from({ length: pontos }, (_, i) => {
          const fracao = i / pontos;
          const angulo = fracao * Math.PI * 2 - Math.PI / 2;
          const fatia = fatias.find(
            (f) => fracao >= f.inicio && fracao < f.fim);
          return (
            <View
              key={i}
              style={[
                styles.pizzaPonto,
                {
                  left: centro + Math.cos(angulo) * raio - 7,
                  top: centro + Math.sin(angulo) * raio - 7,
                  backgroundColor: fatia ? fatia.cor : colors.surfaceAlt,
                },
              ]}
            />
          );
        })}
        <View style={styles.pizzaCentro}>
          <Text style={styles.pizzaTotal}>{total}</Text>
          <Text style={styles.pizzaRotulo}>ALUNOS</Text>
        </View>
      </View>
      <View style={styles.pizzaLegenda}>
        {labels.map((rotulo, i) => (
          <View key={rotulo} style={styles.pizzaLegendaLinha}>
            <View
              style={[
                styles.pizzaLegendaCor,
                { backgroundColor: corDe(rotulo) },
              ]}
            />
            <Text style={styles.pizzaLegendaTexto}>{rotulo}</Text>
            <Text style={styles.pizzaLegendaValor}>{valores[i] ?? 0}</Text>
          </View>
        ))}
      </View>
    </View>
  );
}

function LinhaExercicioInstrutor({ ex }: { ex: ExercicioTreino }) {
  return (
    <View style={styles.exercicioLinha}>
      {ex.gif_url ? (
        <Image source={{ uri: ex.gif_url }} style={styles.gifMini}
          contentFit="cover" cachePolicy="memory-disk" transition={150} />
      ) : (
        <View style={[styles.gifMini, styles.gifVazio]}>
          <Text style={styles.gifVazioTexto}>W</Text>
        </View>
      )}
      <View style={styles.linhaTexto}>
        <Text style={styles.exercicioNome} numberOfLines={2}>
          {ex.nome_exercicio}
        </Text>
        <Text style={ui.muted}>
          {ex.serie ?? '—'} séries · {ex.repeticoes ?? '—'} reps
          {ex.carga ? ` · ${ex.carga} kg` : ''}
          {ex.intervalo ? ` · descanso ${ex.intervalo}` : ''}
        </Text>
        {ex.concluido ? (
          <Text style={styles.concluido}>✓ Concluído</Text>
        ) : null}
      </View>
    </View>
  );
}

/**
 * Card do treino do aluno: so o primeiro exercicio; "Ver todos"
 * abre outra tela com todos os exercicios e os filtros.
 */
function CartaoTreinoAluno({
  treino,
  aoVerTodos,
}: {
  treino: Treino;
  aoVerTodos: () => void;
}) {
  const total = treino.exercicios.length;
  const feitos = treino.exercicios.filter((e) => e.concluido).length;
  const primeiro = treino.exercicios[0];
  return (
    <Card>
      <View style={styles.linhaItem}>
        <Text style={styles.cardTitulo}>{treino.tipo_treino}</Text>
        <Selo texto={`${feitos}/${total} feitos`}
          tom={total > 0 && feitos === total ? 'verde' : 'amarelo'} />
      </View>
      <Text style={ui.muted}>
        {formatarData(treino.data_inicio)} até {formatarData(treino.data_final)}
        {treino.validade_status ? ` · ${treino.validade_status}` : ''}
      </Text>
      {total > 0 ? (
        <BarraProgresso percentual={Math.round((100 * feitos) / total)} />
      ) : null}
      {primeiro ? <LinhaExercicioInstrutor ex={primeiro} /> : (
        <Text style={ui.muted}>Treino sem exercícios lançados.</Text>
      )}
      {total > 1 ? (
        <Botao
          texto={`Ver todos os ${total} exercícios`}
          variante="secundario"
          aoTocar={aoVerTodos}
        />
      ) : null}
    </Card>
  );
}

function LinhaAluno({
  aluno,
  aoTocar,
}: {
  aluno: AlunoDoInstrutor;
  aoTocar: () => void;
}) {
  const ativo = aluno.status.toLowerCase().startsWith('ativ');
  return (
    <Pressionavel aoTocar={aoTocar} rotulo={`Abrir ${aluno.nome}`}>
      <Card style={styles.linhaAluno}>
        <Avatar nome={aluno.nome} tamanho={52} fotoUrl={aluno.foto_url} />
        <View style={styles.linhaTexto}>
          <Text style={styles.linhaNome} numberOfLines={1}>
            {aluno.nome}
          </Text>
          <Text style={ui.muted} numberOfLines={2}>
            {aluno.treino_validade || 'Sem treino · montar treino'}
          </Text>
        </View>
        <Selo texto={aluno.status || 'Sem status'} tom={ativo ? 'verde' : 'neutro'} />
        <Text style={styles.seta}>›</Text>
      </Card>
    </Pressionavel>
  );
}

export function InstrutorInicioScreen({
  aoAbrirAluno,
  aoAbrirAlunos,
  aoAbrirAgenda,
}: {
  aoAbrirAluno: (codAluno: number) => void;
  aoAbrirAlunos: () => void;
  aoAbrirAgenda: () => void;
}) {
  const { dados, carregando, atualizando, erro, recarregar } = useInicio();
  if (carregando) return <Carregando texto="Carregando seus alunos…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Início">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }
  const pendentes = Number(dados.pendencias_treino.pendentes ?? 0);
  const proximas = dados.agenda.filter((a) => a.status_key === 'agendada');
  const primeiroNome = dados.instrutor.nome.split(' ')[0] ?? dados.instrutor.nome;
  return (
    <Tela
      titulo={`Olá, ${primeiroNome}`}
      subtitulo="Seus alunos, treinos e agenda num lugar só"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Entrada>
        <Card destaque style={styles.hero}>
          <Text style={styles.heroRotulo}>Hoje na sua agenda</Text>
          <Text style={styles.heroTitulo}>
            {proximas.length > 0
              ? `${proximas.length} aula(s) experimental(is) agendada(s)`
              : 'Nenhuma aula experimental agendada'}
          </Text>
          <Text style={styles.heroTexto}>
            {pendentes > 0
              ? `${pendentes} aluno(s) aguardando treino ou renovação.`
              : 'Treinos dos seus alunos em dia ✓'}
          </Text>
          <View style={styles.heroAcoes}>
            <View style={styles.heroAcao}>
              <Botao texto="Ver agenda" variante="escuro" aoTocar={aoAbrirAgenda} />
            </View>
            <View style={styles.heroAcao}>
              <Botao texto="Meus alunos" variante="secundario" aoTocar={aoAbrirAlunos} />
            </View>
          </View>
        </Card>
      </Entrada>

      <GradeKpis
        paginas={[
          [
            <Kpi key="ativos" rotulo="Alunos ativos" valor={String(dados.kpis.alunos_ativos)}
              detalhe={`${dados.kpis.alunos_total} no total`} />,
            <Kpi key="montados" rotulo="Treinos montados" valor={String(dados.kpis.treinos_total)}
              detalhe={pendentes > 0 ? `${pendentes} pendente(s)` : 'em dia'} />,
            <Kpi key="aval-mes" rotulo="Avaliações no mês" valor={String(dados.kpis.avaliacoes_mes)}
              detalhe={`${dados.kpis.avaliacoes_total} no total`} />,
            <Kpi key="aulas" rotulo="Aulas experimentais" valor={String(proximas.length)}
              detalhe="agendadas" />,
          ],
          [
            <KpiAgrupado key="treinos-validade" rotulo="Treinos vencendo/vencidos"
              total={String(
                dados.kpi_validade.treinos.vencendo
                + dados.kpi_validade.treinos.vencido)}
              subitens={[
                { rotulo: 'vencendo', valor: dados.kpi_validade.treinos.vencendo,
                  delta: dados.kpi_validade.treinos.tendencia_7d?.vencendo },
                { rotulo: 'vencidos', valor: dados.kpi_validade.treinos.vencido,
                  delta: dados.kpi_validade.treinos.tendencia_7d?.vencido },
              ]} />,
            <KpiAgrupado key="avaliacoes-validade" rotulo="Avaliações vencendo/vencidas"
              total={String(
                dados.kpi_validade.avaliacoes.vencendo
                + dados.kpi_validade.avaliacoes.vencido)}
              subitens={[
                { rotulo: 'vencendo', valor: dados.kpi_validade.avaliacoes.vencendo,
                  delta: dados.kpi_validade.avaliacoes.tendencia_7d?.vencendo },
                { rotulo: 'vencidas', valor: dados.kpi_validade.avaliacoes.vencido,
                  delta: dados.kpi_validade.avaliacoes.tendencia_7d?.vencido },
              ]} />,
            <KpiAgrupado key="conferencia" rotulo="Cadastros aguardando conferência"
              total={dados.kpi_conferencia.disponivel
                ? String(dados.kpi_conferencia.total) : '—'}
              subitens={dados.kpi_conferencia.disponivel ? [
                { rotulo: 'aguardando OK',
                  valor: dados.kpi_conferencia.aguardando_ok,
                  delta: dados.kpi_conferencia.tendencia_7d?.aguardando_ok },
                { rotulo: 'divergências',
                  valor: dados.kpi_conferencia.divergencia,
                  delta: dados.kpi_conferencia.tendencia_7d?.divergencia },
                { rotulo: 'pendentes',
                  valor: dados.kpi_conferencia.pendente,
                  delta: dados.kpi_conferencia.tendencia_7d?.pendente },
              ] : []} />,
            <Kpi key="evolucao" rotulo="Alunos com evolução"
              valor={String(dados.kpi_validade.evolucao.alunos_com_historico)}
              detalhe={dados.kpi_validade.evolucao.variacao_peso_media !== null
                ? `variação média ${String(dados.kpi_validade.evolucao.variacao_peso_media).replace('.', ',')} kg`
                : '2+ avaliações'} />,
          ],
        ]}
      />

      <Secao titulo="Meus alunos por status" />
      <Card>
        <Text style={ui.muted}>Distribuição da sua carteira.</Text>
        <GraficoPizzaStatus
          labels={dados.alunos_status.labels}
          valores={dados.alunos_status.valores}
        />
      </Card>

      <Secao titulo="Treinos montados na semana" />
      <Card>
        <GraficoBarras
          labels={dados.treinos_semana.labels}
          valores={dados.treinos_semana.valores}
        />
      </Card>

      <Secao titulo="Meus alunos" acao="Ver todos" aoTocarAcao={aoAbrirAlunos} />
      {dados.alunos.length === 0 ? (
        <EstadoVazio icone="👥" titulo="Nenhum aluno vinculado"
          texto="Quando a academia vincular alunos a você, eles aparecem aqui." />
      ) : (
        <View style={styles.lista}>
          {dados.alunos.slice(0, 5).map((aluno, i) => (
            <Entrada key={aluno.cod_aluno} atraso={Math.min(i, 6) * 45}>
              <LinhaAluno aluno={aluno} aoTocar={() => aoAbrirAluno(aluno.cod_aluno)} />
            </Entrada>
          ))}
        </View>
      )}
    </Tela>
  );
}

export function InstrutorAlunosScreen({
  aoAbrirAluno,
}: {
  aoAbrirAluno: (codAluno: number) => void;
}) {
  const { dados, carregando, atualizando, erro, recarregar } = useInicio();
  const [busca, setBusca] = useState('');
  const [filtro, setFiltro] = useState<'todos' | 'ativos' | 'pendentes'>('todos');
  const visiveis = useMemo(() => {
    const termo = semAcento(busca.trim());
    return (dados?.alunos ?? []).filter((aluno) => {
      if (filtro === 'ativos' && !aluno.status.toLowerCase().startsWith('ativ')) return false;
      if (filtro === 'pendentes' && !/sem treino|vencid|renovar|definir/i.test(aluno.treino_validade)) return false;
      return !termo || semAcento(aluno.nome).includes(termo);
    });
  }, [dados, busca, filtro]);
  if (carregando) return <Carregando texto="Carregando seus alunos…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Meus alunos">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }
  return (
    <Tela
      titulo="Meus alunos"
      subtitulo={`${dados.kpis.alunos_ativos} ativo(s) de ${dados.kpis.alunos_total}`}
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Campo rotulo="" valor={busca} aoMudar={setBusca}
        placeholder="Buscar aluno pelo nome…" />
      <View style={styles.chips}>
        <Chip texto="Todos" ativo={filtro === 'todos'} aoTocar={() => setFiltro('todos')} />
        <Chip texto="Ativos" ativo={filtro === 'ativos'} aoTocar={() => setFiltro('ativos')} />
        <Chip texto="Treino pendente" ativo={filtro === 'pendentes'}
          aoTocar={() => setFiltro('pendentes')} />
      </View>
      {visiveis.length === 0 ? (
        <EstadoVazio icone="👥" titulo="Nenhum aluno encontrado"
          texto="Ajuste a busca ou o filtro para ver seus alunos." />
      ) : (
        <View style={styles.lista}>
          {visiveis.map((aluno, i) => (
            <Entrada key={aluno.cod_aluno} atraso={Math.min(i, 7) * 40}>
              <LinhaAluno aluno={aluno} aoTocar={() => aoAbrirAluno(aluno.cod_aluno)} />
            </Entrada>
          ))}
        </View>
      )}
    </Tela>
  );
}

function Campo({
  rotulo,
  valor,
  aoMudar,
  placeholder,
  erro,
  teclado,
  editavel = true,
  multilinha = false,
}: {
  rotulo: string;
  valor: string;
  aoMudar: (v: string) => void;
  placeholder?: string;
  erro?: string;
  teclado?: 'default' | 'numeric' | 'email-address' | 'phone-pad';
  editavel?: boolean;
  multilinha?: boolean;
}) {
  return (
    <View style={styles.campo}>
      {rotulo ? (
        <Text style={[styles.campoRotulo, erro ? styles.campoErroTexto : null]}>
          {rotulo}
        </Text>
      ) : null}
      <TextInput
        style={[
          styles.campoEntrada,
          erro ? styles.campoErroBorda : null,
          !editavel ? styles.campoTravado : null,
          multilinha ? styles.campoMultilinha : null,
        ]}
        value={valor}
        onChangeText={aoMudar}
        placeholder={placeholder}
        placeholderTextColor={colors.mutedFraco}
        keyboardType={teclado ?? 'default'}
        editable={editavel}
        multiline={multilinha}
        autoCapitalize="none"
      />
      {erro ? <Text style={styles.campoErroTexto}>{erro}</Text> : null}
    </View>
  );
}

const DIAS = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado'];

function MontarTreino({
  codAluno,
  aoConcluir,
}: {
  codAluno: number;
  aoConcluir: (mensagem: string) => void;
}) {
  const buscarCatalogo = useCallback(
    (forcar: boolean) => api.catalogo(forcar), []);
  const catalogo = useDados(buscarCatalogo);
  const [tipo, setTipo] = useState('');
  const [dia, setDia] = useState('Segunda');
  const [inicio, setInicio] = useState(hojeIso());
  const [validade, setValidade] = useState(daquiDias(30));
  const [objetivo, setObjetivo] = useState('');
  const [busca, setBusca] = useState('');
  const [grupo, setGrupo] = useState<string | null>(null);
  const [manual, setManual] = useState('');
  const [itens, setItens] = useState<ExercicioMontado[]>([]);
  const [erros, setErros] = useState<Record<string, string>>({});
  const [salvando, setSalvando] = useState(false);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);

  const grupos = useMemo(
    () => Array.from(new Set((catalogo.dados ?? []).map((e) => e.grupo).filter(Boolean))).sort(),
    [catalogo.dados],
  );
  const filtrados = useMemo(() => {
    const termo = semAcento(busca.trim());
    return (catalogo.dados ?? []).filter((e) => {
      const alvo = semAcento(`${e.nome} ${e.grupo} ${e.equipamento ?? ''}`);
      return (!grupo || e.grupo === grupo) && (!termo || alvo.includes(termo));
    }).slice(0, 24);
  }, [catalogo.dados, busca, grupo]);

  function adicionar(nome: string) {
    if (!nome.trim()) return;
    setItens((atuais) => [...atuais, {
      nome_exercicio: nome.trim(), serie: 3, repeticoes: 12,
      intervalo: '60s', carga: null,
    }]);
    setErros((e) => ({ ...e, exercicios: '' }));
  }
  function mudarItem(indice: number, campo: keyof ExercicioMontado, valor: string) {
    setItens((atuais) => atuais.map((item, i) => {
      if (i !== indice) return item;
      if (campo === 'serie' || campo === 'repeticoes') {
        return { ...item, [campo]: Math.max(1, Number(valor) || 1) };
      }
      if (campo === 'carga') return { ...item, carga: numero(valor) };
      return { ...item, [campo]: valor };
    }));
  }

  async function salvar() {
    const novos: Record<string, string> = {};
    if (!tipo.trim()) novos.tipo = 'Informe o tipo do treino.';
    if (!/^\d{4}-\d{2}-\d{2}$/.test(inicio)) novos.inicio = 'Data no formato AAAA-MM-DD.';
    if (!/^\d{4}-\d{2}-\d{2}$/.test(validade) || validade < inicio) {
      novos.validade = 'Validade depois do início (AAAA-MM-DD).';
    }
    if (itens.length === 0) novos.exercicios = 'Adicione ao menos um exercício.';
    setErros(novos);
    if (Object.keys(novos).length > 0) return;
    setSalvando(true);
    try {
      const resposta = await api.montarTreino(codAluno, {
        tipo_treino: tipo.trim(), dia_semana: dia,
        data_inicio: inicio, data_final: validade,
        objetivo: objetivo.trim(), exercicios: itens,
      });
      aoConcluir(resposta.mensagem);
    } catch (e) {
      setDialogo({
        titulo: 'Não foi possível montar',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠', somenteOk: true, textoConfirmar: 'Entendi',
      });
    } finally {
      setSalvando(false);
    }
  }

  return (
    <Card>
      <Text style={styles.cardTitulo}>Montar treino</Text>
      <Campo rotulo="Tipo de treino *" valor={tipo} aoMudar={setTipo}
        placeholder="Ex.: Costas e bíceps" erro={erros.tipo} />
      <Text style={styles.campoRotulo}>Dia da semana</Text>
      <View style={styles.chips}>
        {DIAS.map((d) => (
          <Chip key={d} texto={d} ativo={dia === d} aoTocar={() => setDia(d)} />
        ))}
      </View>
      <View style={styles.duasColunas}>
        <View style={styles.coluna}>
          <Campo rotulo="Início *" valor={inicio} aoMudar={setInicio} erro={erros.inicio} />
        </View>
        <View style={styles.coluna}>
          <Campo rotulo="Validade *" valor={validade} aoMudar={setValidade} erro={erros.validade} />
        </View>
      </View>
      <Campo rotulo="Objetivo" valor={objetivo} aoMudar={setObjetivo}
        placeholder="Ex.: definição" />

      <Secao titulo="Exercícios do catálogo" />
      <Campo rotulo="" valor={busca} aoMudar={setBusca}
        placeholder="Buscar exercício, grupo ou equipamento…" />
      <ScrollView horizontal showsHorizontalScrollIndicator={false}
        contentContainerStyle={styles.chips}>
        <Chip texto="Todos" ativo={grupo === null} aoTocar={() => setGrupo(null)} />
        {grupos.map((g) => (
          <Chip key={g} texto={g} ativo={grupo === g}
            aoTocar={() => setGrupo(grupo === g ? null : g)} />
        ))}
      </ScrollView>
      {catalogo.carregando ? (
        <Text style={ui.muted}>Carregando catálogo com GIFs…</Text>
      ) : filtrados.length === 0 ? (
        <Text style={ui.muted}>
          Catálogo indisponível ou sem resultado: digite o exercício abaixo.
        </Text>
      ) : (
        <View style={styles.gradeCatalogo}>
          {filtrados.map((ex: CatalogoExercicio) => (
            <Pressionavel key={ex.slug} style={styles.celulaCatalogo}
              aoTocar={() => adicionar(ex.nome)} rotulo={`Adicionar ${ex.nome}`}>
              <View style={styles.cartaoCatalogo}>
                {ex.gif_url ? (
                  <Image source={{ uri: ex.gif_url }} style={styles.gifCatalogo}
                    contentFit="cover" cachePolicy="memory-disk" transition={150} />
                ) : (
                  <View style={[styles.gifCatalogo, styles.gifVazio]}>
                    <Text style={styles.gifVazioTexto}>W</Text>
                  </View>
                )}
                <Text style={styles.nomeCatalogo} numberOfLines={2}>{ex.nome}</Text>
                <Text style={styles.metaCatalogo} numberOfLines={1}>
                  {ex.grupo}{ex.equipamento ? ` · ${ex.equipamento}` : ''}
                </Text>
                <Text style={styles.adicionar}>+ Adicionar</Text>
              </View>
            </Pressionavel>
          ))}
        </View>
      )}
      <View style={styles.linhaManual}>
        <View style={styles.coluna}>
          <Campo rotulo="Ou digite o exercício" valor={manual} aoMudar={setManual}
            placeholder="Nome do exercício" />
        </View>
        <Botao texto="Adicionar" variante="secundario"
          aoTocar={() => { adicionar(manual); setManual(''); }} />
      </View>

      {erros.exercicios ? (
        <Text style={styles.campoErroTexto}>{erros.exercicios}</Text>
      ) : null}
      {itens.map((item, i) => (
        <View key={`${item.nome_exercicio}-${i}`} style={styles.itemMontado}>
          <View style={styles.linhaItem}>
            <Text style={styles.itemNome} numberOfLines={2}>
              {i + 1}. {item.nome_exercicio}
            </Text>
            <Pressable hitSlop={10} accessibilityLabel="Remover exercício"
              onPress={() => setItens((a) => a.filter((_, j) => j !== i))}>
              <Text style={styles.remover}>✕</Text>
            </Pressable>
          </View>
          <View style={styles.tresColunas}>
            <View style={styles.coluna}>
              <Campo rotulo="Séries" valor={String(item.serie)} teclado="numeric"
                aoMudar={(v) => mudarItem(i, 'serie', v)} />
            </View>
            <View style={styles.coluna}>
              <Campo rotulo="Reps" valor={String(item.repeticoes)} teclado="numeric"
                aoMudar={(v) => mudarItem(i, 'repeticoes', v)} />
            </View>
            <View style={styles.coluna}>
              <Campo rotulo="Carga (kg)" valor={item.carga === null ? '' : String(item.carga)}
                teclado="numeric" aoMudar={(v) => mudarItem(i, 'carga', v)} />
            </View>
            <View style={styles.coluna}>
              <Campo rotulo="Intervalo" valor={item.intervalo}
                aoMudar={(v) => mudarItem(i, 'intervalo', v)} />
            </View>
          </View>
        </View>
      ))}
      <Botao texto={`Salvar treino (${itens.length} exercício(s))`}
        aoTocar={() => void salvar()} carregando={salvando} />
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </Card>
  );
}

function NovaAvaliacao({
  aluno,
  aoConcluir,
}: {
  aluno: AlunoDoInstrutor;
  aoConcluir: (mensagem: string) => void;
}) {
  const base = aluno.avaliacao_base;
  const [peso, setPeso] = useState('');
  const [altura, setAltura] = useState(
    base?.altura !== null && base?.altura !== undefined ? String(base.altura) : '');
  const [meta, setMeta] = useState(
    base?.meta !== null && base?.meta !== undefined ? String(base.meta) : '');
  const [observacoes, setObservacoes] = useState(base?.observacoes ?? '');
  const [data, setData] = useState(hojeIso());
  const [validade, setValidade] = useState(daquiDias(30));
  const [erros, setErros] = useState<Record<string, string>>({});
  const [salvando, setSalvando] = useState(false);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const alturaFixa = base?.altura !== null && base?.altura !== undefined;
  const pesoNum = numero(peso);
  const alturaNum = numero(altura);
  const imc = pesoNum && alturaNum
    ? (pesoNum / (alturaNum * alturaNum)).toFixed(2).replace('.', ',')
    : null;

  async function salvar() {
    const novos: Record<string, string> = {};
    if (!pesoNum) novos.peso = 'Informe o peso.';
    if (!alturaNum) novos.altura = 'Informe a altura.';
    if (!/^\d{4}-\d{2}-\d{2}$/.test(data)) novos.data = 'Data no formato AAAA-MM-DD.';
    if (!/^\d{4}-\d{2}-\d{2}$/.test(validade) || validade <= data) {
      novos.validade = 'Validade depois da avaliação.';
    }
    setErros(novos);
    if (Object.keys(novos).length > 0 || !pesoNum) return;
    setSalvando(true);
    try {
      const resposta = await api.salvarAvaliacao(aluno.cod_aluno, {
        data_avaliacao: data, peso: pesoNum, altura: alturaNum,
        meta: numero(meta), observacoes: observacoes.trim(),
        validade_ate: validade,
      });
      aoConcluir(resposta.mensagem);
    } catch (e) {
      setDialogo({
        titulo: 'Não foi possível salvar',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠', somenteOk: true, textoConfirmar: 'Entendi',
      });
    } finally {
      setSalvando(false);
    }
  }

  return (
    <Card>
      <Text style={styles.cardTitulo}>Nova avaliação física</Text>
      <View style={styles.duasColunas}>
        <View style={styles.coluna}>
          <Campo rotulo="Peso (kg) *" valor={peso} aoMudar={setPeso}
            teclado="numeric" erro={erros.peso} placeholder="Ex.: 81,5" />
        </View>
        <View style={styles.coluna}>
          <Campo rotulo="Altura (m) *" valor={altura} aoMudar={setAltura}
            teclado="numeric" erro={erros.altura} editavel={!alturaFixa}
            placeholder="Ex.: 1,80" />
        </View>
      </View>
      {alturaFixa ? (
        <Text style={ui.muted}>Altura fixa da primeira avaliação.</Text>
      ) : null}
      {imc ? <Selo texto={`IMC calculado: ${imc}`} tom="amarelo" /> : null}
      <Campo rotulo="Meta (kg)" valor={meta} aoMudar={setMeta} teclado="numeric"
        placeholder="Preenchida da primeira avaliação, editável" />
      <Campo rotulo="Observações" valor={observacoes} aoMudar={setObservacoes}
        multilinha placeholder="Preenchidas da primeira avaliação, editáveis" />
      <View style={styles.duasColunas}>
        <View style={styles.coluna}>
          <Campo rotulo="Data *" valor={data} aoMudar={setData} erro={erros.data} />
        </View>
        <View style={styles.coluna}>
          <Campo rotulo="Validade *" valor={validade} aoMudar={setValidade}
            erro={erros.validade} />
        </View>
      </View>
      <Botao texto="Salvar avaliação" aoTocar={() => void salvar()}
        carregando={salvando} />
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </Card>
  );
}

export function InstrutorAlunoScreen({
  codAluno,
  aoVoltar,
}: {
  codAluno: number;
  aoVoltar: () => void;
}) {
  const buscar = useCallback(
    (forcar: boolean) => api.alunoDoInstrutor(codAluno, forcar),
    [codAluno],
  );
  const { dados, carregando, atualizando, erro, recarregar } = useDados(buscar);
  const [aba, setAba] = useState<'treinos' | 'montar' | 'avaliacao'>('treinos');
  const [email, setEmail] = useState<string | null>(null);
  const [telefone, setTelefone] = useState<string | null>(null);
  const [salvandoContato, setSalvandoContato] = useState(false);
  // Outras telas dentro da ficha: todos os treinos e todos os
  // exercicios de um treino (com filtros), sem expandir card.
  const [telaInterna, setTelaInterna] = useState<
    | { tipo: 'ficha' }
    | { tipo: 'treinos' }
    | { tipo: 'exercicios'; codTreino: number; voltarPara: 'ficha' | 'treinos' }
  >({ tipo: 'ficha' });
  const [buscaExercicio, setBuscaExercicio] = useState('');
  const [filtroExercicio, setFiltroExercicio] =
    useState<'todos' | 'pendentes' | 'concluidos'>('todos');
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);

  if (carregando) return <Carregando texto="Carregando a ficha do aluno…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Aluno">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
        <Botao texto="Voltar" variante="secundario" aoTocar={aoVoltar} />
      </Tela>
    );
  }
  const aluno = dados.aluno;
  const emailAtual = email ?? aluno.email ?? '';
  const telefoneAtual = telefone ?? aluno.telefone ?? '';
  const avaliacoes = dados.avaliacoes.avaliacoes ?? [];
  const cronologicas = avaliacoes.slice().reverse();
  const ultima = avaliacoes[0] ?? null;
  const primeira = cronologicas[0] ?? null;
  const pesoAtual = ultima?.peso !== null && ultima?.peso !== undefined
    ? Number(ultima.peso) : null;
  const pesoInicial = primeira?.peso !== null
    && primeira?.peso !== undefined ? Number(primeira.peso) : null;
  const metaAtual = ultima?.meta !== null && ultima?.meta !== undefined
    ? Number(ultima.meta) : null;
  const variacao = pesoAtual !== null && pesoInicial !== null
    && avaliacoes.length > 1 ? pesoAtual - pesoInicial : null;
  const faltaMeta = pesoAtual !== null && metaAtual !== null
    ? pesoAtual - metaAtual : null;
  const fmtKg = (v: number | null) => (v === null
    ? '—' : `${v.toFixed(1).replace('.', ',')} kg`);

  function sucesso(mensagem: string) {
    setDialogo({
      titulo: 'Pronto ✓', mensagem, icone: '✓',
      somenteOk: true, textoConfirmar: 'Fechar',
      aoConfirmar: () => { setDialogo(null); void recarregar(true); },
    });
  }

  async function salvarContato() {
    setSalvandoContato(true);
    try {
      const resposta = await api.contatoAluno(
        codAluno, emailAtual.trim(), telefoneAtual.trim());
      sucesso(resposta.mensagem);
    } catch (e) {
      setDialogo({
        titulo: 'Não foi possível salvar',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠', somenteOk: true, textoConfirmar: 'Entendi',
      });
    } finally {
      setSalvandoContato(false);
    }
  }

  const treinosOrdenados = dados.treinos.slice().sort((a, b) => {
    const da = a.data_inicio ?? '';
    const db = b.data_inicio ?? '';
    return db.localeCompare(da) || b.cod_treino - a.cod_treino;
  });
  function abrirExercicios(codTreino: number, voltarPara: 'ficha' | 'treinos') {
    setBuscaExercicio('');
    setFiltroExercicio('todos');
    setTelaInterna({ tipo: 'exercicios', codTreino, voltarPara });
  }

  if (telaInterna.tipo === 'exercicios') {
    const treino = treinosOrdenados.find(
      (t) => t.cod_treino === telaInterna.codTreino);
    const voltar = () => setTelaInterna(
      telaInterna.voltarPara === 'treinos'
        ? { tipo: 'treinos' } : { tipo: 'ficha' });
    if (!treino) {
      return (
        <Tela titulo="Exercícios do treino">
          <EstadoVazio icone="🏋" titulo="Treino não encontrado"
            texto="Este treino não está mais na ficha do aluno." />
          <Botao texto="Voltar" variante="secundario" aoTocar={voltar} />
        </Tela>
      );
    }
    const termo = semAcento(buscaExercicio.trim());
    const visiveis = treino.exercicios.filter((ex) => {
      if (filtroExercicio === 'pendentes' && ex.concluido) return false;
      if (filtroExercicio === 'concluidos' && !ex.concluido) return false;
      return !termo || semAcento(ex.nome_exercicio).includes(termo);
    });
    const pendentesEx = treino.exercicios.filter((e) => !e.concluido).length;
    const concluidosEx = treino.exercicios.length - pendentesEx;
    return (
      <Tela
        titulo={treino.tipo_treino}
        subtitulo={`Exercícios do treino de ${aluno.nome}`}
        direita={(
          <Pressable onPress={voltar} hitSlop={12} accessibilityLabel="Voltar">
            <Text style={styles.voltar}>‹</Text>
          </Pressable>
        )}
      >
        <Campo rotulo="" valor={buscaExercicio} aoMudar={setBuscaExercicio}
          placeholder="Buscar exercício deste treino…" />
        <View style={styles.chips}>
          <Chip texto={`Todos (${treino.exercicios.length})`}
            ativo={filtroExercicio === 'todos'}
            aoTocar={() => setFiltroExercicio('todos')} />
          <Chip texto={`Pendentes (${pendentesEx})`}
            ativo={filtroExercicio === 'pendentes'}
            aoTocar={() => setFiltroExercicio('pendentes')} />
          <Chip texto={`Concluídos (${concluidosEx})`}
            ativo={filtroExercicio === 'concluidos'}
            aoTocar={() => setFiltroExercicio('concluidos')} />
        </View>
        {visiveis.length === 0 ? (
          <EstadoVazio icone="🏋" titulo="Nenhum exercício encontrado"
            texto="Ajuste a busca ou o filtro deste treino." />
        ) : (
          <Card>
            {visiveis.map((ex) => (
              <LinhaExercicioInstrutor key={ex.cod_exercicio} ex={ex} />
            ))}
          </Card>
        )}
        <Botao texto="Voltar" variante="secundario" aoTocar={voltar} />
      </Tela>
    );
  }

  if (telaInterna.tipo === 'treinos') {
    return (
      <Tela
        titulo="Todos os treinos"
        subtitulo={`Treinos de ${aluno.nome}, do mais recente ao mais antigo`}
        direita={(
          <Pressable onPress={() => setTelaInterna({ tipo: 'ficha' })}
            hitSlop={12} accessibilityLabel="Voltar">
            <Text style={styles.voltar}>‹</Text>
          </Pressable>
        )}
      >
        {treinosOrdenados.length === 0 ? (
          <EstadoVazio icone="🏋" titulo="Sem treino montado"
            texto="Este aluno ainda não tem treinos." />
        ) : (
          treinosOrdenados.map((treino) => (
            <CartaoTreinoAluno
              key={treino.cod_treino}
              treino={treino}
              aoVerTodos={() => abrirExercicios(treino.cod_treino, 'treinos')}
            />
          ))
        )}
        <Botao texto="Voltar" variante="secundario"
          aoTocar={() => setTelaInterna({ tipo: 'ficha' })} />
      </Tela>
    );
  }

  return (
    <Tela
      titulo={aluno.nome}
      subtitulo={aluno.treino_validade || 'Aluno vinculado a você'}
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
      direita={(
        <Pressable onPress={aoVoltar} hitSlop={12} accessibilityLabel="Voltar">
          <Text style={styles.voltar}>‹</Text>
        </Pressable>
      )}
    >
      <Card style={styles.fichaTopo}>
        <Avatar nome={aluno.nome} tamanho={64} fotoUrl={aluno.foto_url} />
        <View style={styles.linhaTexto}>
          <Text style={styles.linhaNome}>{aluno.nome}</Text>
          {aluno.objetivo ? <Text style={ui.muted}>Objetivo: {aluno.objetivo}</Text> : null}
          <Selo texto={aluno.status || 'Sem status'}
            tom={aluno.status.toLowerCase().startsWith('ativ') ? 'verde' : 'neutro'} />
        </View>
      </Card>

      <Card>
        <Text style={styles.cardTitulo}>Contato do aluno</Text>
        <Campo rotulo="E-mail" valor={emailAtual} aoMudar={setEmail}
          teclado="email-address" />
        <Campo rotulo="Telefone" valor={telefoneAtual} aoMudar={setTelefone}
          teclado="phone-pad" />
        <Botao texto="Salvar contato" variante="secundario"
          aoTocar={() => void salvarContato()} carregando={salvandoContato} />
      </Card>

      <View style={styles.chips}>
        <Chip texto="Treinos" ativo={aba === 'treinos'} aoTocar={() => setAba('treinos')} />
        <Chip texto="Montar treino" ativo={aba === 'montar'} aoTocar={() => setAba('montar')} />
        <Chip texto="Avaliação" ativo={aba === 'avaliacao'} aoTocar={() => setAba('avaliacao')} />
      </View>

      {aba === 'montar' ? (
        <MontarTreino codAluno={codAluno} aoConcluir={sucesso} />
      ) : aba === 'avaliacao' ? (
        <>
          <NovaAvaliacao aluno={aluno} aoConcluir={sucesso} />
          <Secao titulo="Evolução do peso" />
          <Card>
            {avaliacoes.length > 0 ? (
              <GraficoLinha
                labels={avaliacoes.slice().reverse().map(
                  (a) => formatarData(a.data_avaliacao).slice(0, 5))}
                valores={avaliacoes.slice().reverse().map(
                  (a) => (a.peso === null || a.peso === undefined
                    ? null : Number(a.peso)))}
                unidade=" kg" area
              />
            ) : (
              <Text style={ui.muted}>Ainda sem avaliações registradas.</Text>
            )}
          </Card>
          {avaliacoes.map((a, i) => (
            <Card key={`${a.data_avaliacao}-${i}`}>
              <Text style={styles.cardTitulo}>
                {formatarData(a.data_avaliacao)} · {a.peso ?? '—'} kg
              </Text>
              <Text style={ui.muted}>
                IMC {a.imc ?? '—'}
                {a.meta ? ` · meta ${a.meta} kg` : ''}
                {a.validade_ate ? ` · válida até ${formatarData(a.validade_ate)}` : ''}
              </Text>
              {a.observacoes ? <Text style={ui.muted}>{a.observacoes}</Text> : null}
            </Card>
          ))}
        </>
      ) : treinosOrdenados.length === 0 ? (
        <EstadoVazio icone="🏋" titulo="Sem treino montado"
          texto="Toque em Montar treino para montar o primeiro treino deste aluno." />
      ) : (
        <>
          {treinosOrdenados.slice(0, 3).map((treino) => (
            <CartaoTreinoAluno
              key={treino.cod_treino}
              treino={treino}
              aoVerTodos={() => abrirExercicios(treino.cod_treino, 'ficha')}
            />
          ))}
          {treinosOrdenados.length > 3 ? (
            <Botao
              texto={`Ver todos os ${treinosOrdenados.length} treinos`}
              variante="secundario"
              aoTocar={() => setTelaInterna({ tipo: 'treinos' })}
            />
          ) : null}
        </>
      )}

      {aba === 'treinos' ? (
        <>
          <Secao titulo="Evolução do aluno" />
          {avaliacoes.length === 0 ? (
            <EstadoVazio icone="📈" titulo="Sem avaliações ainda"
              texto="Registre a primeira avaliação na aba Avaliação para acompanhar a evolução e a meta." />
          ) : (
            <>
              <View style={styles.gradeKpi}>
                <Kpi rotulo="Peso atual" valor={fmtKg(pesoAtual)}
                  detalhe={ultima?.data_avaliacao
                    ? formatarData(ultima.data_avaliacao) : undefined} />
                <Kpi rotulo="IMC atual"
                  valor={ultima?.imc !== null && ultima?.imc !== undefined
                    ? String(ultima.imc).replace('.', ',') : '—'}
                  detalhe={ultima?.altura
                    ? `altura ${String(ultima.altura).replace('.', ',')} m` : undefined} />
                <Kpi rotulo="Meta" valor={fmtKg(metaAtual)}
                  detalhe={faltaMeta === null ? 'sem meta definida'
                    : faltaMeta > 0
                      ? `faltam ${fmtKg(faltaMeta)}`
                      : 'meta atingida ✓'} />
                <Kpi rotulo="Variação de peso"
                  valor={variacao === null ? '—'
                    : `${variacao > 0 ? '+' : ''}${fmtKg(variacao)}`}
                  detalhe={`${avaliacoes.length} avaliação(ões)`} />
              </View>
              <Card>
                <Text style={styles.cardTitulo}>Evolução do peso</Text>
                <GraficoLinha
                  labels={cronologicas.map(
                    (a) => formatarData(a.data_avaliacao).slice(0, 5))}
                  valores={cronologicas.map(
                    (a) => (a.peso === null || a.peso === undefined
                      ? null : Number(a.peso)))}
                  unidade=" kg" area
                />
              </Card>
              <Card>
                <Text style={styles.cardTitulo}>IMC por avaliação</Text>
                <GraficoBarras
                  labels={cronologicas.map(
                    (a) => formatarData(a.data_avaliacao).slice(0, 5))}
                  valores={cronologicas.map(
                    (a) => (a.imc === null || a.imc === undefined
                      ? 0 : Number(a.imc)))}
                />
              </Card>
              {metaAtual !== null && pesoAtual !== null ? (
                <Card>
                  <Text style={styles.cardTitulo}>Progresso até a meta</Text>
                  <Text style={ui.muted}>
                    {fmtKg(pesoInicial)} → {fmtKg(pesoAtual)} · meta {fmtKg(metaAtual)}
                  </Text>
                  <BarraProgresso percentual={(() => {
                    if (pesoInicial === null || pesoInicial === metaAtual) return 100;
                    const pct = Math.round(
                      (100 * (pesoInicial - pesoAtual))
                      / (pesoInicial - metaAtual));
                    return Math.max(0, Math.min(100, pct));
                  })()} />
                </Card>
              ) : null}
            </>
          )}
        </>
      ) : null}
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </Tela>
  );
}

function CartaoAula({
  aula,
  aoMarcar,
}: {
  aula: AulaExperimental;
  aoMarcar: (aula: AulaExperimental, resultado: string) => void;
}) {
  const tom = aula.status_key === 'compareceu' || aula.status_key === 'convertida'
    ? 'verde' as const
    : aula.status_key === 'faltou' || aula.status_key === 'cancelada'
      ? 'vermelho' as const
      : 'amarelo' as const;
  return (
    <Card>
      <View style={styles.linhaItem}>
        <Text style={styles.cardTitulo}>{aula.nome || 'Visitante'}</Text>
        <Selo texto={aula.status_label || 'Agendada'} tom={tom} />
      </View>
      <Text style={ui.muted}>
        📅 {aula.data_br}{aula.hora_curta ? ` às ${aula.hora_curta}` : ''}
        {aula.tipo_label ? ` · ${aula.tipo_label}` : ''}
      </Text>
      {aula.objetivo ? <Text style={ui.muted}>Objetivo: {aula.objetivo}</Text> : null}
      {aula.telefone ? <Text style={ui.muted}>Telefone: {aula.telefone}</Text> : null}
      {aula.observacoes ? <Text style={ui.muted}>{aula.observacoes}</Text> : null}
      {aula.status_key !== 'convertida' ? (
        <View style={styles.acoesAula}>
          <View style={styles.coluna}>
            <Botao texto="Compareceu" aoTocar={() => aoMarcar(aula, 'compareceu')} />
          </View>
          <View style={styles.coluna}>
            <Botao texto="Faltou" variante="secundario"
              aoTocar={() => aoMarcar(aula, 'faltou')} />
          </View>
          <View style={styles.coluna}>
            <Botao texto="Cancelar" variante="perigo"
              aoTocar={() => aoMarcar(aula, 'cancelada')} />
          </View>
        </View>
      ) : null}
    </Card>
  );
}

export function InstrutorAgendaScreen() {
  const { dados, setDados, carregando, atualizando, erro, recarregar } = useInicio();
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const [marcando, setMarcando] = useState(false);
  if (carregando) return <Carregando texto="Carregando sua agenda…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Agenda">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }
  const taxaPresenca = dados.kpi_aulas.taxa_presenca;
  const taxaConversao = dados.kpi_aulas.taxa_conversao;

  function confirmar(aula: AulaExperimental, resultado: string) {
    const rotulo = resultado === 'compareceu' ? 'compareceu'
      : resultado === 'faltou' ? 'faltou' : 'cancelar a aula de';
    setDialogo({
      titulo: 'Confirmar registro',
      mensagem: resultado === 'cancelada'
        ? `Cancelar a aula experimental de ${aula.nome}?`
        : `Marcar que ${aula.nome} ${rotulo}? A administração é avisada.`,
      icone: '📅',
      textoConfirmar: 'Confirmar',
      perigo: resultado === 'cancelada',
      aoConfirmar: () => void marcar(aula, resultado),
    });
  }
  const dadosAtual = dados;
  async function marcar(aula: AulaExperimental, resultado: string) {
    setMarcando(true);
    try {
      const resposta = await api.presencaAula(aula.id, resultado);
      setDados({
        ...dadosAtual,
        agenda: dadosAtual.agenda.map((a) => (a.id === aula.id
          ? { ...a, status_key: resposta.status,
              status_label: resposta.status === 'compareceu' ? 'Compareceu'
                : resposta.status === 'faltou' ? 'Faltou' : 'Cancelada' }
          : a)),
      } as InstrutorInicio);
      setDialogo({
        titulo: 'Pronto ✓', mensagem: resposta.mensagem, icone: '✓',
        somenteOk: true, textoConfirmar: 'Fechar',
      });
    } catch (e) {
      setDialogo({
        titulo: 'Não foi possível registrar',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠', somenteOk: true, textoConfirmar: 'Entendi',
      });
    } finally {
      setMarcando(false);
    }
  }

  return (
    <Tela
      titulo="Agenda"
      subtitulo="Aulas experimentais com você"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <View style={styles.gradeKpi}>
        <Kpi rotulo="Agendadas"
          valor={String(dados.agenda.filter((a) => a.status_key === 'agendada').length)} />
        <Kpi rotulo="Compareceram" valor={String(dados.kpi_aulas.compareceram ?? 0)}
          detalhe={taxaPresenca !== null && taxaPresenca !== undefined
            ? `${taxaPresenca}% de presença` : 'sem taxa ainda'} />
        <Kpi rotulo="Faltaram" valor={String(dados.kpi_aulas.faltou ?? 0)} />
        <Kpi rotulo="Convertidas" valor={String(dados.kpi_aulas.convertida ?? 0)}
          detalhe={taxaConversao !== null && taxaConversao !== undefined
            ? `${taxaConversao}% de conversão` : 'sem taxa ainda'} />
      </View>
      {!dados.agenda_disponivel ? (
        <EstadoVazio icone="📅" titulo="Agenda indisponível"
          texto="Não foi possível ler as aulas experimentais agora. Puxe para atualizar." />
      ) : dados.agenda.length === 0 ? (
        <EstadoVazio icone="📅" titulo="Nenhuma aula experimental"
          texto="Quando a academia agendar uma aula com você, ela aparece aqui." />
      ) : (
        dados.agenda.map((aula, i) => (
          <Entrada key={aula.id} atraso={Math.min(i, 6) * 45}>
            <CartaoAula aula={aula} aoMarcar={confirmar} />
          </Entrada>
        ))
      )}
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)}
        carregando={marcando} />
    </Tela>
  );
}


export function InstrutorMeusDadosScreen() {
  const buscar = useCallback(
    (forcar: boolean) => api.instrutorEu(forcar), []);
  const { dados, carregando, atualizando, erro, recarregar } =
    useDados(buscar);
  const [email, setEmail] = useState('');
  const [telefone, setTelefone] = useState('');
  const [erros, setErros] = useState<{ email?: string; telefone?: string }>({});
  const [salvando, setSalvando] = useState(false);
  const [enviandoFoto, setEnviandoFoto] = useState(false);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);

  const emailServidor = dados?.instrutor.email ?? '';
  const telefoneServidor = dados?.instrutor.telefone ?? '';
  useEffect(() => {
    setEmail(emailServidor);
    setTelefone(telefoneServidor);
  }, [emailServidor, telefoneServidor]);

  if (carregando) return <Carregando texto="Carregando seus dados…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Meus dados">
        <EstadoErro mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()} />
      </Tela>
    );
  }
  const instrutor = dados.instrutor;
  const alterado =
    email.trim().toLowerCase() !== emailServidor.trim().toLowerCase()
    || telefone.trim() !== telefoneServidor.trim();

  function aviso(titulo: string, mensagem: string, icone = '✓') {
    setDialogo({
      titulo, mensagem, icone, somenteOk: true, textoConfirmar: 'OK',
    });
  }

  async function salvar() {
    const novos: typeof erros = {};
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      novos.email = 'Informe um e-mail válido.';
    }
    const digitos = telefone.replace(/\D/g, '');
    if (digitos.length < 10 || digitos.length > 15) {
      novos.telefone = 'Informe um telefone válido com DDD.';
    }
    setErros(novos);
    if (Object.keys(novos).length > 0) return;
    setSalvando(true);
    try {
      const resposta = await api.atualizarContato(
        email.trim(), telefone.trim());
      vibrar();
      await recarregar(true);
      aviso('Dados atualizados', resposta.mensagem);
    } catch (e) {
      aviso('Não foi possível salvar',
        e instanceof Error ? e.message : 'Tente de novo.', '!');
    } finally {
      setSalvando(false);
    }
  }

  async function trocarFoto() {
    const permissao =
      await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permissao.granted) {
      aviso('Foto de perfil',
        'Para trocar a foto, permita o acesso às suas fotos nas configurações do aparelho.',
        '◎');
      return;
    }
    const escolha = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'], allowsEditing: true,
      aspect: [1, 1], quality: 0.85,
    });
    const uri = escolha.assets?.[0]?.uri;
    if (escolha.canceled || !uri) return;
    setEnviandoFoto(true);
    try {
      const resposta = await api.enviarFoto(uri);
      vibrar();
      await recarregar(true);
      aviso('Foto atualizada', resposta.mensagem);
    } catch (e) {
      aviso('Não foi possível enviar a foto',
        e instanceof Error ? e.message : 'Tente de novo.', '!');
    } finally {
      setEnviandoFoto(false);
    }
  }

  function removerFoto() {
    setDialogo({
      titulo: 'Remover foto?',
      mensagem: 'Sua foto de perfil será removida e voltam as iniciais.',
      icone: '◎', perigo: true, textoConfirmar: 'Remover',
      aoConfirmar: () => {
        setDialogo(null);
        void (async () => {
          setEnviandoFoto(true);
          try {
            await api.removerFoto();
            await recarregar(true);
          } catch (e) {
            aviso('Não foi possível remover',
              e instanceof Error ? e.message : 'Tente de novo.', '!');
          } finally {
            setEnviandoFoto(false);
          }
        })();
      },
    });
  }

  return (
    <Tela titulo="Meus dados" subtitulo="Seu cadastro na academia"
      atualizando={atualizando} aoAtualizar={() => void recarregar(true)}>
      <Entrada>
        <Card destaque style={styles.perfilInstrutor}>
          <Pressable onPress={() => void trocarFoto()}
            disabled={enviandoFoto}
            accessibilityLabel="Trocar foto de perfil">
            <Avatar nome={instrutor.nome} tamanho={84}
              fotoUrl={instrutor.foto_url} />
          </Pressable>
          <Text style={styles.perfilNome}>{instrutor.nome}</Text>
          <Text style={ui.muted}>
            {instrutor.academia_nome || 'WayGym'} · Instrutor
          </Text>
          {instrutor.status ? (
            <Selo texto={instrutor.status} tom="neutro" />
          ) : null}
          <View style={styles.fotoAcoes}>
            <Text style={styles.fotoAcao}
              onPress={() => void trocarFoto()}>
              {enviandoFoto ? 'Enviando…'
                : instrutor.foto_url ? 'Trocar foto' : 'Adicionar foto'}
            </Text>
            {instrutor.foto_url ? (
              <Text style={styles.fotoRemover} onPress={removerFoto}>
                Remover foto
              </Text>
            ) : null}
          </View>
        </Card>
      </Entrada>

      <Secao titulo="Cadastro" />
      <Card>
        <Text style={styles.cardTitulo}>{instrutor.nome}</Text>
        <Campo rotulo="E-mail" valor={email}
          aoMudar={(v) => {
            setEmail(v);
            setErros((a) => ({ ...a, email: undefined }));
          }}
          teclado="email-address" erro={erros.email}
          placeholder="seu@email.com" />
        <Campo rotulo="Telefone" valor={telefone}
          aoMudar={(v) => {
            setTelefone(v);
            setErros((a) => ({ ...a, telefone: undefined }));
          }}
          teclado="phone-pad" erro={erros.telefone}
          placeholder="(51) 99999-9999" />
        {instrutor.funcao ? (
          <Text style={ui.muted}>Função: {instrutor.funcao}</Text>
        ) : null}
        {instrutor.data_admissao ? (
          <Text style={ui.muted}>
            Na academia desde {formatarData(instrutor.data_admissao)}
          </Text>
        ) : null}
        {alterado ? (
          <Botao texto="Salvar alterações" aoTocar={() => void salvar()}
            carregando={salvando} />
        ) : null}
      </Card>
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </Tela>
  );
}

export function InstrutorConfiguracaoScreen({
  aoAbrirMeusDados,
  aoAbrirAlunos,
  aoAbrirAgenda,
  aoAbrirCatalogo,
  aoAbrirAvisos,
}: {
  aoAbrirMeusDados: () => void;
  aoAbrirAlunos: () => void;
  aoAbrirAgenda: () => void;
  aoAbrirCatalogo: () => void;
  aoAbrirAvisos: () => void;
}) {
  const { usuario, sair } = useAuth();
  const { dados } = useInicio();
  const [biometria, setBiometria] = useState<boolean | null>(null);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);

  React.useEffect(() => {
    SecureStore.getItemAsync(CHAVE_BIOMETRIA)
      .then((v) => setBiometria(v === '1'))
      .catch(() => setBiometria(false));
  }, []);

  async function alternarBiometria() {
    if (biometria) {
      await SecureStore.deleteItemAsync(CHAVE_BIOMETRIA);
      setBiometria(false);
      return;
    }
    const [temHardware, temCadastro] = await Promise.all([
      LocalAuthentication.hasHardwareAsync(),
      LocalAuthentication.isEnrolledAsync(),
    ]);
    if (!temHardware || !temCadastro) {
      setDialogo({
        titulo: 'Biometria indisponível',
        mensagem: 'Este aparelho não tem biometria cadastrada.',
        icone: '◎', somenteOk: true, textoConfirmar: 'Entendi',
      });
      return;
    }
    await SecureStore.setItemAsync(CHAVE_BIOMETRIA, '1');
    setBiometria(true);
  }

  const itens: { icone: string; titulo: string; detalhe: string; aoTocar: () => void }[] = [
    { icone: '🪪', titulo: 'Meus dados', detalhe: 'Meu cadastro, foto, e-mail e telefone', aoTocar: aoAbrirMeusDados },
    { icone: '👥', titulo: 'Meus alunos', detalhe: 'Treinos, avaliações e contato', aoTocar: aoAbrirAlunos },
    { icone: '📅', titulo: 'Agenda experimental', detalhe: 'Presença, falta e cancelamento', aoTocar: aoAbrirAgenda },
    { icone: '▦', titulo: 'Catálogo de exercícios', detalhe: 'GIFs do catálogo WayGym', aoTocar: aoAbrirCatalogo },
    { icone: '🔔', titulo: 'Avisos', detalhe: 'Notificações da academia', aoTocar: aoAbrirAvisos },
  ];

  return (
    <Tela titulo="Configuração" subtitulo="Sua conta de instrutor">
      <Card style={styles.fichaTopo}>
        <Avatar nome={usuario?.nome ?? 'Instrutor'} tamanho={64}
          fotoUrl={dados?.instrutor.foto_url ?? usuario?.foto_url} />
        <View style={styles.linhaTexto}>
          <Text style={styles.linhaNome}>{usuario?.nome}</Text>
          <Text style={ui.muted}>{usuario?.academia_nome || 'WayGym'} · Instrutor</Text>
          {dados ? (
            <Text style={ui.muted}>
              {dados.kpis.alunos_ativos} aluno(s) ativo(s) · {dados.kpis.treinos_total} treino(s)
            </Text>
          ) : null}
        </View>
      </Card>
      {itens.map((item) => (
        <Pressionavel key={item.titulo} aoTocar={item.aoTocar} rotulo={item.titulo}>
          <Card style={styles.linhaAluno}>
            <Text style={styles.itemIcone}>{item.icone}</Text>
            <View style={styles.linhaTexto}>
              <Text style={styles.linhaNome}>{item.titulo}</Text>
              <Text style={ui.muted}>{item.detalhe}</Text>
            </View>
            <Text style={styles.seta}>›</Text>
          </Card>
        </Pressionavel>
      ))}
      <Card>
        <Text style={styles.cardTitulo}>Segurança</Text>
        <Text style={ui.muted}>
          Trava biométrica ao reabrir o app neste aparelho.
        </Text>
        <Botao
          texto={biometria ? 'Desativar biometria' : 'Ativar biometria'}
          variante="secundario"
          aoTocar={() => void alternarBiometria()}
        />
      </Card>
      <Botao
        texto="Sair da conta"
        variante="perigo"
        aoTocar={() => setDialogo({
          titulo: 'Sair da conta?',
          mensagem: 'Você precisará entrar de novo com usuário e senha.',
          icone: '⎋', textoConfirmar: 'Sair', perigo: true,
          aoConfirmar: () => void sair(),
        })}
      />
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </Tela>
  );
}

const styles = StyleSheet.create({
  hero: { backgroundColor: colors.accent, borderColor: colors.accent },
  heroRotulo: { color: colors.onAccent, fontSize: 12, fontWeight: '900', letterSpacing: 1, textTransform: 'uppercase' },
  heroTitulo: { color: colors.onAccent, fontSize: 24, fontWeight: '900' },
  heroTexto: { color: colors.onAccent, fontSize: 15 },
  heroAcoes: { flexDirection: 'row', gap: spacing.sm },
  heroAcao: { flex: 1 },
  gradeKpi: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  paginaKpi: {
    flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm,
    alignContent: 'flex-start',
  },
  pontinhos: {
    flexDirection: 'row', justifyContent: 'center',
    gap: spacing.xs, paddingTop: spacing.sm,
  },
  pontinho: {
    width: 8, height: 8, borderRadius: 4,
    backgroundColor: colors.surfaceAlt,
  },
  pontinhoAtivo: { backgroundColor: colors.accent, width: 22 },
  kpiSubGrade: {
    flexDirection: 'row', flexWrap: 'wrap',
    columnGap: spacing.sm, rowGap: 2,
  },
  kpiSubColuna: {
    width: '46%', flexGrow: 1,
    flexDirection: 'row', alignItems: 'center', gap: 4,
  },
  kpiSub: { color: colors.muted, fontSize: 12, fontWeight: '700' },
  kpiNota: { color: colors.mutedFraco, fontSize: 10, fontWeight: '700' },
  tendenciaSobe: { color: colors.danger, fontSize: 12, fontWeight: '900' },
  tendenciaDesce: { color: colors.success, fontSize: 12, fontWeight: '900' },
  pizzaLinha: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  pizzaCaixa: { width: 144, height: 144 },
  pizzaPonto: { position: 'absolute', width: 14, height: 14, borderRadius: 7 },
  pizzaCentro: {
    position: 'absolute', top: 0, left: 0, right: 0, bottom: 0,
    alignItems: 'center', justifyContent: 'center',
  },
  pizzaTotal: { color: colors.text, fontSize: 30, fontWeight: '900' },
  pizzaRotulo: {
    color: colors.muted, fontSize: 11, fontWeight: '800', letterSpacing: 1,
  },
  pizzaLegenda: { flex: 1, gap: spacing.sm },
  pizzaLegendaLinha: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  pizzaLegendaCor: { width: 12, height: 12, borderRadius: 6 },
  pizzaLegendaTexto: { color: colors.text, fontSize: 15, fontWeight: '700', flex: 1 },
  pizzaLegendaValor: { color: colors.text, fontSize: 15, fontWeight: '900' },
  kpi: { width: '48%', flexGrow: 1, height: 188, gap: 2 },
  kpiRotulo: {
    color: colors.muted, fontSize: 13, fontWeight: '800', minHeight: 34,
  },
  kpiValor: { color: colors.text, fontSize: 30, fontWeight: '900' },
  kpiDetalhe: { color: colors.accent, fontSize: 13, fontWeight: '700' },
  lista: { gap: spacing.sm },
  linhaAluno: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  linhaTexto: { flex: 1, gap: 3 },
  linhaNome: { color: colors.text, fontSize: 17, fontWeight: '800' },
  seta: { color: colors.muted, fontSize: 26, fontWeight: '300' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs, paddingVertical: spacing.xs },
  campo: { paddingVertical: spacing.xs, gap: spacing.xs },
  campoRotulo: { color: colors.muted, fontSize: 14, fontWeight: '700' },
  campoEntrada: {
    backgroundColor: colors.surfaceAlt, borderColor: colors.border, borderWidth: 1,
    borderRadius: radius.md, color: colors.text, fontSize: 16,
    paddingHorizontal: spacing.md, paddingVertical: 12,
  },
  campoTravado: { opacity: 0.65 },
  campoMultilinha: { minHeight: 76, textAlignVertical: 'top' },
  campoErroBorda: { borderColor: colors.danger },
  campoErroTexto: { color: colors.danger, fontSize: 13, fontWeight: '700' },
  duasColunas: { flexDirection: 'row', gap: spacing.sm },
  tresColunas: { flexDirection: 'row', gap: spacing.xs },
  coluna: { flex: 1 },
  cardTitulo: { color: colors.text, fontSize: 18, fontWeight: '900' },
  gradeCatalogo: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  celulaCatalogo: { width: '48%', flexGrow: 1 },
  cartaoCatalogo: {
    backgroundColor: colors.surfaceAlt, borderColor: colors.border, borderWidth: 1,
    borderRadius: radius.md, overflow: 'hidden', gap: 2, paddingBottom: spacing.sm,
  },
  gifCatalogo: { width: '100%', height: 110 },
  gifVazio: { alignItems: 'center', justifyContent: 'center', backgroundColor: colors.surfaceViva },
  gifVazioTexto: { color: colors.accent, fontSize: 28, fontWeight: '900' },
  nomeCatalogo: { color: colors.text, fontWeight: '800', paddingHorizontal: spacing.sm },
  metaCatalogo: { color: colors.muted, fontSize: 12, paddingHorizontal: spacing.sm },
  adicionar: { color: colors.accent, fontWeight: '900', paddingHorizontal: spacing.sm },
  linhaManual: { flexDirection: 'row', alignItems: 'flex-end', gap: spacing.sm },
  itemMontado: {
    backgroundColor: colors.surfaceAlt, borderRadius: radius.md,
    padding: spacing.sm, gap: spacing.xs,
  },
  linhaItem: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  itemNome: { color: colors.text, fontWeight: '800', flex: 1 },
  remover: { color: colors.danger, fontSize: 18, fontWeight: '900' },
  fichaTopo: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  voltar: { color: colors.text, fontSize: 34, fontWeight: '300' },
  exercicioLinha: { flexDirection: 'row', gap: spacing.sm, alignItems: 'center', paddingVertical: spacing.xs },
  gifMini: { width: 64, height: 64, borderRadius: radius.sm },
  exercicioNome: { color: colors.text, fontWeight: '800', fontSize: 16 },
  concluido: { color: colors.success, fontWeight: '800' },
  acoesAula: { flexDirection: 'row', gap: spacing.xs },
  itemIcone: { fontSize: 24 },
  perfilInstrutor: { alignItems: 'center', gap: spacing.sm, paddingVertical: spacing.lg },
  perfilNome: { color: colors.text, fontSize: 25, fontWeight: '900', textAlign: 'center' },
  fotoAcoes: { flexDirection: 'row', gap: spacing.lg, justifyContent: 'center' },
  fotoAcao: { color: colors.accent, fontSize: 15, fontWeight: '900' },
  fotoRemover: { color: colors.danger, fontSize: 15, fontWeight: '800' },
});
