import React, { useCallback, useState } from 'react';
import { Image, StyleSheet, Text, View } from 'react-native';
import * as Clipboard from 'expo-clipboard';
import { api } from '../api/client';
import type { PixResposta } from '../api/types';
import {
  Botao,
  Card,
  Dialogo,
  type DialogoDados,
  Carregando,
  Entrada,
  EstadoErro,
  EstadoVazio,
  Pressionavel,
  Secao,
  Tela,
  formatarDataHora,
  styles as ui,
  useDados,
  vibrar,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';
import { comReais, rotuloStatusPagamento } from './HomeScreen';

function seloStatus(status: string): { texto: string; cor: string; fundo: string } {
  const s = status.toLowerCase();
  const rotulo = rotuloStatusPagamento(status);
  if (s.includes('aprov') || s.includes('pago') || s.includes('paid') || s === 'paga')
    return { texto: `✓ ${rotulo}`, cor: '#062B16', fundo: colors.success };
  if (s.includes('pend'))
    return { texto: `◷ ${rotulo}`, cor: colors.onAccent, fundo: colors.accent };
  if (
    s.includes('cancel') ||
    s.includes('recus') ||
    s.includes('rejeit') ||
    s.includes('expir') ||
    s.includes('estorn')
  )
    return { texto: `✕ ${rotulo}`, cor: '#FFFFFF', fundo: colors.danger };
  return { texto: rotulo, cor: colors.text, fundo: colors.surfaceAlt };
}

export default function PagamentoScreen() {
  const buscar = useCallback((forcar: boolean) => api.pagamentos(forcar), []);
  const { dados, carregando, atualizando, erro, recarregar } = useDados(buscar);
  const [pixNovo, setPixNovo] = useState<PixResposta | null>(null);
  const [gerando, setGerando] = useState(false);
  const [cancelando, setCancelando] = useState(false);
  const [copiado, setCopiado] = useState(false);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);

  async function gerarPix() {
    setGerando(true);
    setCopiado(false);
    try {
      setPixNovo(await api.gerarPix());
      vibrar([0, 60, 50, 90]);
      await recarregar(true);
    } catch (e) {
      setDialogo({
        titulo: 'Não foi possível gerar o Pix',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠',
        perigo: true,
        somenteOk: true,
        textoConfirmar: 'Entendi',
      });
    } finally {
      setGerando(false);
    }
  }

  async function cancelar() {
    setCancelando(true);
    try {
      // Banco direto nao tem mp_payment_id: vai o cobranca_id
      // (ou nenhum id, e o servidor acha o Pix pendente dele).
      await api.cancelarPix({
        mp_payment_id: pendente?.mp_payment_id ?? '',
        cobranca_id: pendente?.cobranca_id ?? null,
      });
      setPixNovo(null);
      setDialogo(null);
      await recarregar(true);
      setDialogo({
        titulo: 'Pix cancelado',
        mensagem: 'O Pix pendente foi cancelado. Você pode gerar um novo quando quiser.',
        icone: '✓',
        somenteOk: true,
        textoConfirmar: 'Pronto',
      });
    } catch (e) {
      setDialogo({
        titulo: 'Não foi possível cancelar',
        mensagem: e instanceof Error ? e.message : 'Tente de novo.',
        icone: '⚠',
        perigo: true,
        somenteOk: true,
        textoConfirmar: 'Entendi',
      });
    } finally {
      setCancelando(false);
    }
  }

  async function copiar(codigo: string) {
    await Clipboard.setStringAsync(codigo);
    vibrar([0, 50, 40, 80]);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2600);
  }

  if (carregando) return <Carregando texto="Carregando seu pagamento…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Pagamento">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }

  const pendente = pixNovo ?? dados.pix_pendente;
  const qrBase64 = pendente?.qr_code_base64 ?? null;
  const qrCodigo = pendente?.qr_code ?? null;

  return (
    <>
    <Tela
      titulo="Pagamento"
      subtitulo="Mensalidade do seu plano"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Entrada atraso={60}>
        <View style={styles.cartaoPlano}>
          <View style={styles.cartaoBrilho} />
          <View style={styles.cartaoTopo}>
            <Text style={styles.cartaoMarca}>W</Text>
            <Text style={styles.cartaoRotulo}>WayGym</Text>
            <Text style={styles.cartaoPix}>◆ Pix</Text>
          </View>
          <Text style={styles.cartaoPlanoNome}>
            {dados.plano.nome ?? 'Sem plano ativo'}
          </Text>
          {dados.plano.valor_fmt ? (
            <Text style={styles.cartaoValor}>{comReais(dados.plano.valor_fmt)}</Text>
          ) : null}
          <Text style={styles.cartaoTexto}>
            {dados.plano.nome
              ? 'Pague com Pix direto pelo app; a baixa é automática após a confirmação.'
              : 'Fale com a recepção da sua academia para ativar um plano.'}
          </Text>
        </View>
      </Entrada>

      {pendente ? (
        <Entrada atraso={140}>
          <Card style={styles.pixCard}>
            <View style={styles.pixTopo}>
              <Text style={styles.cardTitulo}>Pix pendente</Text>
              <View style={styles.seloPendente}>
                <Text style={styles.seloPendenteTexto}>aguardando pagamento</Text>
              </View>
            </View>
            {pendente.valor_fmt ? (
              <Text style={styles.valor}>{comReais(pendente.valor_fmt)}</Text>
            ) : null}
            {qrBase64 ? (
              <View style={styles.qrCaixa}>
                <Image
                  source={{ uri: `data:image/png;base64,${qrBase64}` }}
                  style={styles.qr}
                  resizeMode="contain"
                />
              </View>
            ) : (
              <Text style={ui.muted}>
                QR Code não disponível para este Pix. Use o código copia-e-cola
                abaixo ou cancele e gere um novo.
              </Text>
            )}
            <Text style={[ui.muted, styles.pixDica]}>
              {pendente.vencimento
                ? `Vencimento em ${pendente.vencimento.split('-').reverse().join('/')}. `
                : ''}
              {pendente.cobranca_id
                ? 'Pix direto na chave da academia; a baixa acontece na conferência.'
                : 'A baixa é automática após a confirmação do pagamento.'}
            </Text>
            <Text style={[ui.muted, styles.pixDica]}>
              Aponte a câmera do seu banco ou copie o código. Depois de pagar,
              puxe a tela para baixo para atualizar.
            </Text>
            {qrCodigo ? (
              <>
                <Pressionavel aoTocar={() => void copiar(qrCodigo)}>
                  <View style={styles.codigoCaixa}>
                    <Text style={styles.codigo} numberOfLines={2}>
                      {qrCodigo}
                    </Text>
                    <Text style={styles.codigoToque}>tocar para copiar</Text>
                  </View>
                </Pressionavel>
                <Botao
                  texto={copiado ? '✓ Código copiado' : 'Copiar código Pix'}
                  aoTocar={() => void copiar(qrCodigo)}
                />
              </>
            ) : null}
            <Botao
              texto="Cancelar este Pix"
              aoTocar={() =>
                setDialogo({
                  titulo: 'Cancelar Pix?',
                  mensagem:
                    'Este Pix pendente será cancelado e o QR Code deixará de valer. Você poderá gerar um novo.',
                  icone: '✕',
                  perigo: true,
                  textoCancelar: 'Voltar',
                  textoConfirmar: 'Cancelar Pix',
                  aoConfirmar: () => void cancelar(),
                })
              }
              variante="perigo"
              carregando={cancelando}
            />
          </Card>
        </Entrada>
      ) : dados.plano.nome ? (
        <Entrada atraso={140}>
          <Botao
            texto="◆  Gerar Pix da mensalidade"
            aoTocar={() => void gerarPix()}
            carregando={gerando}
          />
        </Entrada>
      ) : null}

      <Secao titulo="Histórico" />
      {dados.pagamentos.length === 0 ? (
        <EstadoVazio
          icone="◉"
          titulo="Nenhum pagamento registrado"
          texto="Seus pagamentos aparecem aqui depois da primeira mensalidade."
        />
      ) : (
        <View style={styles.lista}>
          {dados.pagamentos.map((pagamento, i) => {
            const selo = seloStatus(pagamento.status);
            return (
              <Entrada
                key={`${pagamento.mp_payment_id ?? i}-${i}`}
                atraso={Math.min(i, 6) * 50}
              >
                <Card style={styles.historico}>
                  <View style={styles.historicoIcone}>
                    <Text style={styles.historicoIconeTexto}>◆</Text>
                  </View>
                  <View style={styles.historicoTexto}>
                    <Text style={styles.historicoValor}>
                      {pagamento.valor_fmt ? comReais(pagamento.valor_fmt) : 'Valor não informado'}
                    </Text>
                    <Text style={ui.muted}>
                      {formatarDataHora(pagamento.criado_em)}
                    </Text>
                  </View>
                  <View style={[styles.selo, { backgroundColor: selo.fundo }]}>
                    <Text style={[styles.seloTexto, { color: selo.cor }]}>
                      {selo.texto}
                    </Text>
                  </View>
                </Card>
              </Entrada>
            );
          })}
        </View>
      )}
    </Tela>
    <Dialogo
      dados={dialogo}
      aoFechar={() => setDialogo(null)}
      carregando={cancelando}
    />
    </>
  );
}

