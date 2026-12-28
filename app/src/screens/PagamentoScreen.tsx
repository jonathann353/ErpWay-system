import React, { useCallback, useState } from 'react';
import { Alert, Image, StyleSheet, Text } from 'react-native';
import * as Clipboard from 'expo-clipboard';
import { api } from '../api/client';
import type { PixResposta } from '../api/types';
import {
  Botao,
  Card,
  Carregando,
  EstadoErro,
  EstadoVazio,
  Tela,
  formatarDataHora,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, radius } from '../theme';

export default function PagamentoScreen() {
  const buscar = useCallback(() => api.pagamentos(), []);
  const { dados, carregando, atualizando, erro, recarregar } = useDados(buscar);
  const [pixNovo, setPixNovo] = useState<PixResposta | null>(null);
  const [gerando, setGerando] = useState(false);
  const [cancelando, setCancelando] = useState(false);
  const [copiado, setCopiado] = useState(false);

  async function gerarPix() {
    setGerando(true);
    setCopiado(false);
    try {
      setPixNovo(await api.gerarPix());
      await recarregar(true);
    } catch (e) {
      Alert.alert('Não foi possível gerar o Pix', e instanceof Error ? e.message : 'Tente de novo.');
    } finally {
      setGerando(false);
    }
  }

  async function cancelar(mpPaymentId: string | number) {
    setCancelando(true);
    try {
      await api.cancelarPix(mpPaymentId);
      setPixNovo(null);
      await recarregar(true);
      Alert.alert('Pix cancelado', 'O Pix pendente foi cancelado.');
    } catch (e) {
      Alert.alert('Não foi possível cancelar', e instanceof Error ? e.message : 'Tente de novo.');
    } finally {
      setCancelando(false);
    }
  }

  async function copiar(codigo: string) {
    await Clipboard.setStringAsync(codigo);
    setCopiado(true);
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
  const pendenteId = pendente?.mp_payment_id ?? null;

  return (
    <Tela
      titulo="Pagamento"
      subtitulo="Mensalidade do seu plano"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Card>
        <Text style={styles.cardTitulo}>{dados.plano.nome ?? 'Sem plano ativo'}</Text>
        {dados.plano.valor_fmt ? <Text style={styles.valor}>{dados.plano.valor_fmt}</Text> : null}
        <Text style={ui.muted}>
          {dados.plano.nome
            ? 'Pague com Pix direto pelo app; a baixa é automática após a confirmação.'
            : 'Fale com a recepção da sua academia para ativar um plano.'}
        </Text>
      </Card>

      {pendente ? (
        <Card>
          <Text style={styles.cardTitulo}>Pix pendente</Text>
          {pendente.valor_fmt ? <Text style={styles.valor}>{pendente.valor_fmt}</Text> : null}
          {qrBase64 ? (
            <Image
              source={{ uri: `data:image/png;base64,${qrBase64}` }}
              style={styles.qr}
              resizeMode="contain"
            />
          ) : (
            <Text style={ui.muted}>
              QR Code não disponível para este Pix. Use o código copia-e-cola abaixo ou cancele e
              gere um novo.
            </Text>
          )}
          {qrCodigo ? (
            <>
              <Text style={styles.codigo} numberOfLines={3} selectable>
                {qrCodigo}
              </Text>
              <Botao
                texto={copiado ? '✓ Código copiado' : 'Copiar código Pix'}
                aoTocar={() => void copiar(qrCodigo)}
              />
            </>
          ) : null}
          <Text style={ui.muted}>
            Depois de pagar, puxe a tela para baixo para atualizar. Se já pagou, aguarde a
            confirmação do banco.
          </Text>
          {pendenteId !== null ? (
            <Botao
              texto="Cancelar este Pix"
              aoTocar={() =>
                Alert.alert('Cancelar Pix?', 'Este Pix pendente será cancelado.', [
                  { text: 'Voltar', style: 'cancel' },
                  { text: 'Cancelar Pix', style: 'destructive', onPress: () => void cancelar(pendenteId) },
                ])
              }
              variante="perigo"
              carregando={cancelando}
            />
          ) : null}
        </Card>
      ) : dados.plano.nome ? (
        <Botao texto="Gerar Pix da mensalidade" aoTocar={() => void gerarPix()} carregando={gerando} />
      ) : null}

      <Text style={styles.cardTitulo}>Histórico</Text>
      {dados.pagamentos.length === 0 ? (
        <EstadoVazio
          titulo="Nenhum pagamento registrado"
          texto="Seus pagamentos aparecem aqui depois da primeira mensalidade."
        />
      ) : (
        dados.pagamentos.map((pagamento, i) => (
          <Card key={`${pagamento.mp_payment_id ?? i}-${i}`}>
            <Text style={styles.historicoTitulo}>
              {pagamento.valor_fmt ?? 'Valor não informado'} · {pagamento.status}
            </Text>
            <Text style={ui.muted}>{formatarDataHora(pagamento.criado_em)}</Text>
          </Card>
        ))
      )}
    </Tela>
  );
}

const styles = StyleSheet.create({
  cardTitulo: { color: colors.text, fontSize: 18, fontWeight: '800' },
  valor: { color: colors.accent, fontSize: 30, fontWeight: '900' },
  qr: {
    width: 240,
    height: 240,
    alignSelf: 'center',
    backgroundColor: '#FFFFFF',
    borderRadius: radius.md,
  },
  codigo: { color: colors.muted, fontSize: 12 },
  historicoTitulo: { color: colors.text, fontSize: 16, fontWeight: '700' },
});
