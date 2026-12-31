import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  KeyboardAvoidingView,
  Linking,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import * as Clipboard from 'expo-clipboard';
import * as LocalAuthentication from 'expo-local-authentication';
import * as SecureStore from 'expo-secure-store';
import Constants from 'expo-constants';
import { api, API_URL, CHAVE_BIOMETRIA } from '../api/client';
import type {
  AdminInicio,
  AlunoAdmin,
  AulaAdmin,
  InstrutorAdmin,
  PlanoAdmin,
  PreviaImportacaoAdmin,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import {
  Avatar,
  Botao,
  Card,
  Carregando,
  Chip,
  Dialogo,
  type DialogoDados,
  Entrada,
  EstadoErro,
  EstadoVazio,
  Pressionavel,
  Secao,
  Segmentado,
  Selo,
  Tela,
  GraficoBarras,
  dataBRParaISO,
  dataISOParaBR,
  formatarData,
  formatarDataHora,
  mascaraDataBR,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, glowAmarelo, radius, sombra, spacing } from '../theme';
import { comReais } from './HomeScreen';
import { estadoPush, registrarPush } from '../lib/push';

/**
 * O campo Gateway manda nos campos exibidos: cada gateway
 * mostra so o necessario para conectar nele (ex.: Mercado
 * Pago pede Access Token, Public Key e segredo do webhook;
 * banco direto pede chave Pix, recebedor e cidade) e so a
 * URL do webhook dele. Campo escondido nao e apagado: o
 * formulario guarda o valor e o salvar manda tudo, entao
 * trocar de gateway e voltar nao perde o que ja estava
 * configurado.
 */
const CAMPOS_POR_GATEWAY: Record<string, {
  rotulo: string;
  ajuda: string;
  token?: string;
  publicKey?: boolean;
  segredoWebhook?: string;
  bancoDireto?: boolean;
  webhook?: boolean;
}> = {
  mercadopago: {
    rotulo: 'Mercado Pago',
    ajuda:
      'Access Token e Public Key da aplicação da academia no ' +
      'Mercado Pago Developers. O segredo do webhook é a ' +
      'assinatura secreta gerada lá, em Webhooks.',
    token: 'Access Token da academia',
    publicKey: true,
    segredoWebhook: 'Segredo do webhook (Secret Key)',
    webhook: true,
  },
  asaas: {
    rotulo: 'Asaas',
    ajuda:
      'Chave de API da conta Asaas da academia. O segredo do ' +
      'webhook é o token de autenticação que você define no ' +
      'webhook do Asaas.',
    token: 'Chave de API da academia (Access Token)',
    segredoWebhook: 'Segredo do webhook (auth token)',
    webhook: true,
  },
  pagbank: {
    rotulo: 'PagBank',
    ajuda:
      'Token da conta PagBank da academia. O segredo do ' +
      'webhook é o token da conta, usado para conferir a ' +
      'assinatura das notificações.',
    token: 'Token da academia (Access Token)',
    segredoWebhook: 'Segredo do webhook (token da conta)',
    webhook: true,
  },
  pagarme: {
    rotulo: 'Pagar.me',
    ajuda:
      'Secret Key da conta Pagar.me da academia. O segredo ' +
      'do webhook é a senha do webhook configurada lá.',
    token: 'Secret Key da academia',
    segredoWebhook: 'Segredo do webhook (senha do webhook)',
    webhook: true,
  },
  stripe: {
    rotulo: 'Stripe',
    ajuda:
      'Secret Key da conta Stripe da academia. O segredo do ' +
      'webhook é o signing secret do endpoint criado lá.',
    token: 'Secret Key da academia',
    segredoWebhook: 'Segredo do webhook (signing secret)',
    webhook: true,
  },
  banco_direto: {
    rotulo: 'Banco direto (Pix na sua chave)',
    ajuda:
      'Sem intermediário: o Pix do aluno cai direto na chave ' +
      'da academia. Nome e cidade do recebedor entram no QR ' +
      'Code e precisam bater com a conta da chave.',
    bancoDireto: true,
  },
};

/**
 * App do admin (previa aprovada): Início, Alunos, Financeiro,
 * Agenda e Mais, no mesmo padrao nativo do app do aluno.
 * Gestao em modal centralizado, sem entrar no perfil de
 * ninguem; campo obrigatorio vazio com contorno e texto
 * vermelhos; sucesso fecha com popup; erro mantem o digitado.
 */

function useAdminInicio() {
  const buscar = useCallback(
    (forcar: boolean) => api.adminInicio(forcar),
    [],
  );
  return useDados(buscar);
}

/**
 * Atalhos do Inicio (previa aprovada): sete abrem o modal
 * centralizado da sua tela (Novo aluno e Instrutor em Alunos,
 * Agendar aula na Agenda, Planos, Relatorio, Importacao e
 * Assinatura no Mais); Faturamento troca para a aba Financeiro.
 */
export type AtalhoAdmin =
  | 'novo-aluno'
  | 'agendar'
  | 'instrutor'
  | 'planos'
  | 'relatorio'
  | 'importacao'
  | 'assinatura';

type Formulario = Record<string, string>;

function Campo({
  rotulo,
  valor,
  aoMudar,
  obrigatorio = false,
  erro = false,
  teclado,
  placeholder,
  seguro = false,
  editavel = true,
}: {
  rotulo: string;
  valor: string;
  aoMudar: (valor: string) => void;
  obrigatorio?: boolean;
  erro?: boolean;
  teclado?: 'default' | 'email-address' | 'phone-pad' | 'numeric';
  placeholder?: string;
  seguro?: boolean;
  editavel?: boolean;
}) {
  return (
    <View style={styles.campo}>
      <Text style={[styles.campoRotulo, erro && styles.campoErroTexto]}>
        {rotulo}
        {obrigatorio ? ' *' : ''}
      </Text>
      <TextInput
        style={[styles.entrada, erro && styles.entradaErro]}
        value={valor}
        onChangeText={aoMudar}
        keyboardType={teclado ?? 'default'}
        placeholder={placeholder}
        placeholderTextColor={colors.mutedFraco}
        autoCapitalize="none"
        secureTextEntry={seguro}
        editable={editavel}
      />
      {erro ? (
        <Text style={styles.campoErroTexto}>Confira este campo.</Text>
      ) : null}
    </View>
  );
}

function Seletor({
  rotulo,
  opcoes,
  valor,
  aoMudar,
  obrigatorio = false,
  erro = false,
}: {
  rotulo: string;
  opcoes: { id: string; rotulo: string }[];
  valor: string;
  aoMudar: (valor: string) => void;
  obrigatorio?: boolean;
  erro?: boolean;
}) {
  return (
    <View style={styles.campo}>
      <Text style={[styles.campoRotulo, erro && styles.campoErroTexto]}>
        {rotulo}
        {obrigatorio ? ' *' : ''}
      </Text>
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={styles.seletorLinha}
      >
        {opcoes.map((opcao) => (
          <Chip
            key={opcao.id || 'vazio'}
            texto={opcao.rotulo}
            ativo={valor === opcao.id}
            aoTocar={() => aoMudar(opcao.id)}
          />
        ))}
      </ScrollView>
      {erro ? (
        <Text style={styles.campoErroTexto}>Confira este campo.</Text>
      ) : null}
    </View>
  );
}

/** Dropdown de plano/instrutor: campo fechado com seta, lista
 * abre embaixo dentro do modal e fecha ao escolher. */
function Dropdown({
  rotulo,
  opcoes,
  valor,
  aoMudar,
  obrigatorio = false,
  erro = false,
  placeholder = 'Selecione',
}: {
  rotulo: string;
  opcoes: { id: string; rotulo: string }[];
  valor: string;
  aoMudar: (valor: string) => void;
  obrigatorio?: boolean;
  erro?: boolean;
  placeholder?: string;
}) {
  const [aberto, setAberto] = useState(false);
  const selecionada = opcoes.find((opcao) => opcao.id === valor);
  return (
    <View style={styles.campo}>
      <Text style={[styles.campoRotulo, erro && styles.campoErroTexto]}>
        {rotulo}
        {obrigatorio ? ' *' : ''}
      </Text>
      <Pressable
        style={[styles.dropdownCampo, erro && styles.entradaErro]}
        onPress={() => setAberto(!aberto)}
        accessibilityRole="button"
        accessibilityLabel={`${rotulo}: ${selecionada?.rotulo ?? placeholder}`}
      >
        <Text
          style={[
            styles.dropdownTexto,
            !selecionada && styles.dropdownPlaceholder,
          ]}
          numberOfLines={1}
        >
          {selecionada?.rotulo ?? placeholder}
        </Text>
        <Text style={styles.dropdownSeta}>{aberto ? '▴' : '▾'}</Text>
      </Pressable>
      {aberto ? (
        <View style={styles.dropdownLista}>
          {opcoes.map((opcao) => {
            const ativa = opcao.id === valor;
            return (
              <Pressable
                key={opcao.id || 'vazio'}
                style={[
                  styles.dropdownOpcao,
                  ativa && styles.dropdownOpcaoAtiva,
                ]}
                onPress={() => {
                  aoMudar(opcao.id);
                  setAberto(false);
                }}
              >
                <Text
                  style={[
                    styles.dropdownOpcaoTexto,
                    ativa && styles.dropdownOpcaoTextoAtivo,
                  ]}
                >
                  {opcao.rotulo}
                </Text>
                {ativa ? (
                  <Text style={styles.dropdownCheck}>✓</Text>
                ) : null}
              </Pressable>
            );
          })}
        </View>
      ) : null}
      {erro ? (
        <Text style={styles.campoErroTexto}>Confira este campo.</Text>
      ) : null}
    </View>
  );
}

/** Modal de gestao centralizado, tambem no celular. */
function ModalGestao({
  titulo,
  kicker,
  aberto,
  aoFechar,
  aoSalvar,
  salvando,
  textoSalvar = 'Salvar',
  textoCancelar = 'Cancelar',
  semCancelar = false,
  children,
}: {
  titulo: string;
  kicker?: string;
  aberto: boolean;
  aoFechar: () => void;
  aoSalvar: () => void;
  salvando: boolean;
  textoSalvar?: string;
  textoCancelar?: string;
  semCancelar?: boolean;
  children: React.ReactNode;
}) {
  return (
    <Modal
      visible={aberto}
      transparent
      animationType="fade"
      onRequestClose={aoFechar}
    >
      <KeyboardAvoidingView
        style={styles.modalFundo}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <Pressable
          style={styles.modalToqueFundo}
          onPress={aoFechar}
          accessibilityLabel="Fechar"
        />
        <View style={styles.modalCaixa}>
          <View style={styles.modalCabecalho}>
            <View style={styles.linhaTexto}>
              {kicker ? (
                <Text style={styles.modalKicker}>{kicker}</Text>
              ) : null}
              <Text style={styles.modalTitulo}>{titulo}</Text>
            </View>
            <Pressable
              style={styles.modalFechar}
              onPress={aoFechar}
              accessibilityLabel="Fechar"
            >
              <Text style={styles.modalFecharTexto}>✕</Text>
            </Pressable>
          </View>
          <ScrollView
            showsVerticalScrollIndicator={false}
            keyboardShouldPersistTaps="handled"
            contentContainerStyle={styles.modalConteudo}
          >
            {children}
          </ScrollView>
          <View style={styles.modalAcoes}>
            {semCancelar ? null : (
              <View style={styles.modalAcao}>
                <Botao
                  texto={textoCancelar}
                  variante="secundario"
                  aoTocar={aoFechar}
                  desabilitado={salvando}
                />
              </View>
            )}
            <View style={styles.modalAcao}>
              <Botao
                texto={textoSalvar}
                aoTocar={aoSalvar}
                carregando={salvando}
              />
            </View>
          </View>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** Acao de gestao: sucesso fecha + popup; erro mantem o modal. */
function useAcaoAdmin(recarregar: (forcar?: boolean) => Promise<void>) {
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const [executando, setExecutando] = useState(false);

  const executar = useCallback(
    async (
      acao: () => Promise<{ mensagem: string }>,
      aoSucesso?: () => void,
    ): Promise<boolean> => {
      setExecutando(true);
      try {
        const resposta = await acao();
        aoSucesso?.();
        await recarregar(true);
        setDialogo({
          titulo: 'Pronto!',
          mensagem: resposta.mensagem || 'Salvo.',
          icone: '✓',
          somenteOk: true,
          textoConfirmar: 'OK',
        });
        return true;
      } catch (e) {
        setDialogo({
          titulo: 'Não deu para salvar',
          mensagem:
            e instanceof Error ? e.message : 'Tente de novo.',
          icone: '⚠',
          somenteOk: true,
          textoConfirmar: 'Entendi',
        });
        return false;
      } finally {
        setExecutando(false);
      }
    },
    [recarregar],
  );

  return { dialogo, setDialogo, executando, executar };
}

function alunoAtivo(aluno: AlunoAdmin): boolean {
  const status = String(aluno.status ?? '').toLowerCase();
  return status === 'true' || status === 'ativo' || status === '1';
}

function KpiAdmin({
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
      <Text style={styles.kpiValor} numberOfLines={1} adjustsFontSizeToFit>
        {valor}
      </Text>
      {detalhe ? <Text style={styles.kpiDetalhe}>{detalhe}</Text> : null}
    </Card>
  );
}

/** KPIs 2x2 com swipe e pontinhos, como na previa aprovada. */
function GradeKpisAdmin({ paginas }: { paginas: React.ReactNode[][] }) {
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
            <View
              key={i}
              style={[styles.paginaKpi, { width: largura - 18 }]}
            >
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

function Atalho({
  icone,
  rotulo,
  aoTocar,
}: {
  icone: string;
  rotulo: string;
  aoTocar: () => void;
}) {
  // Sem legenda: so o icone. O rotulo fica no accessibilityLabel.
  // A largura da grade vai no botao; na View interna ela encolhia
  // o item e quebrava a grade (5+3, legenda letra a letra).
  return (
    <Pressionavel aoTocar={aoTocar} rotulo={rotulo} style={styles.atalhoBotao}>
      <View style={styles.atalho}>
        <View style={styles.atalhoCirculo}>
          <Text style={styles.atalhoIcone}>{icone}</Text>
        </View>
      </View>
    </Pressionavel>
  );
}

/** Card de "Precisa da sua atencao": resumo real, toque abre a tela. */
function CardAtencao({
  icone,
  titulo,
  detalhe,
  aoTocar,
}: {
  icone: string;
  titulo: string;
  detalhe: string;
  aoTocar: () => void;
}) {
  return (
    <Pressionavel aoTocar={aoTocar} rotulo={titulo}>
      <Card style={styles.linhaCard}>
        <View style={styles.atencaoCirculo}>
          <Text style={styles.atalhoIcone}>{icone}</Text>
        </View>
        <View style={styles.linhaTexto}>
          <Text style={styles.linhaTitulo}>{titulo}</Text>
          <Text style={ui.muted}>{detalhe}</Text>
        </View>
        <Text style={styles.atencaoSeta}>›</Text>
      </Card>
    </Pressionavel>
  );
}

function GraficoAdmin({
  titulo,
  serie,
  unidade,
}: {
  titulo: string;
  serie?: { labels: string[]; valores: number[] };
  unidade?: string;
}) {
  if (!serie || serie.labels.length === 0) return null;
  return (
    <Card>
      <Text style={styles.linhaTitulo}>{titulo}</Text>
      <GraficoBarras
        labels={serie.labels}
        valores={serie.valores}
        unidade={unidade}
      />
    </Card>
  );
}

export function AdminInicioScreen({
  aoAbrirAlunos,
  aoAbrirFinanceiro,
  aoAbrirAgenda,
  aoAbrirAtalho,
}: {
  aoAbrirAlunos: () => void;
  aoAbrirFinanceiro: () => void;
  aoAbrirAgenda: () => void;
  aoAbrirAtalho: (atalho: AtalhoAdmin) => void;
}) {
  const { dados, carregando, erro, recarregar, atualizando } =
    useAdminInicio();
  const { dialogo, setDialogo, executando, executar } =
    useAcaoAdmin(recarregar);
  const [confirmando, setConfirmando] = useState(false);

  if (carregando && !dados) return <Carregando />;
  if (!dados) {
    return (
      <Tela titulo="Início">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }
  const kpis = dados.kpis;
  const hoje = new Date().toISOString().slice(0, 10);
  const aulasHoje = dados.agenda.filter((a) => a.data_aula === hoje);

  return (
    <>
      <Tela
        titulo="Início"
        subtitulo={dados.admin.academia_nome || 'Sua academia'}
        atualizando={atualizando}
        aoAtualizar={() => void recarregar(true)}
      >
        {dados.admin.somente_leitura ? (
          <Entrada>
            <Card destaque>
              <Text style={styles.avisoTitulo}>Somente leitura</Text>
              <Text style={ui.muted}>
                O período da assinatura venceu: você vê tudo, mas
                não opera até regularizar em Mais › Assinatura.
              </Text>
            </Card>
          </Entrada>
        ) : null}
        <Entrada>
          <Card destaque style={styles.faturamento}>
            <Text style={styles.faturamentoRotulo}>
              Faturamento aprovado
            </Text>
            <Text style={styles.faturamentoValor}>
              {comReais(kpis.faturamento_aprovado_fmt)}
            </Text>
            <Text style={ui.muted}>
              {kpis.qtd_aprovados} pagamento(s) aprovado(s) ·{' '}
              {comReais(kpis.mensalidades_pendentes_fmt)} pendente
              em {kpis.qtd_pendentes} mensalidade(s)
            </Text>
            <Botao
              texto="Cobrar agora os vencidos"
              carregando={executando}
              aoTocar={() => setConfirmando(true)}
            />
          </Card>
        </Entrada>
        <Entrada atraso={70}>
          <GradeKpisAdmin
            paginas={[
              [
                <KpiAdmin
                  key="ativos"
                  rotulo="Alunos ativos"
                  valor={String(kpis.alunos_ativos)}
                  detalhe={`${kpis.total_alunos} no total · ${kpis.total_inativos} inativo(s)`}
                />,
                <KpiAdmin
                  key="instrutores"
                  rotulo="Instrutores"
                  valor={String(kpis.instrutores)}
                  detalhe="equipe da academia"
                />,
                <KpiAdmin
                  key="pendentes"
                  rotulo="Mensalidades pendentes"
                  valor={comReais(kpis.mensalidades_pendentes_fmt)}
                  detalhe={`${kpis.qtd_pendentes} aguardando pagamento`}
                />,
                <KpiAdmin
                  key="avisos"
                  rotulo="Avisos novos"
                  valor={String(kpis.notificacoes_nao_lidas)}
                  detalhe="toque no sino para abrir"
                />,
              ],
              [
                <KpiAdmin
                  key="treinos"
                  rotulo="Treinos vigentes"
                  valor={String(kpis.kpi_validade.treinos.vigente)}
                  detalhe={`${kpis.kpi_validade.treinos.vencendo} vencendo · ${kpis.kpi_validade.treinos.vencido} vencido(s)`}
                />,
                <KpiAdmin
                  key="avaliacoes"
                  rotulo="Avaliações vigentes"
                  valor={String(kpis.kpi_validade.avaliacoes.vigente)}
                  detalhe={`${kpis.kpi_validade.avaliacoes.vencendo} vencendo · ${kpis.kpi_validade.avaliacoes.vencido} vencida(s)`}
                />,
                <KpiAdmin
                  key="aulas"
                  rotulo="Aulas experimentais"
                  valor={String(dados.agenda.length)}
                  detalhe={`${aulasHoje.length} hoje`}
                />,
                <KpiAdmin
                  key="planos"
                  rotulo="Planos"
                  valor={String(dados.planos.length)}
                  detalhe="planos da academia"
                />,
              ],
            ]}
          />
        </Entrada>
        <Entrada atraso={110}>
          <Secao titulo="Atalhos" />
          <View style={styles.atalhos}>
            <Atalho
              icone="👥"
              rotulo="Novo aluno"
              aoTocar={() => aoAbrirAtalho('novo-aluno')}
            />
            <Atalho
              icone="📅"
              rotulo="Agendar aula"
              aoTocar={() => aoAbrirAtalho('agendar')}
            />
            <Atalho
              icone="🏋️"
              rotulo="Instrutor"
              aoTocar={() => aoAbrirAtalho('instrutor')}
            />
            <Atalho
              icone="▦"
              rotulo="Planos"
              aoTocar={() => aoAbrirAtalho('planos')}
            />
            <Atalho
              icone="◆"
              rotulo="Faturamento"
              aoTocar={aoAbrirFinanceiro}
            />
            <Atalho
              icone="▤"
              rotulo="Relatório"
              aoTocar={() => aoAbrirAtalho('relatorio')}
            />
            <Atalho
              icone="⇩"
              rotulo="Importação"
              aoTocar={() => aoAbrirAtalho('importacao')}
            />
            <Atalho
              icone="★"
              rotulo="Assinatura"
              aoTocar={() => aoAbrirAtalho('assinatura')}
            />
          </View>
        </Entrada>
        <Entrada atraso={140}>
          <Secao titulo="Precisa da sua atenção" />
          <View style={styles.atencao}>
            <CardAtencao
              icone="◆"
              titulo="Mensalidades pendentes"
              detalhe={
                kpis.qtd_pendentes > 0
                  ? `${comReais(kpis.mensalidades_pendentes_fmt)} em aberto · ${kpis.qtd_pendentes} mensalidade(s)`
                  : 'Nenhuma mensalidade pendente'
              }
              aoTocar={aoAbrirFinanceiro}
            />
            <CardAtencao
              icone="📅"
              titulo="Aulas experimentais de hoje"
              detalhe={
                aulasHoje.length > 0
                  ? aulasHoje
                      .map((aula) => `${aula.nome} · ${aula.hora_curta}`)
                      .join('  |  ')
                  : 'Nenhuma aula experimental hoje'
              }
              aoTocar={aoAbrirAgenda}
            />
            <CardAtencao
              icone="🏋️"
              titulo="Treinos vencendo ou vencidos"
              detalhe={`${kpis.kpi_validade.treinos.vencendo} vencendo · ${kpis.kpi_validade.treinos.vencido} vencido(s)`}
              aoTocar={aoAbrirAlunos}
            />
          </View>
        </Entrada>
        <Entrada atraso={170}>
          <Secao titulo="Métricas" />
          <View style={styles.metricas}>
            <GraficoAdmin
              titulo="Faturamento aprovado por mês (R$)"
              serie={dados.graficos?.faturamento_meses}
            />
            <GraficoAdmin
              titulo="Alunos por status"
              serie={dados.graficos?.alunos_status}
            />
          </View>
        </Entrada>
        <Entrada atraso={210}>
          <Secao
            titulo="Aulas de hoje"
            acao="Agenda"
            aoTocarAcao={aoAbrirAgenda}
          />
          {aulasHoje.length === 0 ? (
            <EstadoVazio
              titulo="Nenhuma aula hoje"
              texto="Aulas experimentais de hoje aparecem aqui."
              icone="📅"
            />
          ) : (
            aulasHoje.map((aula) => (
              <Card key={aula.id} style={styles.linhaCard}>
                <Avatar nome={aula.nome} tamanho={46} />
                <View style={styles.linhaTexto}>
                  <Text style={styles.linhaTitulo}>{aula.nome}</Text>
                  <Text style={ui.muted}>
                    {aula.hora_curta} · {aula.nome_instrutor}
                  </Text>
                </View>
                <Selo texto={aula.status_label} tom="neutro" />
              </Card>
            ))
          )}
        </Entrada>
      </Tela>
      <Dialogo
        dados={
          confirmando
            ? {
                titulo: 'Cobrar agora os vencidos?',
                mensagem:
                  'Dispara o ciclo de cobrança automática: Pix ' +
                  'vencidos são enviados, cartões recorrentes ' +
                  'vencidos são cobrados no cartão salvo e as ' +
                  'assinaturas são sincronizadas. O que entrar ' +
                  'soma no faturamento.',
                icone: '◆',
                textoConfirmar: 'Cobrar agora',
                aoConfirmar: () => {
                  setConfirmando(false);
                  void executar(() => api.adminDispararCobrancas());
                },
              }
            : dialogo
        }
        aoFechar={() => {
          setConfirmando(false);
          setDialogo(null);
        }}
        carregando={executando}
      />
    </>
  );
}

function formularioAluno(
  aluno: AlunoAdmin | null,
  vencimentoPadrao: number | null,
): Formulario {
  return {
    nome: aluno?.nome ?? '',
    sobrenome: aluno?.sobrenome ?? '',
    cpf: aluno?.documento ?? '',
    email: aluno?.email ?? '',
    telefone: aluno?.telefone ?? '',
    Cod_instrutor: aluno?.Cod_instrutor
      ? String(aluno.Cod_instrutor)
      : '',
    status: aluno ? (alunoAtivo(aluno) ? 'true' : 'false') : 'true',
    plano: aluno?.Cod_plano ? String(aluno.Cod_plano) : '',
    dia_vencimento: String(
      aluno?.dia_vencimento ?? vencimentoPadrao ?? '',
    ),
    data_nascimento: dataISOParaBR(aluno?.data_nascimento),
    sexo: aluno?.sexo ?? '',
    motivo_status: '',
  };
}

function FormularioAluno({
  dados,
  form,
  setForm,
  erros,
}: {
  dados: AdminInicio;
  form: Formulario;
  setForm: (form: Formulario) => void;
  erros: string[];
}) {
  const mudar = (campo: string) => (valor: string) =>
    setForm({ ...form, [campo]: valor });
  const ativo = form.status === 'true';
  return (
    <>
      <Campo
        rotulo="Nome"
        valor={form.nome ?? ''}
        aoMudar={mudar('nome')}
        obrigatorio
        erro={erros.includes('nome')}
      />
      <Campo
        rotulo="Sobrenome"
        valor={form.sobrenome ?? ''}
        aoMudar={mudar('sobrenome')}
      />
      <Campo
        rotulo="CPF"
        valor={form.cpf ?? ''}
        aoMudar={mudar('cpf')}
        teclado="numeric"
        placeholder="Somente números"
      />
      <Campo
        rotulo="E-mail"
        valor={form.email ?? ''}
        aoMudar={mudar('email')}
        teclado="email-address"
      />
      <Campo
        rotulo="Telefone"
        valor={form.telefone ?? ''}
        aoMudar={mudar('telefone')}
        teclado="phone-pad"
      />
      <Seletor
        rotulo="Status"
        valor={form.status ?? 'true'}
        aoMudar={mudar('status')}
        opcoes={[
          { id: 'true', rotulo: 'Ativo' },
          { id: 'false', rotulo: 'Inativo' },
        ]}
      />
      <Dropdown
        rotulo="Instrutor"
        valor={form.Cod_instrutor ?? ''}
        aoMudar={mudar('Cod_instrutor')}
        obrigatorio={ativo}
        erro={erros.includes('Cod_instrutor')}
        opcoes={[
          { id: '', rotulo: 'Sem instrutor' },
          ...dados.instrutores.map((i) => ({
            id: String(i.cod_instrutor),
            rotulo: i.nome_completo,
          })),
        ]}
      />
      <Dropdown
        rotulo="Plano"
        valor={form.plano ?? ''}
        aoMudar={mudar('plano')}
        obrigatorio={ativo}
        erro={erros.includes('plano')}
        opcoes={[
          { id: '', rotulo: 'Sem plano' },
          ...dados.planos.map((p) => ({
            id: String(p.id),
            rotulo: `${p.nome} · ${comReais(p.valor_mensal_fmt)}`,
          })),
        ]}
      />
      <Campo
        rotulo="Dia de vencimento (1 a 31)"
        valor={form.dia_vencimento ?? ''}
        aoMudar={mudar('dia_vencimento')}
        teclado="numeric"
        placeholder="Vazio usa o padrão da academia"
      />
      <Campo
        rotulo="Data de nascimento (dd/mm/aaaa)"
        valor={form.data_nascimento ?? ''}
        aoMudar={(valor) => mudar('data_nascimento')(mascaraDataBR(valor))}
        teclado="numeric"
        placeholder="10/01/2000"
        erro={erros.includes('data_nascimento')}
      />
      <Seletor
        rotulo="Sexo"
        valor={form.sexo ?? ''}
        aoMudar={mudar('sexo')}
        opcoes={[
          { id: '', rotulo: 'Não informar' },
          { id: 'M', rotulo: 'Masculino' },
          { id: 'F', rotulo: 'Feminino' },
        ]}
      />
    </>
  );
}

function obrigatoriosAluno(form: Formulario): string[] {
  const faltando: string[] = [];
  if (!form.nome?.trim()) faltando.push('nome');
  if (form.status === 'true') {
    if (!form.Cod_instrutor) faltando.push('Cod_instrutor');
    if (!form.plano) faltando.push('plano');
  }
  if (form.data_nascimento?.trim()
      && !dataBRParaISO(form.data_nascimento)) {
    faltando.push('data_nascimento');
  }
  return faltando;
}

function formularioInstrutor(
  instrutor: InstrutorAdmin | null,
): Formulario {
  return {
    nome: instrutor?.nome ?? '',
    sobrenome: instrutor?.sobrenome ?? '',
    num_confef: instrutor?.num_confef ?? '',
    telefone: instrutor?.telefone ?? '',
    email: instrutor?.email ?? '',
    funcao: instrutor?.funcao ?? '',
    status:
      instrutor?.status === true
        ? 'true'
        : instrutor?.status === false
          ? 'false'
          : '',
    motivo_status: '',
  };
}

export function AdminAlunosScreen({
  atalhoInicial = null,
  aoConsumirAtalho,
}: {
  atalhoInicial?: 'novo-aluno' | 'instrutor' | null;
  aoConsumirAtalho?: () => void;
} = {}) {
  const { dados, carregando, erro, recarregar, atualizando } =
    useAdminInicio();
  const { dialogo, setDialogo, executando, executar } =
    useAcaoAdmin(recarregar);
  const [segmento, setSegmento] = useState<'alunos' | 'instrutores'>(
    'alunos',
  );
  const [busca, setBusca] = useState('');
  const [filtroStatus, setFiltroStatus] = useState('todos');
  const [modalAluno, setModalAluno] = useState<{
    aluno: AlunoAdmin | null;
    form: Formulario;
    erros: string[];
  } | null>(null);
  const [modalInstrutor, setModalInstrutor] = useState<{
    instrutor: InstrutorAdmin | null;
    form: Formulario;
    erros: string[];
  } | null>(null);
  const [confirmacao, setConfirmacao] =
    useState<DialogoDados | null>(null);

  // Atalho do Inicio: abre o modal de cadastro uma unica vez.
  useEffect(() => {
    if (!dados || !atalhoInicial) return;
    if (atalhoInicial === 'novo-aluno') {
      setSegmento('alunos');
      setModalAluno({
        aluno: null,
        form: formularioAluno(null, dados.vencimento_padrao_dia),
        erros: [],
      });
    } else {
      setSegmento('instrutores');
      setModalInstrutor({
        instrutor: null,
        form: formularioInstrutor(null),
        erros: [],
      });
    }
    aoConsumirAtalho?.();
  }, [dados, atalhoInicial, aoConsumirAtalho]);

  if (carregando && !dados) return <Carregando />;
  if (!dados) {
    return (
      <Tela titulo="Alunos">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }

  const termo = busca.trim().toLowerCase();
  const alunos = dados.alunos.filter((aluno) => {
    if (
      termo &&
      !`${aluno.nome_completo} ${aluno.email ?? ''}`
        .toLowerCase()
        .includes(termo)
    ) {
      return false;
    }
    if (filtroStatus === 'ativos' && !alunoAtivo(aluno)) return false;
    if (filtroStatus === 'inativos' && alunoAtivo(aluno)) return false;
    return true;
  });
  const instrutores = dados.instrutores.filter(
    (instrutor) =>
      !termo ||
      `${instrutor.nome_completo} ${instrutor.email ?? ''}`
        .toLowerCase()
        .includes(termo),
  );

  function salvarAluno() {
    if (!modalAluno || !dados) return;
    const faltando = obrigatoriosAluno(modalAluno.form);
    if (faltando.length > 0) {
      setModalAluno({ ...modalAluno, erros: faltando });
      return;
    }
    const caminho = modalAluno.aluno
      ? `alunos/${modalAluno.aluno.cod_aluno}/editar/`
      : 'alunos/';
    void executar(
      () => api.adminAcao(caminho, {
        ...modalAluno.form,
        data_nascimento: modalAluno.form.data_nascimento?.trim()
          ? (dataBRParaISO(modalAluno.form.data_nascimento) ?? '')
          : '',
      }),
      () => setModalAluno(null),
    );
  }

  function salvarInstrutor() {
    if (!modalInstrutor) return;
    if (!modalInstrutor.form.nome?.trim()) {
      setModalInstrutor({ ...modalInstrutor, erros: ['nome'] });
      return;
    }
    const caminho = modalInstrutor.instrutor
      ? `instrutores/${modalInstrutor.instrutor.cod_instrutor}/editar/`
      : 'instrutores/';
    void executar(
      () => api.adminAcao(caminho, modalInstrutor.form),
      () => setModalInstrutor(null),
    );
  }

  return (
    <View style={styles.area}>
      <Tela
        titulo="Alunos"
        subtitulo={`${dados.kpis.alunos_ativos} ativo(s) · ${dados.instrutores.length} instrutor(es)`}
        atualizando={atualizando}
        aoAtualizar={() => void recarregar(true)}
      >
        <Segmentado
          valor={segmento}
          aoTrocar={setSegmento}
          opcoes={[
            { id: 'alunos', rotulo: 'Alunos' },
            { id: 'instrutores', rotulo: 'Instrutores' },
          ]}
        />
        <TextInput
          style={styles.busca}
          value={busca}
          onChangeText={setBusca}
          placeholder="Buscar por nome ou e-mail"
          placeholderTextColor={colors.mutedFraco}
          autoCapitalize="none"
        />
        {segmento === 'alunos' ? (
          <>
            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={styles.seletorLinha}
            >
              {[
                { id: 'todos', rotulo: 'Todos' },
                { id: 'ativos', rotulo: 'Ativos' },
                { id: 'inativos', rotulo: 'Inativos' },
              ].map((opcao) => (
                <Chip
                  key={opcao.id}
                  texto={opcao.rotulo}
                  ativo={filtroStatus === opcao.id}
                  aoTocar={() => setFiltroStatus(opcao.id)}
                />
              ))}
            </ScrollView>
            {alunos.length === 0 ? (
              <EstadoVazio
                titulo="Nenhum aluno aqui"
                texto="Toque em + Novo aluno para cadastrar o primeiro."
                icone="👥"
              />
            ) : (
              alunos.map((aluno) => (
                <Entrada key={aluno.cod_aluno}>
                  <Card style={styles.linhaCard}>
                    <Avatar
                      nome={aluno.nome_completo}
                      tamanho={50}
                      fotoUrl={aluno.foto_url}
                    />
                    <View style={styles.linhaTexto}>
                      <Text style={styles.linhaTitulo}>
                        {aluno.nome_completo}
                      </Text>
                      <Text style={ui.muted} numberOfLines={2}>
                        {[
                          aluno.plano_nome
                            ? `Plano ${aluno.plano_nome}`
                            : null,
                          aluno.nome_instrutor,
                          aluno.dia_vencimento_efetivo
                            ? `vence dia ${aluno.dia_vencimento_efetivo}`
                            : null,
                        ]
                          .filter(Boolean)
                          .join(' · ') || 'Sem plano/instrutor'}
                      </Text>
                      <View style={styles.selosLinha}>
                        <Selo
                          texto={alunoAtivo(aluno) ? 'Ativo' : 'Inativo'}
                          tom={alunoAtivo(aluno) ? 'verde' : 'neutro'}
                        />
                        {aluno.convite_status ? (
                          <Selo
                            texto={aluno.convite_status}
                            tom="neutro"
                          />
                        ) : null}
                      </View>
                    </View>
                  </Card>
                  <View style={styles.acoesLinha}>
                    <View style={styles.modalAcao}>
                      <Botao
                        texto="Editar"
                        variante="secundario"
                        aoTocar={() =>
                          setModalAluno({
                            aluno,
                            form: formularioAluno(
                              aluno,
                              dados.vencimento_padrao_dia,
                            ),
                            erros: [],
                          })}
                      />
                    </View>
                    <View style={styles.modalAcao}>
                      <Botao
                        texto="Convite"
                        variante="secundario"
                        aoTocar={() =>
                          void executar(() =>
                            api.adminAcao(
                              `convite/aluno/${aluno.cod_aluno}/`,
                              {},
                            ))}
                      />
                    </View>
                    <View style={styles.modalAcao}>
                      <Botao
                        texto="Excluir"
                        variante="perigo"
                        aoTocar={() =>
                          setConfirmacao({
                            titulo: 'Excluir aluno?',
                            mensagem: `${aluno.nome_completo} sai da academia. Essa ação não tem volta.`,
                            icone: '⚠',
                            perigo: true,
                            textoConfirmar: 'Excluir',
                            aoConfirmar: () => {
                              setConfirmacao(null);
                              void executar(() =>
                                api.adminAcao(
                                  `alunos/${aluno.cod_aluno}/excluir/`,
                                  {},
                                ));
                            },
                          })}
                      />
                    </View>
                  </View>
                </Entrada>
              ))
            )}
          </>
        ) : instrutores.length === 0 ? (
          <EstadoVazio
            titulo="Nenhum instrutor aqui"
            texto="Toque em + Novo instrutor para cadastrar."
            icone="🏋"
          />
        ) : (
          instrutores.map((instrutor) => (
            <Entrada key={instrutor.cod_instrutor}>
              <Card style={styles.linhaCard}>
                <Avatar
                  nome={instrutor.nome_completo}
                  tamanho={50}
                  fotoUrl={instrutor.foto_url}
                />
                <View style={styles.linhaTexto}>
                  <Text style={styles.linhaTitulo}>
                    {instrutor.nome_completo}
                  </Text>
                  <Text style={ui.muted} numberOfLines={2}>
                    {[
                      instrutor.funcao,
                      `${instrutor.total_alunos} aluno(s)`,
                      `${instrutor.total_avaliacoes} avaliação(ões)`,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </Text>
                  <View style={styles.selosLinha}>
                    <Selo
                      texto={
                        instrutor.status === true
                          ? 'Ativo'
                          : instrutor.status === false
                            ? 'Inativo'
                            : 'Status não informado'
                      }
                      tom={instrutor.status === true ? 'verde' : 'neutro'}
                    />
                    {instrutor.convite_status ? (
                      <Selo texto={instrutor.convite_status} tom="neutro" />
                    ) : null}
                  </View>
                </View>
              </Card>
              <View style={styles.acoesLinha}>
                <View style={styles.modalAcao}>
                  <Botao
                    texto="Editar"
                    variante="secundario"
                    aoTocar={() =>
                      setModalInstrutor({
                        instrutor,
                        form: formularioInstrutor(instrutor),
                        erros: [],
                      })}
                  />
                </View>
                <View style={styles.modalAcao}>
                  <Botao
                    texto="Convite"
                    variante="secundario"
                    aoTocar={() =>
                      void executar(() =>
                        api.adminAcao(
                          `convite/instrutor/${instrutor.cod_instrutor}/`,
                          {},
                        ))}
                  />
                </View>
                <View style={styles.modalAcao}>
                  <Botao
                    texto="Excluir"
                    variante="perigo"
                    aoTocar={() =>
                      setConfirmacao({
                        titulo: 'Excluir instrutor?',
                        mensagem: `${instrutor.nome_completo} sai da academia. Essa ação não tem volta.`,
                        icone: '⚠',
                        perigo: true,
                        textoConfirmar: 'Excluir',
                        aoConfirmar: () => {
                          setConfirmacao(null);
                          void executar(() =>
                            api.adminAcao(
                              `instrutores/${instrutor.cod_instrutor}/excluir/`,
                              {},
                            ));
                        },
                      })}
                  />
                </View>
              </View>
            </Entrada>
          ))
        )}
      </Tela>
      <Pressable
        style={styles.flutuante}
        accessibilityLabel={
          segmento === 'alunos' ? 'Novo aluno' : 'Novo instrutor'
        }
        onPress={() => {
          if (segmento === 'alunos') {
            setModalAluno({
              aluno: null,
              form: formularioAluno(null, dados.vencimento_padrao_dia),
              erros: [],
            });
          } else {
            setModalInstrutor({
              instrutor: null,
              form: formularioInstrutor(null),
              erros: [],
            });
          }
        }}
      >
        <Text style={styles.flutuanteTexto}>
          {segmento === 'alunos' ? '+ Novo aluno' : '+ Novo instrutor'}
        </Text>
      </Pressable>
      <ModalGestao
        titulo={modalAluno?.aluno ? 'Editar aluno' : 'Novo aluno'}
        aberto={modalAluno !== null}
        aoFechar={() => setModalAluno(null)}
        aoSalvar={salvarAluno}
        salvando={executando}
      >
        {modalAluno ? (
          <FormularioAluno
            dados={dados}
            form={modalAluno.form}
            erros={modalAluno.erros}
            setForm={(form) =>
              setModalAluno({ ...modalAluno, form, erros: [] })}
          />
        ) : null}
      </ModalGestao>
      <ModalGestao
        titulo={
          modalInstrutor?.instrutor ? 'Editar instrutor' : 'Novo instrutor'
        }
        aberto={modalInstrutor !== null}
        aoFechar={() => setModalInstrutor(null)}
        aoSalvar={salvarInstrutor}
        salvando={executando}
      >
        {modalInstrutor ? (
          <>
            <Campo
              rotulo="Nome"
              valor={modalInstrutor.form.nome ?? ''}
              obrigatorio
              erro={modalInstrutor.erros.includes('nome')}
              aoMudar={(valor) =>
                setModalInstrutor({
                  ...modalInstrutor,
                  erros: [],
                  form: { ...modalInstrutor.form, nome: valor },
                })}
            />
            {(
              [
                ['sobrenome', 'Sobrenome', 'default'],
                ['num_confef', 'CREF/CONFEF', 'default'],
                ['telefone', 'Telefone', 'phone-pad'],
                ['email', 'E-mail', 'email-address'],
                ['funcao', 'Função', 'default'],
              ] as const
            ).map(([campo, rotulo, teclado]) => (
              <Campo
                key={campo}
                rotulo={rotulo}
                teclado={teclado}
                valor={modalInstrutor.form[campo] ?? ''}
                aoMudar={(valor) =>
                  setModalInstrutor({
                    ...modalInstrutor,
                    form: { ...modalInstrutor.form, [campo]: valor },
                  })}
              />
            ))}
            <Seletor
              rotulo="Status"
              valor={modalInstrutor.form.status ?? ''}
              opcoes={[
                { id: '', rotulo: 'Manter atual' },
                { id: 'true', rotulo: 'Ativo' },
                { id: 'false', rotulo: 'Inativo' },
              ]}
              aoMudar={(valor) =>
                setModalInstrutor({
                  ...modalInstrutor,
                  form: { ...modalInstrutor.form, status: valor },
                })}
            />
          </>
        ) : null}
      </ModalGestao>
      <Dialogo
        dados={confirmacao ?? dialogo}
        aoFechar={() => {
          setConfirmacao(null);
          setDialogo(null);
        }}
        carregando={executando}
      />
    </View>
  );
}

export function AdminFinanceiroScreen() {
  const { dados, carregando, erro, recarregar, atualizando } =
    useAdminInicio();
  const { dialogo, setDialogo, executando, executar } =
    useAcaoAdmin(recarregar);
  const [confirmando, setConfirmando] = useState(false);

  if (carregando && !dados) return <Carregando />;
  if (!dados) {
    return (
      <Tela titulo="Financeiro">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }
  const financeiro = dados.financeiro;
  const acesso = dados.acesso;
  const kpis = dados.kpis;

  return (
    <>
      <Tela
        titulo="Financeiro"
        subtitulo="Recebimentos da sua academia"
        atualizando={atualizando}
        aoAtualizar={() => void recarregar(true)}
      >
        <Entrada>
          <Card destaque style={styles.faturamento}>
            <Text style={styles.faturamentoRotulo}>
              Faturamento aprovado
            </Text>
            <Text style={styles.faturamentoValor}>
              {comReais(kpis.faturamento_aprovado_fmt)}
            </Text>
            <Text style={ui.muted}>
              {kpis.qtd_aprovados} pagamento(s) aprovado(s) ·{' '}
              {comReais(kpis.mensalidades_pendentes_fmt)} pendente
              em {kpis.qtd_pendentes} mensalidade(s)
            </Text>
            <Botao
              texto="Cobrar agora os vencidos"
              carregando={executando}
              aoTocar={() => setConfirmando(true)}
            />
          </Card>
        </Entrada>
        {financeiro ? (
          <Entrada atraso={70}>
            <Secao titulo="Recebimento" />
            <Card>
              <Text style={styles.linhaTitulo}>
                {financeiro.gateway_rotulo ?? financeiro.gateway ?? ''}
              </Text>
              <Text style={ui.muted}>
                {financeiro.configurado
                  ? 'Conta conectada: o dinheiro cai na conta da academia.'
                  : 'Conta ainda não conectada. A conexão é feita no Financeiro do site, com as credenciais da academia.'}
              </Text>
              <View style={styles.selosLinha}>
                {(financeiro.metodos ?? []).map((metodo) => (
                  <Selo
                    key={metodo.nome}
                    texto={`${metodo.rotulo}: ${metodo.ativo ? 'ativo' : 'inativo'}`}
                    tom={metodo.ativo ? 'verde' : 'neutro'}
                  />
                ))}
              </View>
            </Card>
          </Entrada>
        ) : null}
        <Entrada atraso={140}>
          <Secao titulo="Cartões recorrentes" />
          {!financeiro || (financeiro.recorrencias ?? []).length === 0 ? (
            <EstadoVazio
              titulo="Nenhum cartão recorrente"
              texto="Quando um aluno autorizar o cartão, ele aparece aqui."
              icone="◆"
            />
          ) : (
            (financeiro.recorrencias ?? []).map((recorrencia) => (
              <Card
                key={recorrencia.assinatura_id ?? recorrencia.aluno_nome}
                style={styles.linhaCard}
              >
                <Avatar nome={recorrencia.aluno_nome ?? 'Aluno'} tamanho={46} />
                <View style={styles.linhaTexto}>
                  <Text style={styles.linhaTitulo}>
                    {recorrencia.aluno_nome ?? 'Aluno'}
                  </Text>
                  <Text style={ui.muted}>
                    {comReais(recorrencia.valor_fmt)}
                    {recorrencia.proxima_cobranca
                      ? ` · próxima ${formatarData(recorrencia.proxima_cobranca)}`
                      : ''}
                    {recorrencia.dia_vencimento
                      ? ` · vence dia ${recorrencia.dia_vencimento}`
                      : ''}
                  </Text>
                </View>
                <Selo texto={recorrencia.status_label ?? recorrencia.status ?? ''} tom="neutro" />
              </Card>
            ))
          )}
        </Entrada>
        <Entrada atraso={210}>
          <Secao titulo="Inadimplência" />
          {!financeiro ||
          ((financeiro.inadimplencia?.cobrancas ?? []).length === 0 &&
            (financeiro.inadimplencia?.assinaturas ?? []).length === 0) ? (
            <EstadoVazio
              titulo="Nada vencido"
              texto="Cobranças e cartões vencidos aparecem aqui."
              icone="✓"
            />
          ) : (
            <>
              {(financeiro.inadimplencia?.cobrancas ?? []).map((cobranca) => (
                <Card key={cobranca.id} style={styles.linhaCard}>
                  <Avatar nome={cobranca.aluno_nome ?? 'Aluno'} tamanho={46} />
                  <View style={styles.linhaTexto}>
                    <Text style={styles.linhaTitulo}>
                      {cobranca.aluno_nome ?? 'Aluno'}
                    </Text>
                    <Text style={ui.muted}>
                      {comReais(cobranca.valor_fmt)}
                      {cobranca.vencimento
                        ? ` · venceu ${formatarData(cobranca.vencimento)}`
                        : ''}
                    </Text>
                  </View>
                  <Selo texto="Vencida" tom="vermelho" />
                </Card>
              ))}
              {(financeiro.inadimplencia?.assinaturas ?? []).map((assinatura) => (
                <Card
                  key={assinatura.assinatura_id ?? assinatura.aluno_nome}
                  style={styles.linhaCard}
                >
                  <Avatar nome={assinatura.aluno_nome ?? 'Aluno'} tamanho={46} />
                  <View style={styles.linhaTexto}>
                    <Text style={styles.linhaTitulo}>
                      {assinatura.aluno_nome ?? 'Aluno'}
                    </Text>
                    <Text style={ui.muted}>
                      {comReais(assinatura.valor_fmt)} · cartão
                      recorrente
                    </Text>
                  </View>
                  <Selo texto={assinatura.status_label ?? assinatura.status ?? ''} tom="vermelho" />
                </Card>
              ))}
            </>
          )}
        </Entrada>
        <Entrada atraso={280}>
          <Secao titulo="Pagamentos recentes" />
          {dados.pagamentos_recentes.length === 0 ? (
            <EstadoVazio
              titulo="Nenhum pagamento ainda"
              texto="Pagamentos aprovados e pendentes aparecem aqui."
              icone="◆"
            />
          ) : (
            dados.pagamentos_recentes.map((pagamento, i) => (
              <Card key={i} style={styles.linhaCard}>
                <Avatar nome={pagamento.aluno_nome ?? 'Aluno'} tamanho={46} />
                <View style={styles.linhaTexto}>
                  <Text style={styles.linhaTitulo}>
                    {pagamento.aluno_nome ?? 'Aluno'}
                  </Text>
                  <Text style={ui.muted}>
                    {comReais(pagamento.valor_fmt)}
                    {pagamento.metodo ? ` · ${pagamento.metodo}` : ''}
                    {pagamento.criado_em
                      ? ` · ${formatarDataHora(pagamento.criado_em)}`
                      : ''}
                  </Text>
                </View>
                <Selo
                  texto={
                    pagamento.status === 'approved'
                      ? 'Aprovado'
                      : pagamento.status
                  }
                  tom={
                    pagamento.status === 'approved' ? 'verde' : 'neutro'
                  }
                />
              </Card>
            ))
          )}
        </Entrada>
      </Tela>
      <Dialogo
        dados={
          confirmando
            ? {
                titulo: 'Cobrar agora os vencidos?',
                mensagem:
                  'Dispara o ciclo de cobrança automática: Pix ' +
                  'vencidos são enviados, cartões recorrentes ' +
                  'vencidos são cobrados no cartão salvo e as ' +
                  'assinaturas são sincronizadas. O que entrar ' +
                  'soma no faturamento.',
                icone: '◆',
                textoConfirmar: 'Cobrar agora',
                aoConfirmar: () => {
                  setConfirmando(false);
                  void executar(() => api.adminDispararCobrancas());
                },
              }
            : dialogo
        }
        aoFechar={() => {
          setConfirmando(false);
          setDialogo(null);
        }}
        carregando={executando}
      />
    </>
  );
}

const DIAS_SEMANA = ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb'];

function diasDaSemana(): { iso: string; rotulo: string; dia: number }[] {
  const hoje = new Date();
  const domingo = new Date(hoje);
  domingo.setDate(hoje.getDate() - hoje.getDay());
  return DIAS_SEMANA.map((rotulo, i) => {
    const data = new Date(domingo);
    data.setDate(domingo.getDate() + i);
    return {
      iso: data.toISOString().slice(0, 10),
      rotulo,
      dia: data.getDate(),
    };
  });
}

export function AdminAgendaScreen({
  atalhoInicial = null,
  aoConsumirAtalho,
}: {
  atalhoInicial?: 'agendar' | null;
  aoConsumirAtalho?: () => void;
} = {}) {
  const { dados, carregando, erro, recarregar, atualizando } =
    useAdminInicio();
  const { dialogo, setDialogo, executando, executar } =
    useAcaoAdmin(recarregar);
  const hojeIso = new Date().toISOString().slice(0, 10);
  const [diaSelecionado, setDiaSelecionado] = useState<string | null>(
    hojeIso,
  );
  const [modalAula, setModalAula] = useState<{
    form: Formulario;
    erros: string[];
  } | null>(null);
  const [modalConverter, setModalConverter] = useState<{
    aula: AulaAdmin;
    form: Formulario;
    erros: string[];
  } | null>(null);

  // Atalho do Inicio: abre o modal de agendar uma unica vez.
  useEffect(() => {
    if (!dados || atalhoInicial !== 'agendar') return;
    setModalAula({
      erros: [],
      form: {
        nome: '',
        telefone: '',
        email: '',
        tipo: 'experimental',
        cod_instrutor: '',
        cod_plano_interesse: '',
        data_aula: dataISOParaBR(hojeIso),
        hora_aula: '',
        objetivo: '',
        observacoes: '',
      },
    });
    aoConsumirAtalho?.();
  }, [dados, atalhoInicial, aoConsumirAtalho, hojeIso]);

  if (carregando && !dados) return <Carregando />;
  if (!dados) {
    return (
      <Tela titulo="Agenda">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }

  const aulas = diaSelecionado
    ? dados.agenda.filter((aula) => aula.data_aula === diaSelecionado)
    : dados.agenda;

  function salvarAula() {
    if (!modalAula) return;
    const faltando = ['nome', 'telefone', 'cod_instrutor', 'data_aula']
      .filter((campo) => !modalAula.form[campo]?.trim());
    if (modalAula.form.data_aula?.trim()
        && !dataBRParaISO(modalAula.form.data_aula)
        && !faltando.includes('data_aula')) {
      faltando.push('data_aula');
    }
    if (faltando.length > 0) {
      setModalAula({ ...modalAula, erros: faltando });
      return;
    }
    void executar(
      () => api.adminAcao('agenda/', {
        ...modalAula.form,
        data_aula: dataBRParaISO(modalAula.form.data_aula ?? '') ?? '',
      }),
      () => setModalAula(null),
    );
  }

  function salvarConversao() {
    if (!modalConverter) return;
    const faltando = obrigatoriosAluno(modalConverter.form);
    if (faltando.length > 0) {
      setModalConverter({ ...modalConverter, erros: faltando });
      return;
    }
    void executar(
      () =>
        api.adminAcao(
          `agenda/${modalConverter.aula.id}/converter/`,
          {
            ...modalConverter.form,
            data_nascimento:
              modalConverter.form.data_nascimento?.trim()
                ? (dataBRParaISO(
                    modalConverter.form.data_nascimento) ?? '')
                : '',
          },
        ),
      () => setModalConverter(null),
    );
  }

  return (
    <View style={styles.area}>
      <Tela
        titulo="Agenda"
        subtitulo="Aulas experimentais"
        atualizando={atualizando}
        aoAtualizar={() => void recarregar(true)}
      >
        <Entrada>
          <View style={styles.semana}>
            {diasDaSemana().map((dia) => {
              const ativo = diaSelecionado === dia.iso;
              return (
                <Pressable
                  key={dia.iso}
                  style={[
                    styles.diaSemana,
                    ativo && styles.diaSemanaAtivo,
                    dia.iso === hojeIso && styles.diaSemanaHoje,
                  ]}
                  accessibilityLabel={`${dia.rotulo} ${dia.dia}`}
                  onPress={() =>
                    setDiaSelecionado(ativo ? null : dia.iso)}
                >
                  <Text
                    style={[
                      styles.diaSemanaRotulo,
                      ativo && styles.diaSemanaTextoAtivo,
                    ]}
                  >
                    {dia.rotulo}
                  </Text>
                  <Text
                    style={[
                      styles.diaSemanaNumero,
                      ativo && styles.diaSemanaTextoAtivo,
                    ]}
                  >
                    {dia.dia}
                  </Text>
                </Pressable>
              );
            })}
          </View>
          <Text style={ui.muted}>
            {diaSelecionado
              ? 'Mostrando o dia escolhido. Toque de novo para ver todas.'
              : 'Mostrando todas as aulas.'}
          </Text>
        </Entrada>
        {!dados.agenda_disponivel ? (
          <EstadoVazio
            titulo="Agenda indisponível"
            texto="O módulo de aulas experimentais não está ativo nesta academia."
            icone="📅"
          />
        ) : aulas.length === 0 ? (
          <EstadoVazio
            titulo="Nenhuma aula aqui"
            texto="Toque em Agendar aula para marcar uma experimental."
            icone="📅"
          />
        ) : (
          aulas.map((aula) => (
            <Entrada key={aula.id}>
              <Card style={styles.linhaCard}>
                <Avatar nome={aula.nome} tamanho={50} />
                <View style={styles.linhaTexto}>
                  <Text style={styles.linhaTitulo}>{aula.nome}</Text>
                  <Text style={ui.muted} numberOfLines={2}>
                    {aula.data_br} · {aula.hora_curta} ·{' '}
                    {aula.nome_instrutor}
                    {aula.plano_nome
                      ? ` · interesse: ${aula.plano_nome}`
                      : ''}
                  </Text>
                  <View style={styles.selosLinha}>
                    <Selo texto={aula.status_label} tom="neutro" />
                    <Selo texto={aula.tipo_label} tom="neutro" />
                  </View>
                </View>
              </Card>
              <View style={styles.acoesLinha}>
                <View style={styles.modalAcao}>
                  <Botao
                    texto="Presença"
                    variante="secundario"
                    aoTocar={() =>
                      void executar(() =>
                        api.adminAcao(`agenda/${aula.id}/presenca/`, {
                          resultado: 'compareceu',
                        }))}
                  />
                </View>
                <View style={styles.modalAcao}>
                  <Botao
                    texto="Falta"
                    variante="secundario"
                    aoTocar={() =>
                      void executar(() =>
                        api.adminAcao(`agenda/${aula.id}/presenca/`, {
                          resultado: 'faltou',
                        }))}
                  />
                </View>
                {aula.pode_converter ? (
                  <View style={styles.modalAcao}>
                    <Botao
                      texto="Virar aluno"
                      aoTocar={() =>
                        setModalConverter({
                          aula,
                          erros: [],
                          form: {
                            ...formularioAluno(
                              null,
                              dados.vencimento_padrao_dia,
                            ),
                            nome: aula.nome.split(' ')[0] ?? aula.nome,
                            sobrenome: aula.nome
                              .split(' ')
                              .slice(1)
                              .join(' '),
                            email: aula.email,
                            telefone: aula.telefone,
                            Cod_instrutor: aula.cod_instrutor
                              ? String(aula.cod_instrutor)
                              : '',
                            plano: aula.cod_plano_interesse
                              ? String(aula.cod_plano_interesse)
                              : '',
                            objetivo: aula.objetivo,
                          },
                        })}
                    />
                  </View>
                ) : null}
              </View>
            </Entrada>
          ))
        )}
      </Tela>
      <Pressable
        style={styles.flutuante}
        accessibilityLabel="Agendar aula"
        onPress={() =>
          setModalAula({
            erros: [],
            form: {
              nome: '',
              telefone: '',
              email: '',
              tipo: 'experimental',
              cod_instrutor: '',
              cod_plano_interesse: '',
              data_aula: dataISOParaBR(diaSelecionado ?? hojeIso),
              hora_aula: '',
              objetivo: '',
              observacoes: '',
            },
          })}
      >
        <Text style={styles.flutuanteTexto}>+ Agendar aula</Text>
      </Pressable>
      <ModalGestao
        titulo="Agendar aula experimental"
        aberto={modalAula !== null}
        aoFechar={() => setModalAula(null)}
        aoSalvar={salvarAula}
        salvando={executando}
        textoSalvar="Agendar"
      >
        {modalAula ? (
          <>
            <Campo
              rotulo="Nome"
              obrigatorio
              erro={modalAula.erros.includes('nome')}
              valor={modalAula.form.nome ?? ''}
              aoMudar={(valor) =>
                setModalAula({
                  ...modalAula,
                  erros: [],
                  form: { ...modalAula.form, nome: valor },
                })}
            />
            <Campo
              rotulo="Telefone"
              obrigatorio
              teclado="phone-pad"
              erro={modalAula.erros.includes('telefone')}
              valor={modalAula.form.telefone ?? ''}
              aoMudar={(valor) =>
                setModalAula({
                  ...modalAula,
                  erros: [],
                  form: { ...modalAula.form, telefone: valor },
                })}
            />
            <Campo
              rotulo="E-mail"
              teclado="email-address"
              valor={modalAula.form.email ?? ''}
              aoMudar={(valor) =>
                setModalAula({
                  ...modalAula,
                  form: { ...modalAula.form, email: valor },
                })}
            />
            <Dropdown
              rotulo="Instrutor"
              obrigatorio
              erro={modalAula.erros.includes('cod_instrutor')}
              valor={modalAula.form.cod_instrutor ?? ''}
              opcoes={dados.instrutores.map((i) => ({
                id: String(i.cod_instrutor),
                rotulo: i.nome_completo,
              }))}
              aoMudar={(valor) =>
                setModalAula({
                  ...modalAula,
                  erros: [],
                  form: { ...modalAula.form, cod_instrutor: valor },
                })}
            />
            <Dropdown
              rotulo="Plano de interesse"
              valor={modalAula.form.cod_plano_interesse ?? ''}
              opcoes={[
                { id: '', rotulo: 'Sem plano' },
                ...dados.planos.map((p) => ({
                  id: String(p.id),
                  rotulo: p.nome,
                })),
              ]}
              aoMudar={(valor) =>
                setModalAula({
                  ...modalAula,
                  form: {
                    ...modalAula.form,
                    cod_plano_interesse: valor,
                  },
                })}
            />
            <Campo
              rotulo="Data (dd/mm/aaaa)"
              obrigatorio
              erro={modalAula.erros.includes('data_aula')}
              valor={modalAula.form.data_aula ?? ''}
              aoMudar={(valor) =>
                setModalAula({
                  ...modalAula,
                  erros: [],
                  form: { ...modalAula.form, data_aula: mascaraDataBR(valor) },
                })}
            />
            <Campo
              rotulo="Hora (hh:mm)"
              valor={modalAula.form.hora_aula ?? ''}
              placeholder="18:30"
              aoMudar={(valor) =>
                setModalAula({
                  ...modalAula,
                  form: { ...modalAula.form, hora_aula: valor },
                })}
            />
            <Campo
              rotulo="Objetivo"
              valor={modalAula.form.objetivo ?? ''}
              aoMudar={(valor) =>
                setModalAula({
                  ...modalAula,
                  form: { ...modalAula.form, objetivo: valor },
                })}
            />
          </>
        ) : null}
      </ModalGestao>
      <ModalGestao
        titulo="Converter em aluno"
        aberto={modalConverter !== null}
        aoFechar={() => setModalConverter(null)}
        aoSalvar={salvarConversao}
        salvando={executando}
        textoSalvar="Converter"
      >
        {modalConverter ? (
          <FormularioAluno
            dados={dados}
            form={modalConverter.form}
            erros={modalConverter.erros}
            setForm={(form) =>
              setModalConverter({ ...modalConverter, form, erros: [] })}
          />
        ) : null}
      </ModalGestao>
      <Dialogo
        dados={dialogo}
        aoFechar={() => setDialogo(null)}
        carregando={executando}
      />
    </View>
  );
}

function LinhaMenuAdmin({
  icone,
  titulo,
  detalhe,
  selo,
  aoTocar,
}: {
  icone: string;
  titulo: string;
  detalhe?: string;
  selo?: string;
  aoTocar?: () => void;
}) {
  return (
    <Pressionavel aoTocar={aoTocar}>
      <View style={styles.linhaMenu}>
        <View style={styles.linhaIcone}>
          <Text style={styles.linhaIconeTexto}>{icone}</Text>
        </View>
        <View style={styles.linhaTexto}>
          <Text style={styles.linhaTitulo}>{titulo}</Text>
          {detalhe ? <Text style={ui.muted}>{detalhe}</Text> : null}
        </View>
        {selo ? (
          <View style={styles.seloMenu}>
            <Text style={styles.seloMenuTexto}>{selo}</Text>
          </View>
        ) : null}
        <Text style={styles.seta}>›</Text>
      </View>
    </Pressionavel>
  );
}

type ModalMais =
  | 'planos'
  | 'relatorio'
  | 'importacao'
  | 'gateway'
  | 'acesso'
  | 'assinatura'
  | 'privacidade'
  | 'configuracao'
  | null;

function LinhaValor({
  rotulo,
  valor,
  verde = false,
}: {
  rotulo: string;
  valor: string;
  verde?: boolean;
}) {
  return (
    <View style={styles.linhaValor}>
      <Text style={ui.muted}>{rotulo}</Text>
      <Text
        style={[
          styles.linhaValorTexto,
          verde && styles.linhaValorVerde,
        ]}
      >
        {valor}
      </Text>
    </View>
  );
}

/**
 * Aba Mais conforme a previa aprovada: 9 opcoes em 3 grupos
 * sem titulo de secao, cada uma abrindo modal centralizado
 * com dados reais da academia.
 */
export function AdminMaisScreen({
  aoAbrirMeusDados,
  aoAbrirAvisos,
  modalInicial = null,
  aoConsumirAtalho,
}: {
  aoAbrirMeusDados: () => void;
  aoAbrirAvisos: () => void;
  modalInicial?: 'planos' | 'relatorio' | 'importacao' | 'assinatura' | null;
  aoConsumirAtalho?: () => void;
}) {
  const { dados, carregando, erro, recarregar, atualizando } =
    useAdminInicio();
  const { sair } = useAuth();
  const { dialogo, setDialogo, executando, executar } =
    useAcaoAdmin(recarregar);
  const [modal, setModal] = useState<ModalMais>(null);

  // Atalho do Inicio: abre o modal pedido uma unica vez.
  useEffect(() => {
    if (!dados || !modalInicial) return;
    setModal(modalInicial);
    aoConsumirAtalho?.();
  }, [dados, modalInicial, aoConsumirAtalho]);

  const [modalPlano, setModalPlano] = useState<{
    plano: PlanoAdmin | null;
    form: Formulario;
    erros: string[];
  } | null>(null);
  const [periodo, setPeriodo] = useState('mes');
  const [arquivo, setArquivo] = useState<{
    uri: string; nome: string; tamanho?: number;
  } | null>(null);
  const [erroArquivo, setErroArquivo] = useState(false);
  const [previa, setPrevia] =
    useState<PreviaImportacaoAdmin | null>(null);
  const [conferindo, setConferindo] = useState(false);
  const [formGateway, setFormGateway] = useState<Formulario>({});
  const [formAcesso, setFormAcesso] = useState<Formulario>({});
  const [regrasAcesso, setRegrasAcesso] =
    useState<Record<string, boolean>>({});
  const [simIdentificador, setSimIdentificador] = useState('');
  const [simResultado, setSimResultado] = useState('');
  const [metodosGateway, setMetodosGateway] =
    useState<Record<string, boolean>>({});
  const [biometria, setBiometria] = useState(false);
  const [biometriaDisponivel, setBiometriaDisponivel] =
    useState(false);
  const [push, setPush] = useState(estadoPush());
  const [verificandoPush, setVerificandoPush] = useState(false);
  const [saindo, setSaindo] = useState(false);
  const [confirmacao, setConfirmacao] =
    useState<DialogoDados | null>(null);

  useEffect(() => {
    (async () => {
      const [salva, temHardware, temCadastro] = await Promise.all([
        SecureStore.getItemAsync(CHAVE_BIOMETRIA),
        LocalAuthentication.hasHardwareAsync(),
        LocalAuthentication.isEnrolledAsync(),
      ]);
      setBiometria(salva === '1');
      setBiometriaDisponivel(temHardware && temCadastro);
    })();
  }, []);

  async function alternarBiometria(ativar: boolean) {
    if (ativar) {
      const resultado =
        await LocalAuthentication.authenticateAsync({
          promptMessage:
            'Confirmar para ativar o desbloqueio por biometria',
          cancelLabel: 'Cancelar',
        });
      if (!resultado.success) return;
    }
    await SecureStore.setItemAsync(
      CHAVE_BIOMETRIA,
      ativar ? '1' : '0',
    );
    setBiometria(ativar);
  }

  if (carregando && !dados) return <Carregando />;
  if (!dados) {
    return (
      <Tela titulo="Mais">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }
  const assinatura = dados.assinatura;
  const financeiro = dados.financeiro;
  const acesso = dados.acesso;
  const kpis = dados.kpis;
  const academia = dados.admin.academia_nome || 'Sua academia';
  const gatewayAtual = formGateway.gateway || financeiro?.gateway || '';
  const camposGateway = CAMPOS_POR_GATEWAY[gatewayAtual]
    ?? (CAMPOS_POR_GATEWAY.mercadopago as
      (typeof CAMPOS_POR_GATEWAY)[string]);
  const urlWebhookGateway = (financeiro?.urls_webhook ?? [])
    .find((item) => item.nome === gatewayAtual);

  function abrirGateway() {
    // Formulario nasce do que esta salvo no servidor; segredo
    // salvo nunca volta para a tela (campo vazio mantem).
    setFormGateway({
      gateway: financeiro?.gateway ?? 'mercadopago',
      access_token: '',
      public_key: financeiro?.public_key ?? '',
      webhook_secret: '',
      chave_pix: financeiro?.chave_pix ?? '',
      nome_recebedor: financeiro?.nome_recebedor ?? '',
      cidade_recebedor: financeiro?.cidade_recebedor ?? '',
    });
    setMetodosGateway(Object.fromEntries(
      (financeiro?.metodos ?? []).map(
        (metodo) => [metodo.nome, metodo.ativo])));
    setModal('gateway');
  }

  function gatewayAlterado(): boolean {
    if (!financeiro) return true;
    const salvo: Formulario = {
      gateway: financeiro.gateway,
      public_key: financeiro.public_key,
      chave_pix: financeiro.chave_pix,
      nome_recebedor: financeiro.nome_recebedor,
      cidade_recebedor: financeiro.cidade_recebedor,
    };
    if (Object.entries(salvo).some(
      ([campo, valor]) => (formGateway[campo] ?? '') !== valor)) {
      return true;
    }
    if (formGateway.access_token || formGateway.webhook_secret) {
      return true;
    }
    return financeiro.metodos.some(
      (metodo) => Boolean(metodosGateway[metodo.nome]) !== metodo.ativo);
  }

  function testarGateway() {
    if (gatewayAlterado()) {
      setDialogo({
        titulo: 'Salve primeiro',
        mensagem:
          'Você alterou campos ainda não salvos. Toque em ' +
          'Salvar financeiro e depois em Testar conexão, para ' +
          'o teste provar a conta que você configurou.',
        icone: '⚠',
        somenteOk: true,
        textoConfirmar: 'Entendi',
      });
      return;
    }
    void executar(() => api.adminTestarConexaoGateway());
  }

  function abrirAcesso() {
    setFormAcesso({
      modo: acesso?.modo ?? 'rede',
      catraca_host: acesso?.catraca_host ?? '',
      catraca_porta: String(acesso?.catraca_porta ?? ''),
      rele_pulso_ms: String(acesso?.rele_pulso_ms ?? 500),
      rele_canal: String(acesso?.rele_canal ?? 1),
      sincronizacao_url: acesso?.sincronizacao_url ?? '',
      carencia_dias: String(acesso?.carencia_dias ?? 5),
      offline: acesso?.offline ?? 'ultima_lista',
    });
    setRegrasAcesso({
      ativo: Boolean(acesso?.ativo),
      bloquear_inadimplente: acesso?.bloquear_inadimplente ?? true,
      permitir_experimental: acesso?.permitir_experimental ?? true,
      anti_passback: Boolean(acesso?.anti_passback),
      gerar_chave: false,
    });
    setSimResultado('');
    setModal('acesso');
  }

  function salvarAcesso() {
    void (async () => {
      let chaveNova = '';
      const ok = await executar(
        async () => {
          const resposta = await api.adminSalvarAcesso({
            ...formAcesso,
            ...regrasAcesso,
          });
          chaveNova = resposta.chave_nova;
          return resposta;
        },
        () => setModal(null),
      );
      if (ok && chaveNova) {
        setDialogo({
          titulo: 'Chave do conector',
          mensagem:
            'Mostrada uma única vez. Cole no conector da ' +
            'recepção:\n\n' + chaveNova,
          icone: '✓',
          somenteOk: true,
          textoConfirmar: 'Copiar e fechar',
          aoConfirmar: () => {
            void Clipboard.setStringAsync(chaveNova);
            setDialogo(null);
          },
        });
      }
    })();
  }

  function simularAcesso() {
    if (!simIdentificador.trim()) {
      setSimResultado(
        'Informe código, CPF ou e-mail para simular.');
      return;
    }
    void (async () => {
      try {
        const resposta = await api.adminSimularAcesso({
          identificador: simIdentificador.trim(),
          direcao: 'entrada',
        });
        setSimResultado(
          (resposta.liberado ? 'Liberado' : 'Bloqueado') +
            (resposta.nome ? ` · ${resposta.nome}` : '') +
            ` — ${resposta.motivo}`);
        await recarregar(true);
      } catch (e) {
        setSimResultado(
          e instanceof Error ? e.message : 'Tente de novo.');
      }
    })();
  }

  async function escolherArquivo() {
    const resultado = await DocumentPicker.getDocumentAsync({
      type: [
        'text/csv',
        'text/comma-separated-values',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'application/vnd.ms-excel',
      ],
      copyToCacheDirectory: true,
      multiple: false,
    });
    const escolhido = resultado.assets?.[0];
    if (resultado.canceled || !escolhido) return;
    setArquivo({
      uri: escolhido.uri,
      nome: escolhido.name,
      tamanho: escolhido.size,
    });
    setErroArquivo(false);
    setPrevia(null);
  }

  async function conferirImportacao() {
    if (!arquivo) {
      setErroArquivo(true);
      return;
    }
    if (previa && (previa.previa.resumo.erros ?? 0) === 0) {
      void executar(
        () => api.adminImportacaoConfirmar(previa.token_previa),
        () => {
          setModal(null);
          setArquivo(null);
          setPrevia(null);
        });
      return;
    }
    setConferindo(true);
    try {
      setPrevia(await api.adminImportacaoPrevia(
        arquivo.uri, arquivo.nome));
    } catch (e) {
      setDialogo({
        titulo: 'Não deu para conferir',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠',
        somenteOk: true,
        textoConfirmar: 'Entendi',
      });
    } finally {
      setConferindo(false);
    }
  }

  function salvarPlano() {
    if (!modalPlano) return;
    const faltando = ['nome', 'valor_mensal'].filter(
      (campo) => !modalPlano.form[campo]?.trim(),
    );
    if (faltando.length > 0) {
      setModalPlano({ ...modalPlano, erros: faltando });
      return;
    }
    void executar(
      () =>
        api.adminAcao('planos/', {
          ...modalPlano.form,
          plano_id: modalPlano.plano ? modalPlano.plano.id : '',
        }),
      () => setModalPlano(null),
    );
  }

  const grupo1 = (
    <Card style={styles.menu}>
      <LinhaMenuAdmin
        icone="▦"
        titulo="Planos"
        detalhe="Mensal, trimestral e anual da academia"
        aoTocar={() => setModal('planos')}
      />
      <View style={styles.divisor} />
      <LinhaMenuAdmin
        icone="▤"
        titulo="Relatório"
        detalhe="Métricas, carga dos instrutores e presença"
        aoTocar={() => setModal('relatorio')}
      />
      <View style={styles.divisor} />
      <LinhaMenuAdmin
        icone="⇩"
        titulo="Importação"
        detalhe="Trazer alunos de planilha ou de outro sistema"
        aoTocar={() => setModal('importacao')}
      />
      <View style={styles.divisor} />
      <LinhaMenuAdmin
        icone="⌂"
        titulo="Financeiro · gateway"
        detalhe={
          financeiro?.configurado
            ? `${financeiro.gateway_rotulo ?? financeiro.gateway} conectado à conta da academia`
            : 'Conectar a conta da academia para receber'
        }
        aoTocar={abrirGateway}
      />
      <View style={styles.divisor} />
      <LinhaMenuAdmin
        icone="⇥"
        titulo="Acesso · catraca"
        detalhe={
          acesso?.ativo
            ? 'Controle de acesso ligado'
            : 'Catraca, relé ou QR da recepção'
        }
        aoTocar={abrirAcesso}
      />
    </Card>
  );

  const grupo2 = (
    <Card style={styles.menu}>
      <LinhaMenuAdmin
        icone="★"
        titulo="Assinatura WayGym"
        detalhe={
          assinatura
            ? `Plano ${assinatura.plano_saas}${
                assinatura.periodo_fim
                  ? ` · renova em ${formatarData(assinatura.periodo_fim)}`
                  : assinatura.trial_termina_em
                    ? ` · teste grátis até ${formatarData(assinatura.trial_termina_em)}`
                    : ''
              }`
            : 'Assinatura da academia'
        }
        aoTocar={() => setModal('assinatura')}
      />
      <View style={styles.divisor} />
      <LinhaMenuAdmin
        icone="⛨"
        titulo="Privacidade"
        detalhe="Quem vê o quê, por papel"
        aoTocar={() => setModal('privacidade')}
      />
      <View style={styles.divisor} />
      <LinhaMenuAdmin
        icone="⚙"
        titulo="Configuração"
        detalhe="Conferência, notificações e conta"
        aoTocar={() => setModal('configuracao')}
      />
      <View style={styles.divisor} />
      <LinhaMenuAdmin
        icone="◎"
        titulo="Meus dados"
        detalhe="Foto, nome e contato do administrador"
        aoTocar={aoAbrirMeusDados}
      />
    </Card>
  );

  return (
    <>
      <Tela
        titulo="Mais"
        atualizando={atualizando}
        aoAtualizar={() => void recarregar(true)}
      >
        <Entrada>{grupo1}</Entrada>
        <Entrada atraso={70}>{grupo2}</Entrada>
        <Entrada atraso={140}>
          <Card style={styles.menu}>
            <LinhaMenuAdmin
              icone="⇥"
              titulo="Sair"
              detalhe="Encerrar a sessão neste aparelho"
              aoTocar={() =>
                setConfirmacao({
                  titulo: 'Sair do app?',
                  mensagem:
                    'Você volta para a tela de login neste aparelho.',
                  icone: '⇥',
                  textoCancelar: 'Cancelar',
                  textoConfirmar: 'Sair',
                  aoConfirmar: () => {
                    setConfirmacao(null);
                    setSaindo(true);
                    void sair().finally(() => setSaindo(false));
                  },
                })
              }
            />
          </Card>
          <Text style={styles.rodape}>
            WayGym · app do administrador{'\n'}v
            {Constants.expoConfig?.version ?? '1.0.21'}
          </Text>
        </Entrada>
      </Tela>

      <ModalGestao
        kicker={`${academia} · Planos`}
        titulo="Planos da academia"
        aberto={modal === 'planos'}
        aoFechar={() => setModal(null)}
        aoSalvar={() => {
          setModal(null);
          setModalPlano({
            plano: null,
            erros: [],
            form: { nome: '', valor_mensal: '', matricula: '' },
          });
        }}
        salvando={false}
        textoSalvar="Novo plano"
        textoCancelar="Fechar"
      >
        <Text style={ui.muted}>
          Valor mensal e matrícula que alimentam o Pix e o cartão.
          Toque num plano para editar.
        </Text>
        {dados.planos.length === 0 ? (
          <Text style={ui.muted}>Nenhum plano cadastrado ainda.</Text>
        ) : (
          dados.planos.map((plano) => (
            <Pressable
              key={plano.id}
              onPress={() => {
                setModal(null);
                setModalPlano({
                  plano,
                  erros: [],
                  form: {
                    nome: plano.nome,
                    valor_mensal: String(plano.valor_mensal ?? ''),
                    matricula: String(plano.matricula ?? ''),
                  },
                });
              }}
            >
              <LinhaValor
                rotulo={plano.nome}
                valor={`${comReais(plano.valor_mensal_fmt)}/mês${
                  plano.matricula_fmt
                    ? ` · matrícula ${comReais(plano.matricula_fmt)}`
                    : ''
                }`}
              />
            </Pressable>
          ))
        )}
      </ModalGestao>

      <ModalGestao
        kicker={`${academia} · Relatório`}
        titulo="Emitir relatório"
        aberto={modal === 'relatorio'}
        aoFechar={() => setModal(null)}
        aoSalvar={() => {
          setModal(null);
          void Linking.openURL(`${API_URL}/relatorio/csv/`);
        }}
        salvando={false}
        textoSalvar="Gerar relatório"
      >
        <Text style={ui.muted}>
          Métricas da academia, carga dos instrutores, mensalidades,
          avaliação e presença.
        </Text>
        <Dropdown
          rotulo="Período"
          valor={periodo}
          aoMudar={setPeriodo}
          opcoes={[
            { id: 'mes', rotulo: 'Mês atual' },
            { id: '30', rotulo: 'Últimos 30 dias' },
            { id: '90', rotulo: 'Últimos 90 dias' },
          ]}
        />
        <LinhaValor
          rotulo="Alunos ativos"
          valor={`${kpis.alunos_ativos} de ${kpis.total_alunos}`}
        />
        <LinhaValor
          rotulo="Faturamento aprovado"
          valor={comReais(kpis.faturamento_aprovado_fmt)}
        />
        <LinhaValor
          rotulo="Mensalidades pendentes"
          valor={`${comReais(kpis.mensalidades_pendentes_fmt)} em ${kpis.qtd_pendentes}`}
        />
        <LinhaValor
          rotulo="Aulas experimentais"
          valor={String(dados.agenda.length)}
        />
        <Text style={ui.muted}>
          O arquivo completo abre na área da academia no site, com a
          logo da academia.
        </Text>
      </ModalGestao>

      <ModalGestao
        kicker={`${academia} · Importação`}
        titulo="Importar alunos"
        aberto={modal === 'importacao'}
        aoFechar={() => setModal(null)}
        aoSalvar={() => void conferirImportacao()}
        salvando={conferindo || executando}
        textoSalvar={
          previa && (previa.previa.resumo.erros ?? 0) === 0
            ? 'Confirmar importação'
            : 'Conferir importação'
        }
      >
        <Text style={ui.muted}>
          Traga a base de uma planilha ou de outro sistema,
          conferindo antes de gravar. Nada é gravado antes da sua
          confirmação. CSV do modelo ou XLSX com abas instrutores,
          planos e alunos, até 2 MB.
        </Text>
        <View style={styles.campo}>
          <Text
            style={[
              styles.campoRotulo,
              erroArquivo && styles.campoErroTexto,
            ]}
          >
            Arquivo *
          </Text>
          <Pressable
            style={[
              styles.dropdownCampo,
              erroArquivo && styles.entradaErro,
            ]}
            onPress={() => void escolherArquivo()}
            accessibilityRole="button"
            accessibilityLabel="Escolher arquivo da planilha"
          >
            <Text
              style={[
                styles.dropdownTexto,
                !arquivo && styles.dropdownPlaceholder,
              ]}
              numberOfLines={1}
            >
              {arquivo
                ? arquivo.nome
                : 'Toque para escolher a planilha'}
            </Text>
            <Text style={styles.dropdownSeta}>⇩</Text>
          </Pressable>
          {erroArquivo ? (
            <Text style={styles.campoErroTexto}>
              Escolha o arquivo no gerenciador de arquivos.
            </Text>
          ) : null}
          {arquivo?.tamanho ? (
            <Text style={ui.muted}>
              {(arquivo.tamanho / 1024).toFixed(0)} KB · toque de
              novo para trocar o arquivo
            </Text>
          ) : null}
        </View>
        {previa ? (
          <>
            <LinhaValor
              rotulo="Prévia — nada gravado ainda"
              valor={`${previa.previa.resumo.linhas ?? 0} linha(s)`}
            />
            <LinhaValor
              rotulo="Novos"
              valor={String(previa.previa.resumo.novos ?? 0)}
            />
            <LinhaValor
              rotulo="Já existentes"
              valor={String(previa.previa.resumo.ja_existentes ?? 0)}
            />
            <LinhaValor
              rotulo="Erros"
              valor={String(previa.previa.resumo.erros ?? 0)}
            />
            <LinhaValor
              rotulo="Pendências (entra e completa depois)"
              valor={String(previa.previa.resumo.pendencias ?? 0)}
            />
            {previa.previa.erros.map((erro, indice) => (
              <Text
                key={`erro-${indice}`}
                style={styles.campoErroTexto}
              >
                Linha {erro.linha ?? '—'} · {erro.tipo} ·{' '}
                {erro.campo}: {erro.mensagem}
              </Text>
            ))}
            {previa.previa.pendencias.map((pendencia, indice) => (
              <Text key={`pendencia-${indice}`} style={ui.muted}>
                Linha {pendencia.linha ?? '—'} · {pendencia.tipo} ·{' '}
                {pendencia.campo}: {pendencia.mensagem}
              </Text>
            ))}
            {(previa.previa.resumo.erros ?? 0) > 0 ? (
              <Text style={ui.muted}>
                Corrija a planilha e escolha o arquivo de novo
                para conferir outra vez.
              </Text>
            ) : (
              <Text style={ui.muted}>
                Grava em lote: ou entra tudo, ou nada. Acesso dos
                importados nasce por convite, sem senha migrada.
              </Text>
            )}
          </>
        ) : null}
      </ModalGestao>

      <ModalGestao
        kicker={`${academia} · Financeiro`}
        titulo="Como sua academia recebe"
        aberto={modal === 'gateway'}
        aoFechar={() => setModal(null)}
        aoSalvar={() =>
          void executar(
            () => api.adminSalvarGateway({
              ...formGateway,
              ...metodosGateway,
            }),
            () => setModal(null),
          )}
        salvando={executando}
        textoSalvar="Salvar financeiro"
        textoCancelar="Fechar"
      >
        <Text style={ui.muted}>
          A mensalidade do aluno cai na conta da sua academia, no
          gateway que você conectar aqui. A assinatura do WayGym é
          separada e não passa por esta conta. Nenhum número de
          cartão fica guardado no WayGym.
        </Text>
        {financeiro?.oauth_conectado ? (
          <Text style={ui.muted}>
            Conta Mercado Pago da academia conectada por
            autorização. A mensalidade do aluno cai direto nela.
          </Text>
        ) : null}
        <Dropdown
          rotulo="Gateway"
          valor={gatewayAtual}
          aoMudar={(valor) =>
            setFormGateway({ ...formGateway, gateway: valor })}
          opcoes={[
            { id: 'mercadopago', rotulo: 'Mercado Pago' },
            { id: 'asaas', rotulo: 'Asaas' },
            { id: 'pagbank', rotulo: 'PagBank' },
            { id: 'pagarme', rotulo: 'Pagar.me' },
            { id: 'stripe', rotulo: 'Stripe' },
            {
              id: 'banco_direto',
              rotulo: 'Banco direto (Pix na sua chave)',
            },
          ]}
        />
        <Text style={ui.muted}>{camposGateway.ajuda}</Text>
        <LinhaValor
          rotulo="Status"
          valor={
            financeiro?.configurado || financeiro?.oauth_conectado
              ? 'Conectado'
              : 'Conta ainda não conectada'
          }
          verde={Boolean(
            financeiro?.configurado || financeiro?.oauth_conectado)}
        />
        <Text style={styles.linhaTitulo}>
          Conectar no {camposGateway.rotulo}
        </Text>
        {camposGateway.token ? (
        <Campo
          rotulo={camposGateway.token}
          seguro
          valor={formGateway.access_token ?? ''}
          placeholder={
            financeiro?.token_configurado
              ? 'Já configurado — cole para trocar'
              : 'Cole o token da conta da academia'
          }
          aoMudar={(valor) =>
            setFormGateway({ ...formGateway, access_token: valor })}
        />
        ) : null}
        {camposGateway.publicKey ? (
        <Campo
          rotulo="Public Key"
          valor={formGateway.public_key ?? ''}
          placeholder="Public Key da aplicação"
          aoMudar={(valor) =>
            setFormGateway({ ...formGateway, public_key: valor })}
        />
        ) : null}
        {camposGateway.segredoWebhook ? (
        <Campo
          rotulo={camposGateway.segredoWebhook}
          seguro
          valor={formGateway.webhook_secret ?? ''}
          placeholder={
            financeiro?.assinatura_webhook_configurada
              ? 'Já configurado — cole para trocar; vazio mantém'
              : 'Cole para trocar; vazio mantém'
          }
          aoMudar={(valor) =>
            setFormGateway({
              ...formGateway, webhook_secret: valor })}
        />
        ) : null}
        {camposGateway.bancoDireto ? (
          <>
        <Campo
          rotulo="Chave Pix da academia"
          valor={formGateway.chave_pix ?? ''}
          placeholder="Celular +55 51 99999-9999, CPF/CNPJ, e-mail ou chave aleatória"
          aoMudar={(valor) =>
            setFormGateway({ ...formGateway, chave_pix: valor })}
        />
        <Text style={ui.muted}>
          Celular pode digitar só DDD + número: o +55 entra
          automático ao salvar.
        </Text>
        <Campo
          rotulo="Nome do recebedor"
          valor={formGateway.nome_recebedor ?? ''}
          aoMudar={(valor) =>
            setFormGateway({
              ...formGateway, nome_recebedor: valor })}
        />
        <Campo
          rotulo="Cidade do recebedor"
          valor={formGateway.cidade_recebedor ?? ''}
          aoMudar={(valor) =>
            setFormGateway({
              ...formGateway, cidade_recebedor: valor })}
        />
          </>
        ) : null}
        {camposGateway.webhook && urlWebhookGateway ? (
          <>
            <Text style={styles.linhaTitulo}>
              URL do webhook · {camposGateway.rotulo}
            </Text>
            <Text style={ui.muted}>
              Cole esta URL no painel do {camposGateway.rotulo},
              em Webhooks, como URL de produção. É por ela que o
              gateway avisa o WayGym que o aluno pagou e a
              mensalidade baixa sozinha. A assinatura secreta
              gerada lá vai no campo Segredo do webhook acima.
            </Text>
            <View style={styles.campo}>
              <Text style={ui.muted} selectable>
                {urlWebhookGateway.url}
              </Text>
              <Botao
                texto="Copiar"
                variante="secundario"
                aoTocar={() =>
                  void Clipboard.setStringAsync(
                    urlWebhookGateway.url)}
              />
            </View>
          </>
        ) : null}
        <Text style={styles.linhaTitulo}>
          Formas de pagamento aceitas
        </Text>
        {(financeiro?.metodos ?? []).map((metodo) => (
          <View key={metodo.nome} style={styles.biometriaTopo}>
            <View style={styles.linhaTexto}>
              <Text style={styles.linhaTitulo}>{metodo.rotulo}</Text>
              <Text style={ui.muted}>{metodo.descricao}</Text>
            </View>
            <Switch
              value={Boolean(metodosGateway[metodo.nome])}
              onValueChange={(valor) =>
                setMetodosGateway({
                  ...metodosGateway, [metodo.nome]: valor })}
              trackColor={{
                true: colors.accent,
                false: colors.surfaceAlt,
              }}
              thumbColor={colors.text}
            />
          </View>
        ))}
        <Text style={ui.muted}>
          Método marcado só cobra com a conta da academia
          conectada. Salve em Salvar financeiro e depois toque
          Testar conexão para provar a conta sem cobrar nada:
          com alteração ainda não salva, o teste avisa para
          salvar primeiro.
        </Text>
        <Botao
          texto="Testar conexão"
          variante="secundario"
          carregando={executando}
          aoTocar={testarGateway}
        />
      </ModalGestao>


      <ModalGestao
        kicker={`${academia} · Acesso`}
        titulo="Catraca e controle de acesso"
        aberto={modal === 'acesso'}
        aoFechar={() => setModal(null)}
        aoSalvar={salvarAcesso}
        salvando={executando}
        textoSalvar="Salvar acesso"
        textoCancelar="Fechar"
      >
        <Text style={ui.muted}>
          A catraca identifica a pessoa; o WayGym decide se pode
          entrar, com o cadastro e a mensalidade que você já
          mantém aqui. Funciona com a catraca que a academia já
          tem.
        </Text>
        {acesso?.aguarda_0025 ? (
          <Text style={ui.muted}>
            Aguarda a migration 0025 ser aplicada pelo ritual.
            Nada é liberado até lá.
          </Text>
        ) : null}
        <Dropdown
          rotulo="Como a academia controla a entrada"
          valor={formAcesso.modo || 'rede'}
          aoMudar={(valor) =>
            setFormAcesso({ ...formAcesso, modo: valor })}
          opcoes={(acesso?.modos ?? []).map((modo) => ({
            id: modo.nome,
            rotulo: modo.rotulo,
          }))}
        />
        <Text style={ui.muted}>
          {(acesso?.modos ?? []).find(
            (modo) => modo.nome === (formAcesso.modo || 'rede'),
          )?.descricao ?? ''}
        </Text>
        {(formAcesso.modo || 'rede') === 'rede' ? (
          <>
            <Campo
              rotulo="Endereço da catraca na rede da academia"
              valor={formAcesso.catraca_host ?? ''}
              placeholder="Ex.: 192.168.0.50"
              aoMudar={(valor) =>
                setFormAcesso({ ...formAcesso, catraca_host: valor })}
            />
            <Campo
              rotulo="Porta da catraca"
              valor={formAcesso.catraca_porta ?? ''}
              placeholder="Ex.: 80"
              aoMudar={(valor) =>
                setFormAcesso({ ...formAcesso, catraca_porta: valor })}
            />
          </>
        ) : null}
        {(formAcesso.modo || 'rede') === 'rele' ? (
          <>
            <Campo
              rotulo="Pulso do relé (milissegundos)"
              valor={formAcesso.rele_pulso_ms ?? '500'}
              aoMudar={(valor) =>
                setFormAcesso({ ...formAcesso, rele_pulso_ms: valor })}
            />
            <Campo
              rotulo="Canal do relé"
              valor={formAcesso.rele_canal ?? '1'}
              aoMudar={(valor) =>
                setFormAcesso({ ...formAcesso, rele_canal: valor })}
            />
          </>
        ) : null}
        {(formAcesso.modo || 'rede') === 'sincronizacao' ? (
          <Campo
            rotulo="Endereço do sistema atual (opcional)"
            valor={formAcesso.sincronizacao_url ?? ''}
            placeholder="Vazio: o sistema atual consulta a lista aqui"
            aoMudar={(valor) =>
              setFormAcesso({
                ...formAcesso, sincronizacao_url: valor })}
          />
        ) : null}
        <Text style={styles.linhaTitulo}>Endereço do conector</Text>
        <Text style={ui.muted}>
          {acesso?.conector_configurado
            ? acesso.conector_visto_em
              ? `Conector visto em ${formatarData(acesso.conector_visto_em)}.`
              : 'Chave já gerada; o conector ainda não chamou.'
            : 'Salve para gerar a primeira chave.'}
        </Text>
        <View style={styles.campo}>
          <Text style={ui.muted} selectable>
            {acesso?.url_conector ?? ''}
          </Text>
          <Botao
            texto="Copiar"
            variante="secundario"
            aoTocar={() =>
              void Clipboard.setStringAsync(
                acesso?.url_conector ?? '')}
          />
        </View>
        <Text style={styles.linhaTitulo}>Regras de entrada</Text>
        {([
          ['ativo', 'Controle de acesso ligado',
           'Desligado, nenhuma passagem é liberada.'],
          ['bloquear_inadimplente', 'Bloquear mensalidade vencida',
           'Depois da carência, bloqueia e manda à recepção.'],
          ['permitir_experimental', 'Aula experimental libera',
           'Quem tem aula experimental hoje entra.'],
          ['anti_passback', 'Anti-passback',
           'Nova entrada exige saída registrada antes.'],
          ['gerar_chave', 'Gerar chave nova ao salvar',
           'A chave anterior do conector para de valer.'],
        ] as [string, string, string][]).map(
          ([nome, rotulo, descricao]) => (
          <View key={nome} style={styles.biometriaTopo}>
            <View style={styles.linhaTexto}>
              <Text style={styles.linhaTitulo}>{rotulo}</Text>
              <Text style={ui.muted}>{descricao}</Text>
            </View>
            <Switch
              value={Boolean(regrasAcesso[nome])}
              onValueChange={(valor) =>
                setRegrasAcesso({ ...regrasAcesso, [nome]: valor })}
              trackColor={{
                true: colors.accent,
                false: colors.surfaceAlt,
              }}
              thumbColor={colors.text}
            />
          </View>
        ))}
        <Campo
          rotulo="Dias de carência após o vencimento"
          valor={formAcesso.carencia_dias ?? '5'}
          aoMudar={(valor) =>
            setFormAcesso({ ...formAcesso, carencia_dias: valor })}
        />
        <Dropdown
          rotulo="Se a internet cair"
          valor={formAcesso.offline || 'ultima_lista'}
          aoMudar={(valor) =>
            setFormAcesso({ ...formAcesso, offline: valor })}
          opcoes={[
            { id: 'ultima_lista',
              rotulo: 'Usar a última lista sincronizada' },
            { id: 'liberar', rotulo: 'Liberar todo mundo' },
            { id: 'bloquear', rotulo: 'Bloquear todo mundo' },
          ]}
        />
        <Text style={styles.linhaTitulo}>Simular passagem</Text>
        <Campo
          rotulo="Código, CPF ou e-mail"
          valor={simIdentificador}
          aoMudar={setSimIdentificador}
        />
        <Botao
          texto="Simular passagem"
          variante="secundario"
          aoTocar={simularAcesso}
        />
        {simResultado ? (
          <Text style={ui.muted}>{simResultado}</Text>
        ) : null}
        <Text style={styles.linhaTitulo}>Últimos acessos</Text>
        {(acesso?.ultimos_acessos ?? []).length === 0 ? (
          <Text style={ui.muted}>
            Nenhuma passagem registrada ainda.
          </Text>
        ) : (
          (acesso?.ultimos_acessos ?? []).slice(0, 10).map(
            (item) => (
              <Text key={item.id} style={ui.muted}>
                {item.nome || item.identificador} ·{' '}
                {item.direcao} ·{' '}
                {item.liberado ? 'liberado' : 'bloqueado'} —{' '}
                {item.motivo}
              </Text>
            ))
        )}
      </ModalGestao>

      <ModalGestao
        kicker="WayGym · Assinatura"
        titulo="Assinatura da academia"
        aberto={modal === 'assinatura'}
        aoFechar={() => setModal(null)}
        aoSalvar={() => setModal(null)}
        salvando={false}
        textoSalvar="Fechar"
        semCancelar
      >
        <Text style={ui.muted}>
          A assinatura do WayGym é separada e não passa pela conta
          da academia.
        </Text>
        {assinatura ? (
          <>
            <LinhaValor
              rotulo="Plano atual"
              valor={assinatura.plano_saas || '—'}
            />
            <LinhaValor
              rotulo="Valor"
              valor={
                assinatura.valor_mensal_fmt
                  ? `${comReais(assinatura.valor_mensal_fmt)}/mês`
                  : '—'
              }
            />
            {assinatura.capacidade_alunos ? (
              <LinhaValor
                rotulo="Capacidade"
                valor={`até ${assinatura.capacidade_alunos} alunos`}
              />
            ) : null}
            <LinhaValor
              rotulo="Status"
              valor={assinatura.status || '—'}
            />
            {assinatura.validade_em ? (
              <LinhaValor
                rotulo={assinatura.rotulo_validade}
                valor={formatarData(assinatura.validade_em)}
              />
            ) : null}
            {assinatura.cobranca_pendente ? (
              <LinhaValor
                rotulo="Cobrança pendente"
                valor={comReais(
                  assinatura.cobranca_pendente.valor_fmt,
                )}
              />
            ) : null}
            <Text style={ui.muted}>
              Pagamento e troca de plano são feitos na área da
              academia no site.
            </Text>
          </>
        ) : (
          <Text style={ui.muted}>
            Assinatura indisponível nesta conta.
          </Text>
        )}
      </ModalGestao>

      <ModalGestao
        kicker={`${academia} · Privacidade`}
        titulo="Quem vê o quê"
        aberto={modal === 'privacidade'}
        aoFechar={() => setModal(null)}
        aoSalvar={() => setModal(null)}
        salvando={false}
        textoSalvar="Fechar"
        semCancelar
      >
        <Text style={ui.muted}>Cada papel vê só o que é seu.</Text>
        <LinhaValor rotulo="Aluno" valor="só os dados dele" />
        <LinhaValor
          rotulo="Instrutor"
          valor="só os alunos dele"
        />
        <LinhaValor
          rotulo="Instrutor vê documento/CPF?"
          valor="não"
        />
        <LinhaValor rotulo="Instrutor vê financeiro?" valor="não" />
        <LinhaValor
          rotulo="Pagamento realizado avisa"
          valor="só você, admin"
        />
        <Botao
          texto="Política de privacidade"
          variante="secundario"
          aoTocar={() =>
            void Linking.openURL(`${API_URL}/privacidade/`)}
        />
        <Botao
          texto="Termos de uso"
          variante="secundario"
          aoTocar={() => void Linking.openURL(`${API_URL}/termos/`)}
        />
      </ModalGestao>

      <ModalGestao
        kicker={`${academia} · Configuração`}
        titulo="Configuração"
        aberto={modal === 'configuracao'}
        aoFechar={() => setModal(null)}
        aoSalvar={() => {
          setVerificandoPush(true);
          void registrarPush()
            .then(setPush)
            .finally(() => setVerificandoPush(false));
        }}
        salvando={verificandoPush}
        textoSalvar="Verificar notificações"
        textoCancelar="Fechar"
      >
        <Text style={ui.muted}>
          Conferência nos dois papéis, do mesmo jeito que no app do
          aluno e do instrutor.
        </Text>
        <LinhaValor
          rotulo="Conferência"
          valor={`${kpis.alunos_ativos} aluno(s) ativo(s) · ${dados.instrutores.length} instrutor(es) · ${dados.planos.length} plano(s)`}
        />
        <LinhaValor
          rotulo="Notificações push"
          valor={push.detalhe}
        />
        <LinhaValor rotulo="Academia" valor={academia} />
        <LinhaValor
          rotulo="Versão do app"
          valor={`v${Constants.expoConfig?.version ?? '1.0.21'} (admin)`}
        />
        <View style={styles.biometriaTopo}>
          <View style={styles.linhaTexto}>
            <Text style={styles.linhaTitulo}>
              Desbloqueio por biometria
            </Text>
            <Text style={ui.muted}>
              {biometriaDisponivel
                ? 'Ao abrir o app, pede sua digital/rosto antes de mostrar os dados da academia.'
                : 'Este aparelho não tem biometria cadastrada.'}
            </Text>
          </View>
          <Switch
            value={biometria}
            disabled={!biometriaDisponivel}
            onValueChange={(valor) =>
              void alternarBiometria(valor)
            }
            trackColor={{
              true: colors.accent,
              false: colors.surfaceAlt,
            }}
            thumbColor={colors.text}
          />
        </View>
        <Botao
          texto={
            kpis.notificacoes_nao_lidas > 0
              ? `Avisos · ${kpis.notificacoes_nao_lidas} novo(s)`
              : 'Avisos'
          }
          variante="secundario"
          aoTocar={() => {
            setModal(null);
            aoAbrirAvisos();
          }}
        />
      </ModalGestao>

      <ModalGestao
        titulo={modalPlano?.plano ? 'Editar plano' : 'Novo plano'}
        aberto={modalPlano !== null}
        aoFechar={() => setModalPlano(null)}
        aoSalvar={salvarPlano}
        salvando={executando}
      >
        {modalPlano ? (
          <>
            <Campo
              rotulo="Nome do plano"
              obrigatorio
              erro={modalPlano.erros.includes('nome')}
              valor={modalPlano.form.nome ?? ''}
              aoMudar={(valor) =>
                setModalPlano({
                  ...modalPlano,
                  erros: [],
                  form: { ...modalPlano.form, nome: valor },
                })}
            />
            <Campo
              rotulo="Mensalidade (R$)"
              obrigatorio
              teclado="numeric"
              erro={modalPlano.erros.includes('valor_mensal')}
              valor={modalPlano.form.valor_mensal ?? ''}
              placeholder="149,90"
              aoMudar={(valor) =>
                setModalPlano({
                  ...modalPlano,
                  erros: [],
                  form: { ...modalPlano.form, valor_mensal: valor },
                })}
            />
            <Campo
              rotulo="Matrícula (R$)"
              teclado="numeric"
              valor={modalPlano.form.matricula ?? ''}
              placeholder="0,00"
              aoMudar={(valor) =>
                setModalPlano({
                  ...modalPlano,
                  form: { ...modalPlano.form, matricula: valor },
                })}
            />
          </>
        ) : null}
      </ModalGestao>
      <Dialogo
        dados={confirmacao ?? dialogo}
        aoFechar={() => {
          setConfirmacao(null);
          setDialogo(null);
        }}
        carregando={executando || saindo}
      />
    </>
  );
}

export function AdminMeusDadosScreen() {
  const { dados, carregando, erro, recarregar, atualizando } =
    useAdminInicio();
  const { atualizarFoto } = useAuth();
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [conferenciaAberta, setConferenciaAberta] = useState(false);

  async function trocarFoto() {
    const permissao =
      await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permissao.granted) {
      setDialogo({
        titulo: 'Sem permissão',
        mensagem:
          'Libere o acesso às fotos nas configurações do aparelho para trocar a foto.',
        icone: '⚠',
        somenteOk: true,
        textoConfirmar: 'Entendi',
      });
      return;
    }
    const resultado = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'],
      quality: 0.9,
    });
    const foto = resultado.assets?.[0];
    if (resultado.canceled || !foto) return;
    setEnviando(true);
    try {
      const resposta = await api.enviarFoto(
        foto.uri,
        foto.width,
        foto.height,
      );
      atualizarFoto(resposta.foto_url || null);
      await recarregar(true);
      setDialogo({
        titulo: 'Pronto!',
        mensagem: resposta.mensagem,
        icone: '✓',
        somenteOk: true,
        textoConfirmar: 'OK',
      });
    } catch (e) {
      setDialogo({
        titulo: 'Não deu para salvar a foto',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠',
        somenteOk: true,
        textoConfirmar: 'Entendi',
      });
    } finally {
      setEnviando(false);
    }
  }

  async function removerFoto() {
    setEnviando(true);
    try {
      const resposta = await api.removerFoto();
      atualizarFoto(null);
      await recarregar(true);
      setDialogo({
        titulo: 'Pronto!',
        mensagem: resposta.mensagem,
        icone: '✓',
        somenteOk: true,
        textoConfirmar: 'OK',
      });
    } catch (e) {
      setDialogo({
        titulo: 'Não deu para remover a foto',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠',
        somenteOk: true,
        textoConfirmar: 'Entendi',
      });
    } finally {
      setEnviando(false);
    }
  }

  if (carregando && !dados) return <Carregando />;
  if (!dados) {
    return (
      <Tela titulo="Meus dados">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }

  return (
    <>
      <Tela
        titulo="Meus dados"
        subtitulo="Administração da academia"
        atualizando={atualizando}
        aoAtualizar={() => void recarregar(true)}
      >
        <Entrada>
          <Card destaque style={styles.perfilCard}>
            <Avatar
              nome={dados.admin.nome}
              tamanho={84}
              fotoUrl={dados.admin.foto_url}
            />
            <Text style={styles.nome}>{dados.admin.nome}</Text>
            <Text style={ui.muted}>
              Administração · {dados.admin.academia_nome}
            </Text>
            <View style={styles.acoesLinha}>
              <View style={styles.modalAcao}>
                <Botao
                  texto="Trocar foto"
                  carregando={enviando}
                  aoTocar={() => void trocarFoto()}
                />
              </View>
              {dados.admin.foto_url ? (
                <View style={styles.modalAcao}>
                  <Botao
                    texto="Remover foto"
                    variante="secundario"
                    desabilitado={enviando}
                    aoTocar={() => void removerFoto()}
                  />
                </View>
              ) : null}
            </View>
          </Card>
        </Entrada>
        <Entrada atraso={70}>
          <Card>
            <Text style={styles.linhaTitulo}>Seus dados</Text>
            <Campo
              rotulo="Nome"
              valor={dados.admin.nome}
              editavel={false}
              aoMudar={() => undefined}
            />
            <Campo
              rotulo="Usuário"
              valor={dados.admin.usuario}
              editavel={false}
              aoMudar={() => undefined}
            />
            <Campo
              rotulo="E-mail"
              valor={dados.admin.email}
              editavel={false}
              aoMudar={() => undefined}
            />
            <Campo
              rotulo="Telefone da academia"
              valor={dados.admin.telefone}
              editavel={false}
              aoMudar={() => undefined}
            />
            <Campo
              rotulo="Papel"
              valor={dados.admin.papel_label}
              editavel={false}
              aoMudar={() => undefined}
            />
            <Campo
              rotulo="Academia"
              valor={dados.admin.academia_nome}
              editavel={false}
              aoMudar={() => undefined}
            />
            <Campo
              rotulo="Plano WayGym"
              valor={dados.admin.plano_saas ?? ''}
              editavel={false}
              aoMudar={() => undefined}
            />
            <Campo
              rotulo="Status da academia"
              valor={dados.admin.status_academia_label}
              editavel={false}
              aoMudar={() => undefined}
            />
            {dados.admin.admin_desde ? (
              <Campo
                rotulo="Administrador desde"
                valor={formatarData(dados.admin.admin_desde)}
                editavel={false}
                aoMudar={() => undefined}
              />
            ) : null}
          </Card>
        </Entrada>
        <Entrada atraso={140}>
          <Card style={styles.menu}>
            <LinhaMenuAdmin
              icone="✓"
              titulo="Conferência"
              detalhe="Métricas da academia em janela própria"
              aoTocar={() => setConferenciaAberta(true)}
            />
          </Card>
        </Entrada>
      </Tela>
      <ModalGestao
        kicker={`${dados.admin.academia_nome} · Conferência`}
        titulo="Conferência da academia"
        aberto={conferenciaAberta}
        aoFechar={() => setConferenciaAberta(false)}
        aoSalvar={() => setConferenciaAberta(false)}
        salvando={false}
        textoSalvar="Fechar"
        semCancelar
      >
        <Text style={ui.muted}>
          Métricas da sua academia, só dela. Cadastros, convites e
          exclusões são gerenciados nas abas Alunos e Agenda,
          sempre dentro da sua área.
        </Text>
        <LinhaValor
          rotulo="Alunos ativos"
          valor={`${dados.kpis.alunos_ativos} de ${dados.kpis.total_alunos}`}
        />
        <LinhaValor
          rotulo="Alunos inativos"
          valor={String(dados.kpis.total_inativos)}
        />
        <LinhaValor
          rotulo="Instrutores"
          valor={String(dados.instrutores.length)}
        />
        <LinhaValor
          rotulo="Planos"
          valor={String(dados.planos.length)}
        />
        <LinhaValor
          rotulo="Aulas experimentais"
          valor={String(dados.agenda.length)}
        />
        <LinhaValor
          rotulo="Faturamento aprovado"
          valor={comReais(dados.kpis.faturamento_aprovado_fmt)}
        />
        <LinhaValor
          rotulo="Mensalidades pendentes"
          valor={`${comReais(dados.kpis.mensalidades_pendentes_fmt)} em ${dados.kpis.qtd_pendentes}`}
        />
        <LinhaValor
          rotulo="Avisos não lidos"
          valor={String(dados.kpis.notificacoes_nao_lidas)}
        />
      </ModalGestao>
      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </>
  );
}

const styles = StyleSheet.create({
  area: { flex: 1 },
  avisoTitulo: { color: colors.accent, fontSize: 17, fontWeight: '900' },
  faturamento: { gap: spacing.sm },
  faturamentoRotulo: {
    color: colors.accent,
    fontSize: 12,
    fontWeight: '900',
    letterSpacing: 1,
    textTransform: 'uppercase',
  },
  faturamentoValor: {
    color: colors.text,
    fontSize: 38,
    fontWeight: '900',
    letterSpacing: -0.5,
  },
  paginaKpi: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
    paddingRight: spacing.sm,
  },
  // Altura fixa: os 8 cards (2 paginas) do mesmo tamanho.
  // Com minHeight, rotulo/detalhe de 2 linhas esticavam a
  // segunda pagina e os 4 ultimos ficavam maiores.
  kpi: {
    width: '48%',
    height: 140,
    justifyContent: 'center',
    gap: spacing.xs,
  },
  kpiRotulo: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 15,
    minHeight: 30,
    fontWeight: '800',
    textTransform: 'uppercase',
    letterSpacing: 0.6,
  },
  kpiValor: {
    color: colors.text,
    fontSize: 28,
    lineHeight: 34,
    fontWeight: '900',
  },
  kpiDetalhe: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 16,
    minHeight: 32,
  },
  pontinhos: {
    flexDirection: 'row',
    justifyContent: 'center',
    gap: 6,
    marginTop: spacing.sm,
  },
  pontinho: {
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: colors.surfaceAlt,
  },
  pontinhoAtivo: { backgroundColor: colors.accent },
  metricas: { gap: spacing.md },
  atalhos: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    rowGap: spacing.md,
  },
  atalhoBotao: { width: '25%' },
  atalho: { alignItems: 'center' },
  atencao: { gap: spacing.sm },
  atencaoCirculo: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  atencaoSeta: { color: colors.muted, fontSize: 24, fontWeight: '800' },
  atalhoCirculo: {
    width: 60,
    height: 60,
    borderRadius: 30,
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  atalhoIcone: { color: colors.accent, fontSize: 24, fontWeight: '900' },
  linhaCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
  },
  linhaTexto: { flex: 1, gap: 2 },
  linhaTitulo: { color: colors.text, fontSize: 16, fontWeight: '800' },
  selosLinha: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
    marginTop: 4,
  },
  acoesLinha: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
    marginTop: spacing.sm,
  },
  busca: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    color: colors.text,
    fontSize: 16,
    minHeight: 54,
    paddingHorizontal: spacing.md,
  },
  flutuante: {
    position: 'absolute',
    right: spacing.md,
    bottom: 104,
    backgroundColor: colors.accent,
    borderRadius: 999,
    paddingHorizontal: spacing.lg,
    paddingVertical: 15,
    ...glowAmarelo,
    ...sombra,
  },
  flutuanteTexto: {
    color: colors.onAccent,
    fontSize: 16,
    fontWeight: '900',
  },
  semana: { flexDirection: 'row', gap: spacing.xs },
  diaSemana: {
    flex: 1,
    alignItems: 'center',
    gap: 2,
    paddingVertical: spacing.sm,
    borderRadius: radius.md,
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
  },
  diaSemanaHoje: { borderColor: colors.accentEscuro },
  diaSemanaAtivo: { backgroundColor: colors.accent, ...glowAmarelo },
  diaSemanaRotulo: { color: colors.muted, fontSize: 11, fontWeight: '800' },
  diaSemanaNumero: { color: colors.text, fontSize: 17, fontWeight: '900' },
  diaSemanaTextoAtivo: { color: colors.onAccent },
  campo: { gap: 5 },
  campoRotulo: { color: colors.muted, fontSize: 13, fontWeight: '800' },
  campoErroTexto: { color: colors.danger, fontSize: 13, fontWeight: '800' },
  entrada: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    color: colors.text,
    fontSize: 16,
    minHeight: 54,
    paddingHorizontal: spacing.md,
  },
  entradaErro: { borderColor: colors.danger, borderWidth: 2 },
  seletorLinha: { gap: spacing.xs, paddingRight: spacing.md },
  dropdownCampo: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    minHeight: 54,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  dropdownTexto: { color: colors.text, fontSize: 16, flex: 1 },
  dropdownPlaceholder: { color: colors.mutedFraco },
  dropdownSeta: { color: colors.accent, fontSize: 18, fontWeight: '900' },
  dropdownLista: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    overflow: 'hidden',
  },
  dropdownOpcao: {
    minHeight: 50,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    borderBottomColor: colors.border,
    borderBottomWidth: 1,
  },
  dropdownOpcaoAtiva: { backgroundColor: colors.surfaceViva },
  dropdownOpcaoTexto: { color: colors.text, fontSize: 16, flex: 1 },
  dropdownOpcaoTextoAtivo: { fontWeight: '900' },
  dropdownCheck: { color: colors.accent, fontSize: 18, fontWeight: '900' },
  modalFundo: {
    flex: 1,
    backgroundColor: 'rgba(5,5,7,0.78)',
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.md,
  },
  modalToqueFundo: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
  },
  modalCaixa: {
    width: '100%',
    maxWidth: 440,
    maxHeight: '92%',
    backgroundColor: colors.surfaceViva,
    borderColor: colors.accentEscuro,
    borderWidth: 1,
    borderRadius: radius.xl,
    padding: spacing.lg,
    gap: spacing.md,
    ...sombra,
  },
  modalCabecalho: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
  },
  linhaValor: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.md,
    paddingVertical: spacing.sm,
    borderBottomColor: colors.border,
    borderBottomWidth: 1,
  },
  linhaValorTexto: {
    color: colors.text,
    fontSize: 15,
    fontWeight: '800',
    flexShrink: 1,
    textAlign: 'right',
  },
  linhaValorVerde: { color: colors.success },
  modalKicker: {
    color: colors.accent,
    fontSize: 12,
    fontWeight: '900',
    letterSpacing: 1,
    textTransform: 'uppercase',
  },
  modalTitulo: { color: colors.text, fontSize: 22, fontWeight: '900' },
  modalFechar: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
  },
  modalFecharTexto: { color: colors.text, fontSize: 16, fontWeight: '900' },
  modalConteudo: { gap: spacing.md, paddingBottom: spacing.xs },
  modalAcoes: { flexDirection: 'row', gap: spacing.sm },
  modalAcao: { flex: 1, minWidth: 104 },
  perfilLinha: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  perfilCard: { alignItems: 'center', gap: spacing.sm },
  nome: { color: colors.text, fontSize: 20, fontWeight: '900' },
  verDados: { color: colors.accent, fontSize: 14, fontWeight: '900' },
  menu: { paddingVertical: spacing.xs },
  linhaMenu: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    paddingVertical: spacing.sm,
    minHeight: 64,
  },
  linhaIcone: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
  },
  linhaIconeTexto: { color: colors.accent, fontSize: 20, fontWeight: '900' },
  seta: { color: colors.mutedFraco, fontSize: 28, fontWeight: '300' },
  divisor: { height: 1, backgroundColor: colors.border, marginLeft: 64 },
  seloMenu: {
    backgroundColor: colors.accent,
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 4,
  },
  seloMenuTexto: { color: colors.onAccent, fontSize: 11, fontWeight: '900' },
  biometriaTopo: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
  },
  rodape: { color: colors.mutedFraco, fontSize: 12, textAlign: 'center' },
});