const styles = StyleSheet.create({
  cartaoPlano: {
    backgroundColor: colors.accent,
    borderRadius: radius.xl,
    padding: spacing.lg,
    gap: spacing.sm,
    overflow: 'hidden',
    shadowColor: colors.accent,
    shadowOpacity: 0.4,
    shadowRadius: 24,
    shadowOffset: { width: 0, height: 12 },
    elevation: 12,
  },
  cartaoBrilho: {
    position: 'absolute',
    right: -60,
    bottom: -90,
    width: 220,
    height: 220,
    borderRadius: 110,
    backgroundColor: '#FFFFFF',
    opacity: 0.16,
  },
  cartaoTopo: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  cartaoMarca: {
    color: colors.onAccent,
    fontSize: 26,
    fontWeight: '900',
    backgroundColor: 'rgba(0,0,0,0.14)',
    borderRadius: 10,
    paddingHorizontal: 9,
    paddingVertical: 2,
    overflow: 'hidden',
  },
  cartaoRotulo: { color: colors.onAccent, fontWeight: '900', fontSize: 16, flex: 1 },
  cartaoPix: { color: colors.onAccent, fontWeight: '900' },
  cartaoPlanoNome: {
    color: colors.onAccent,
    fontSize: 15,
    fontWeight: '800',
    textTransform: 'uppercase',
    letterSpacing: 1,
    marginTop: spacing.md,
  },
  cartaoValor: { color: colors.onAccent, fontSize: 42, fontWeight: '900' },
  cartaoTexto: { color: 'rgba(22,19,0,0.78)', fontSize: 14, lineHeight: 20 },
  pixCard: { alignItems: 'stretch' },
  pixTopo: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  cardTitulo: { color: colors.text, fontSize: 18, fontWeight: '900' },
  seloPendente: {
    backgroundColor: colors.surfaceAlt,
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 5,
  },
  seloPendenteTexto: { color: colors.accent, fontSize: 12, fontWeight: '800' },
  valor: { color: colors.accent, fontSize: 34, fontWeight: '900' },
  qrCaixa: {
    alignSelf: 'center',
    backgroundColor: '#FFFFFF',
    borderRadius: radius.lg,
    padding: spacing.md,
  },
  qr: { width: 230, height: 230 },
  pixDica: { textAlign: 'center' },
  codigoCaixa: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderRadius: radius.md,
    padding: spacing.sm,
    gap: 4,
  },
  codigo: { color: colors.muted, fontSize: 12 },
  codigoToque: { color: colors.accent, fontSize: 12, fontWeight: '800' },
  lista: { gap: spacing.sm },
  historico: { flexDirection: 'row', alignItems: 'center' },
  historicoIcone: {
    width: 46,
    height: 46,
    borderRadius: 23,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
  },
  historicoIconeTexto: { color: colors.accent, fontSize: 19, fontWeight: '900' },
  historicoTexto: { flex: 1, gap: 2 },
  historicoValor: { color: colors.text, fontSize: 17, fontWeight: '900' },
  selo: { borderRadius: 999, paddingHorizontal: spacing.sm, paddingVertical: 6 },
  seloTexto: { fontSize: 12, fontWeight: '900' },
});
