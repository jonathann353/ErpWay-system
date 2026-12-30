import React, { useCallback, useEffect, useState } from 'react';
import { Image, Linking, StyleSheet, Text, TextInput, View } from 'react-native';
import * as Clipboard from 'expo-clipboard';
import { api } from '../api/client';
import {
  formatarCpf,
  formatarNumeroCartao,
  formatarValidade,
  tokenizarCartaoMercadoPago,
  validarCartao,
  type DadosCartao,
} from '../api/cartaoMercadoPago';
import type { BoletoResposta, EnderecoBoleto, PixResposta } from '../api/types';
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
  Segmentado,
  Selo,
  Tela,
  formatarData,
  formatarDataHora,
  styles as ui,
  useDados,
  vibrar,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';
import { comReais, rotuloStatusPagamento } from './HomeScreen';

type Metodo = 'pix' | 'cartao' | 'boleto';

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

function rotuloMetodo(metodo?: string): string {
  switch (metodo) {
    case 'pix_manual':
      return 'Pix';
    case 'pix_automatico':
      return 'Pix Automático';
    case 'cartao_recorrente':
      return 'Cartão recorrente';
    case 'cartao_parcelado':
      return 'Cartão';
    case 'boleto_hibrido':
      return 'Boleto híbrido';
    case 'baixa_manual':
      return 'Recepção';
    default:
      return 'Pagamento';
  }
}

function rotuloStatusCartao(status: string): string {
  switch (status) {
    case 'ativa':
      return 'Ativo';
    case 'pendente_autorizacao':
      return 'Aguardando autorização';
    case 'pausada':
      return 'Pausado';
    case 'inadimplente':
      return 'Cobrança recusada';
    default:
      return status;
  }
}

const ENDERECO_VAZIO: EnderecoBoleto = {
  cep: '',
  rua: '',
  numero: '',
  bairro: '',
  cidade: '',
  uf: '',
};

const MESES = [
  'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
  'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro',
];

function mesDoPagamento(iso: string | null | undefined): string {
  if (!iso) return 'Pagamento';
  const data = new Date(iso);
  return Number.isNaN(data.getTime())
    ? 'Pagamento'
    : (MESES[data.getMonth()] ?? 'Pagamento');
}

function restanteExpiracao(expiraEm?: string | null, agora = Date.now()): string {
  if (!expiraEm) return '';
  const resta = new Date(expiraEm).getTime() - agora;
  if (Number.isNaN(resta)) return '';
  if (resta <= 0) return 'Expirado — cancelando…';
  const seg = Math.floor(resta / 1000);
  const d = Math.floor(seg / 86400);
  const h = Math.floor((seg % 86400) / 3600);
  const m = Math.floor((seg % 3600) / 60);
  const mmss = `${String(m).padStart(2, '0')}:${String(seg % 60).padStart(2, '0')}`;
  return `Expira em ${d ? `${d}d ` : ''}${h || d ? `${String(h).padStart(2, '0')}:` : ''}${mmss} — ao expirar, é cancelado automaticamente.`;
}

function formatarReais(valor: number): string {
  return `R$ ${valor.toFixed(2).replace('.', ',')}`;
}

export default function PagamentoScreen() {
  const buscar = useCallback((forcar: boolean) => api.pagamentos(forcar), []);
  const { dados, carregando, atualizando, erro, recarregar } = useDados(buscar);
  const [metodo, setMetodo] = useState<Metodo>('pix');
  const [pixNovo, setPixNovo] = useState<PixResposta | null>(null);
  const [boletoNovo, setBoletoNovo] = useState<BoletoResposta | null>(null);
  const [gerando, setGerando] = useState(false);
  const [cancelando, setCancelando] = useState(false);
  const [cancelandoCartao, setCancelandoCartao] = useState(false);
  const [emitindoBoleto, setEmitindoBoleto] = useState(false);
  const [copiado, setCopiado] = useState<string | null>(null);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);
  const [endereco, setEndereco] = useState<EnderecoBoleto>(ENDERECO_VAZIO);
  const [tentouBoleto, setTentouBoleto] = useState(false);
  const [historicoCompleto, setHistoricoCompleto] = useState(false);
  const [pedindoAnual, setPedindoAnual] = useState(false);
  const [cancelandoBoleto, setCancelandoBoleto] = useState(false);
  const [agora, setAgora] = useState(Date.now());
  const [modoCartao, setModoCartao] = useState<
    'cartao_recorrente' | 'cartao_parcelado'
  >('cartao_recorrente');
  const [parcelas, setParcelas] = useState(1);
  const [dadosCartao, setDadosCartao] = useState<DadosCartao>({
    numero: '',
    validade: '',
    cvv: '',
    titular: '',
    cpf: '',
  });
  const [tentouCartao, setTentouCartao] = useState(false);
  const [enviandoCartao, setEnviandoCartao] = useState(false);
  useEffect(() => {
    const timer = setInterval(() => setAgora(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  function erroDialogo(titulo: string, e: unknown) {
    setDialogo({
      titulo,
      mensagem: e instanceof Error ? e.message : 'Tente de novo.',
      icone: '⚠',
      perigo: true,
      somenteOk: true,
      textoConfirmar: 'Entendi',
    });
  }

  async function gerarPix() {
    setGerando(true);
    setCopiado(null);
    try {
      setPixNovo(await api.gerarPix());
      vibrar([0, 60, 50, 90]);
      await recarregar(true);
    } catch (e) {
      erroDialogo('Não foi possível gerar o Pix', e);
    } finally {
      setGerando(false);
    }
  }

  async function cancelarPix() {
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
      erroDialogo('Não foi possível cancelar', e);
    } finally {
      setCancelando(false);
    }
  }

  async function cancelarCartao() {
    const cartao = dados?.cartao_salvo;
    if (!cartao) return;
    setCancelandoCartao(true);
    try {
      await api.cancelarCartao(cartao.assinatura_id);
      setDialogo(null);
      await recarregar(true);
      setDialogo({
        titulo: 'Cartão recorrente cancelado',
        mensagem:
          'Nenhuma nova cobrança automática será feita neste cartão. Você pode pagar por Pix ou boleto.',
        icone: '✓',
        somenteOk: true,
        textoConfirmar: 'Pronto',
      });
    } catch (e) {
      erroDialogo('Não foi possível cancelar o cartão', e);
    } finally {
      setCancelandoCartao(false);
    }
  }

  async function enviarCartao() {
    const config = dados?.cartao_config;
    const gateway = config?.gateway ?? 'mercadopago';
    const modo =
      modoCartao === 'cartao_parcelado' &&
      !dados?.metodos?.cartao_parcelado
        ? 'cartao_recorrente'
        : modoCartao === 'cartao_recorrente' &&
            !dados?.metodos?.cartao_recorrente &&
            dados?.metodos?.cartao_parcelado
          ? 'cartao_parcelado'
          : modoCartao;
    setTentouCartao(true);
    setEnviandoCartao(true);
    try {
      if (gateway !== 'mercadopago') {
        // Checkout hospedado do provedor: o cartao e digitado
        // la, nunca no WayGym.
        const resposta = await api.autorizarCartao({
          modo,
          parcelas,
        });
        if (resposta.url) {
          await Linking.openURL(resposta.url);
        }
        await recarregar(true);
        setDialogo({
          titulo: 'Checkout do provedor aberto',
          mensagem:
            resposta.mensagem ??
            'Conclua o pagamento na página segura do provedor. A baixa aparece no histórico após a confirmação.',
          icone: '◆',
          somenteOk: true,
          textoConfirmar: 'Pronto',
        });
        return;
      }
      if (!config?.public_key) {
        throw new Error(
          'Cartão indisponível: a academia ainda não configurou a Public Key em Financeiro.',
        );
      }
      const problema = validarCartao(dadosCartao);
      if (problema) throw new Error(problema);
      const tokenizado = await tokenizarCartaoMercadoPago(
        config.public_key,
        dadosCartao,
      );
      // Numero/CVV nao ficam na tela depois de tokenizar.
      // Campo limpo por seguranca nao e erro do aluno: sem
      // isso os dois ficavam vermelhos durante o envio.
      setTentouCartao(false);
      setDadosCartao((atual) => ({ ...atual, numero: '', cvv: '' }));
      const resposta = await api.autorizarCartao({
        modo,
        parcelas,
        ...tokenizado,
      });
      vibrar([0, 60, 50, 90]);
      await recarregar(true);
      setDialogo({
        titulo:
          modo === 'cartao_recorrente'
            ? 'Cartão recorrente ativado'
            : 'Pagamento no cartão',
        mensagem:
          resposta.mensagem ??
          'Confira o resultado no histórico de pagamentos.',
        icone: '✓',
        somenteOk: true,
        textoConfirmar: 'Pronto',
      });
    } catch (e) {
      erroDialogo('Não foi possível usar o cartão', e);
    } finally {
      setEnviandoCartao(false);
    }
  }

  async function cancelarBoleto(cobrancaId?: number | null) {
    if (!cobrancaId) return;
    setCancelandoBoleto(true);
    try {
      await api.cancelarCobranca(cobrancaId);
      setBoletoNovo(null);
      setDialogo(null);
      await recarregar(true);
      setDialogo({
        titulo: 'Boleto cancelado',
        mensagem: 'O boleto híbrido pendente foi cancelado. Você pode emitir um novo quando quiser.',
        icone: '✓',
        somenteOk: true,
        textoConfirmar: 'Pronto',
      });
    } catch (e) {
      erroDialogo('Não foi possível cancelar o boleto', e);
    } finally {
      setCancelandoBoleto(false);
    }
  }

  async function pedirPlanoAnual() {
    setPedindoAnual(true);
    try {
      const resposta = await api.solicitarPlanoAnual();
      setDialogo({
        titulo: resposta.ok ? 'Pedido enviado' : 'Plano anual',
        mensagem: resposta.ok
          ? 'A academia foi avisada do seu interesse no plano anual. A troca é feita com a academia, sem fidelidade escondida.'
          : resposta.mensagem,
        icone: resposta.ok ? '✓' : '⚠',
        somenteOk: true,
        textoConfirmar: 'Pronto',
      });
    } catch (e) {
      erroDialogo('Não foi possível enviar o pedido', e);
    } finally {
      setPedindoAnual(false);
    }
  }

  async function emitirBoleto() {
    setTentouBoleto(true);
    const limpo: EnderecoBoleto = {
      cep: endereco.cep.replace(/\D/g, ''),
      rua: endereco.rua.trim(),
      numero: endereco.numero.trim(),
      bairro: endereco.bairro.trim(),
      cidade: endereco.cidade.trim(),
      uf: endereco.uf.trim().toUpperCase(),
    };
    if (
      limpo.cep.length !== 8 ||
      !limpo.rua ||
      !limpo.numero ||
      !limpo.bairro ||
      !limpo.cidade ||
      limpo.uf.length !== 2
    ) {
      return;
    }
    setEmitindoBoleto(true);
    try {
      setBoletoNovo(await api.emitirBoleto(limpo));
      vibrar([0, 60, 50, 90]);
      await recarregar(true);
    } catch (e) {
      erroDialogo('Não foi possível emitir o boleto', e);
    } finally {
      setEmitindoBoleto(false);
    }
  }

  async function copiar(codigo: string, chave: string) {
    await Clipboard.setStringAsync(codigo);
    vibrar([0, 50, 40, 80]);
    setCopiado(chave);
    setTimeout(() => setCopiado(null), 2600);
  }

  if (carregando) return <Carregando texto="Carregando seu pagamento…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Pagar">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }

  const metodos = dados.metodos ?? {
    pix_manual: true,
    cartao_recorrente: false,
    cartao_parcelado: false,
    boleto_hibrido: false,
  };
  const cartaoConfig = dados.cartao_config;
  const gatewayCartao = cartaoConfig?.gateway ?? 'mercadopago';
  const modosCartao = [
    ...(metodos.cartao_recorrente
      ? [{ id: 'cartao_recorrente' as const, rotulo: 'Recorrente' }]
      : []),
    ...(metodos.cartao_parcelado
      ? [{ id: 'cartao_parcelado' as const, rotulo: 'Parcelado' }]
      : []),
  ];
  const modoCartaoAtivo = modosCartao.some((m) => m.id === modoCartao)
    ? modoCartao
    : (modosCartao[0]?.id ?? 'cartao_recorrente');
  const pendente = pixNovo ?? dados.pix_pendente;
  const qrBase64 = pendente?.qr_code_base64 ?? null;
  const qrCodigo = pendente?.qr_code ?? null;
  const cartao = dados.cartao_salvo ?? null;
  const boleto = boletoNovo
    ? {
        codigo_barras: boletoNovo.codigo_barras,
        boleto_url: boletoNovo.boleto_url,
        vencimento: boletoNovo.vencimento ?? null,
        valor_fmt: dados.plano.valor_fmt,
        qr_code: boletoNovo.qr_code ?? '',
        qr_code_base64: boletoNovo.qr_code_base64 ?? '',
        cobranca_id: boletoNovo.cobranca_id,
        expira_em: boletoNovo.expira_em ?? null,
      }
    : (dados.boleto_pendente ?? null);

  const valorMensal = Number(dados.plano.valor_mensalidade);
  const planoJaAnual = (dados.plano.nome ?? '')
    .toLowerCase()
    .includes('anual');
  const anualPorMes =
    Number.isFinite(valorMensal) && valorMensal > 0 && !planoJaAnual
      ? (valorMensal * 10) / 12
      : null;
  const historicoVisivel = historicoCompleto
    ? dados.pagamentos
    : dados.pagamentos.slice(0, 3);

  const campoEndereco = (
    chave: keyof EnderecoBoleto,
    rotulo: string,
    placeholder: string,
    opcoes?: { teclado?: 'numeric' | 'default'; maiusculas?: boolean; flex?: number },
  ) => {
    const invalido =
      tentouBoleto &&
      (chave === 'cep'
        ? endereco.cep.replace(/\D/g, '').length !== 8
        : chave === 'uf'
          ? endereco.uf.trim().length !== 2
          : !endereco[chave].trim());
    return (
      <View style={[styles.campoCaixa, { flex: opcoes?.flex ?? 1 }]}>
        <Text style={[styles.campoRotulo, invalido && styles.campoRotuloErro]}>
          {rotulo}
        </Text>
        <TextInput
          style={[styles.campo, invalido && styles.campoErro]}
          value={endereco[chave]}
          onChangeText={(texto) =>
            setEndereco((atual) => ({ ...atual, [chave]: texto }))
          }
          placeholder={placeholder}
          placeholderTextColor={colors.mutedFraco}
          keyboardType={opcoes?.teclado ?? 'default'}
          autoCapitalize={opcoes?.maiusculas ? 'characters' : 'words'}
          maxLength={chave === 'uf' ? 2 : chave === 'cep' ? 9 : 80}
        />
        {invalido ? (
          <Text style={styles.campoErroTexto}>
            {chave === 'cep' ? 'Informe o CEP com 8 dígitos.' : 'Campo obrigatório.'}
          </Text>
        ) : null}
      </View>
    );
  };

  const campoCartao = (
    chave: keyof DadosCartao,
    rotulo: string,
    placeholder: string,
    teclado: 'numeric' | 'default' = 'default',
  ) => {
    const invalido =
      tentouCartao &&
      !enviandoCartao &&
      (chave === 'numero'
        ? dadosCartao.numero.replace(/\D/g, '').length < 13
        : chave === 'validade'
          ? dadosCartao.validade.length !== 5
          : chave === 'cvv'
            ? dadosCartao.cvv.length < 3
            : chave === 'cpf'
              ? dadosCartao.cpf.replace(/\D/g, '').length !== 11
              : dadosCartao.titular.trim().length < 3);
    return (
      <View style={[styles.campoCaixa, { flex: 1 }]}>
        <Text style={[styles.campoRotulo, invalido && styles.campoRotuloErro]}>
          {rotulo}
        </Text>
        <TextInput
          style={[styles.campo, invalido && styles.campoErro]}
          value={dadosCartao[chave]}
          onChangeText={(texto) =>
            setDadosCartao((atual) => ({
              ...atual,
              [chave]:
                chave === 'numero'
                  ? formatarNumeroCartao(texto)
                  : chave === 'validade'
                    ? formatarValidade(texto)
                    : chave === 'cpf'
                      ? formatarCpf(texto)
                      : chave === 'cvv'
                        ? texto.replace(/\D/g, '').slice(0, 4)
                        : texto,
            }))
          }
          placeholder={placeholder}
          placeholderTextColor={colors.mutedFraco}
          keyboardType={teclado}
          autoCapitalize={chave === 'titular' ? 'characters' : 'none'}
          autoCorrect={false}
          secureTextEntry={chave === 'cvv'}
          maxLength={
            chave === 'numero' ? 23 : chave === 'validade' ? 5 : 60
          }
        />
        {invalido ? (
          <Text style={styles.campoErroTexto}>Confira este campo.</Text>
        ) : null}
      </View>
    );
  };

  return (
    <>
      <Tela
        titulo="Pagar"
        subtitulo="Mensalidade do seu plano"
        atualizando={atualizando}
        aoAtualizar={() => void recarregar(true)}
      >
        <Entrada atraso={40}>
          <View style={styles.resumoPlano}>
            <View style={styles.resumoTexto}>
              <Text style={styles.resumoRotulo}>
                {dados.plano.nome ?? 'Sem plano ativo'}
              </Text>
              {dados.plano.valor_fmt ? (
                <Text style={styles.resumoValor}>
                  {comReais(dados.plano.valor_fmt)}
                </Text>
              ) : null}
              {dados.plano.dia_vencimento ? (
                <Text style={styles.resumoRotulo}>
                  {`Vencimento dia ${dados.plano.dia_vencimento}`}
                </Text>
              ) : null}
            </View>
            <Selo
              texto={rotuloStatusPagamento(dados.status)}
              tom="neutro"
            />
          </View>
          <Segmentado
            opcoes={[
              { id: 'pix', rotulo: '◆ Pix' },
              { id: 'cartao', rotulo: 'Cartão' },
              { id: 'boleto', rotulo: 'Boleto' },
            ]}
            valor={metodo}
            aoTrocar={setMetodo}
          />
        </Entrada>

        {metodo === 'pix' ? (
          !metodos.pix_manual ? (
            <Card>
              <Text style={styles.cardTitulo}>Pix não ativado</Text>
              <Text style={ui.muted}>
                Sua academia não ativou o Pix neste momento. Fale com a
                recepção para pagar a mensalidade.
              </Text>
            </Card>
          ) : pendente ? (
            <Entrada atraso={100}>
              <Card style={styles.pixCard}>
                <View style={styles.pixTopo}>
                  <Text style={styles.cardTitulo}>Pix pendente</Text>
                  <Selo texto="aguardando pagamento" tom="amarelo" />
                </View>
                {pendente.valor_fmt ? (
                  <Text style={styles.valorGrande}>
                    {comReais(pendente.valor_fmt)}
                  </Text>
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
                    QR Code não disponível para este Pix. Use o código
                    copia-e-cola abaixo ou cancele e gere um novo.
                  </Text>
                )}
                <Text style={[ui.muted, styles.pixDica]}>
                  {pendente.vencimento
                    ? `Vencimento em ${formatarData(pendente.vencimento)}. `
                    : ''}
                  {pendente.cobranca_id
                    ? 'Pix direto na chave da academia; a baixa acontece na conferência.'
                    : 'A baixa é automática após a confirmação do pagamento.'}
                </Text>
                {pendente.expira_em ? (
                  <Text style={[ui.muted, styles.pixDica]}>
                    {restanteExpiracao(pendente.expira_em, agora)}
                  </Text>
                ) : null}
                {qrCodigo ? (
                  <>
                    <Pressionavel aoTocar={() => void copiar(qrCodigo, 'pix')}>
                      <View style={styles.codigoCaixa}>
                        <Text style={styles.codigo} numberOfLines={2}>
                          {qrCodigo}
                        </Text>
                        <Text style={styles.codigoToque}>tocar para copiar</Text>
                      </View>
                    </Pressionavel>
                    <Botao
                      texto={copiado === 'pix' ? '✓ Código copiado' : 'Copiar código Pix'}
                      aoTocar={() => void copiar(qrCodigo, 'pix')}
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
                      aoConfirmar: () => void cancelarPix(),
                    })
                  }
                  variante="perigo"
                  carregando={cancelando}
                />
              </Card>
            </Entrada>
          ) : dados.plano.nome ? (
            <Entrada atraso={100}>
              <Card>
                <Text style={styles.cardTitulo}>Pagar com Pix</Text>
                {dados.plano.valor_fmt ? (
                  <Text style={styles.valorGrande}>
                    {comReais(dados.plano.valor_fmt)}
                  </Text>
                ) : null}
                <Text style={ui.muted}>
                  Gere o QR Code e pague pelo app do seu banco. A baixa é
                  automática após a confirmação.
                </Text>
                <Botao
                  texto="◆  Gerar Pix da mensalidade"
                  aoTocar={() => void gerarPix()}
                  carregando={gerando}
                />
              </Card>
            </Entrada>
          ) : (
            <Card>
              <Text style={ui.muted}>
                Fale com a recepção da sua academia para ativar um plano.
              </Text>
            </Card>
          )
        ) : null}

        {metodo === 'cartao' ? (
          <Entrada atraso={100}>
            {cartao ? (
              <Card>
                <View style={styles.pixTopo}>
                  <Text style={styles.cardTitulo}>Cartão salvo</Text>
                  <Selo
                    texto={rotuloStatusCartao(cartao.status)}
                    tom={cartao.status === 'ativa' ? 'verde' : 'neutro'}
                  />
                </View>
                <Text style={styles.cartaoNumero}>
                  {cartao.bandeira ? `${cartao.bandeira} ` : ''}••••{' '}
                  {cartao.final || '••••'}
                </Text>
                <Text style={ui.muted}>
                  Renovação automática: a mensalidade
                  {cartao.valor_fmt ? ` de ${comReais(cartao.valor_fmt)}` : ''}{' '}
                  é cobrada neste cartão todo mês
                  {cartao.proxima_cobranca
                    ? `, próxima cobrança em ${formatarData(cartao.proxima_cobranca)}`
                    : ''}
                  .
                </Text>
                {dados.plano.dia_vencimento &&
                cartao.proxima_cobranca &&
                Number(cartao.proxima_cobranca.slice(8, 10)) !==
                  dados.plano.dia_vencimento ? (
                  <Text style={ui.muted}>
                    {`A data acima já estava agendada no provedor. O vencimento dia ${dados.plano.dia_vencimento} vale ao reativar o cartão.`}
                  </Text>
                ) : null}
                <Text style={ui.muted}>
                  Para trocar de cartão, cancele este e cadastre o novo
                  aqui mesmo, nesta aba.
                </Text>
                <Botao
                  texto="Cancelar cartão recorrente"
                  variante="perigo"
                  carregando={cancelandoCartao}
                  aoTocar={() =>
                    setDialogo({
                      titulo: 'Cancelar cartão recorrente?',
                      mensagem:
                        'A cobrança automática neste cartão será cancelada. Nenhuma nova cobrança automática será feita.',
                      icone: '✕',
                      perigo: true,
                      textoCancelar: 'Voltar',
                      textoConfirmar: 'Cancelar cartão',
                      aoConfirmar: () => void cancelarCartao(),
                    })
                  }
                />
              </Card>
            ) : modosCartao.length === 0 ? (
              <Card>
                <Text style={styles.cardTitulo}>Cartão não ativado</Text>
                <Text style={ui.muted}>
                  Sua academia não ativou o pagamento no cartão neste
                  momento. Você pode pagar por Pix ou boleto, se
                  estiverem ativos.
                </Text>
              </Card>
            ) : (
              <Card>
                <Text style={styles.cardTitulo}>
                  {modoCartaoAtivo === 'cartao_recorrente'
                    ? 'Novo cartão recorrente'
                    : 'Pagar no cartão'}
                </Text>
                {dados.plano.valor_fmt ? (
                  <Text style={styles.valorGrande}>
                    {comReais(dados.plano.valor_fmt)}
                    {modoCartaoAtivo === 'cartao_recorrente'
                      ? '/mês'
                      : ''}
                  </Text>
                ) : null}
                {modosCartao.length > 1 ? (
                  <Segmentado
                    opcoes={modosCartao}
                    valor={modoCartaoAtivo}
                    aoTrocar={setModoCartao}
                  />
                ) : null}
                <Text style={ui.muted}>
                  {modoCartaoAtivo === 'cartao_recorrente'
                    ? 'A mensalidade é cobrada neste cartão todo mês, no vencimento. Você pode cancelar quando quiser.'
                    : 'Pagamento único da mensalidade no cartão de crédito, nas parcelas escolhidas.'}
                </Text>
                {modoCartaoAtivo === 'cartao_parcelado' ? (
                  <View style={styles.campoCaixa}>
                    <Text style={styles.campoRotulo}>Parcelas</Text>
                    <View style={styles.parcelasLinha}>
                      {[1, 2, 3, 6, 12].map((n) => (
                        <Pressionavel
                          key={n}
                          aoTocar={() => setParcelas(n)}
                        >
                          <View
                            style={[
                              styles.parcelaChip,
                              parcelas === n && styles.parcelaChipAtiva,
                            ]}
                          >
                            <Text
                              style={[
                                styles.parcelaTexto,
                                parcelas === n &&
                                  styles.parcelaTextoAtivo,
                              ]}
                            >
                              {n}x
                            </Text>
                          </View>
                        </Pressionavel>
                      ))}
                    </View>
                  </View>
                ) : null}
                {gatewayCartao === 'mercadopago' ? (
                  cartaoConfig?.public_key ? (
                    <>
                      {campoCartao(
                        'numero',
                        'Número do cartão',
                        '0000 0000 0000 0000',
                        'numeric',
                      )}
                      <View style={styles.linhaCampos}>
                        {campoCartao(
                          'validade',
                          'Validade',
                          'MM/AA',
                          'numeric',
                        )}
                        {campoCartao('cvv', 'CVV', '123', 'numeric')}
                      </View>
                      {campoCartao(
                        'titular',
                        'Nome impresso no cartão',
                        'Como está no cartão',
                      )}
                      {campoCartao(
                        'cpf',
                        'CPF do titular',
                        '000.000.000-00',
                        'numeric',
                      )}
                      <Text style={ui.muted}>
                        Os dados do cartão vão direto para o Mercado
                        Pago, que devolve um código de uso único. O
                        número não passa pelo WayGym nem fica guardado
                        aqui.
                      </Text>
                    </>
                  ) : (
                    <Text style={ui.muted}>
                      Cartão indisponível: a academia ainda não
                      configurou a Public Key em Financeiro. Fale com a
                      recepção.
                    </Text>
                  )
                ) : (
                  <Text style={ui.muted}>
                    O cartão é digitado na página segura do{' '}
                    {cartaoConfig?.rotulo ?? 'provedor de pagamento'} da
                    academia. O número não passa pelo WayGym nem fica
                    guardado aqui.
                  </Text>
                )}
                {gatewayCartao !== 'mercadopago' ||
                cartaoConfig?.public_key ? (
                  <Botao
                    texto={
                      gatewayCartao !== 'mercadopago'
                        ? 'Abrir checkout seguro ›'
                        : modoCartaoAtivo === 'cartao_recorrente'
                          ? 'Ativar cartão recorrente'
                          : `Pagar em ${parcelas}x no cartão`
                    }
                    aoTocar={() => void enviarCartao()}
                    carregando={enviandoCartao}
                  />
                ) : null}
              </Card>
            )}
          </Entrada>
        ) : null}

        {metodo === 'boleto' ? (
          <Entrada atraso={100}>
            {!metodos.boleto_hibrido ? (
              <Card>
                <Text style={styles.cardTitulo}>Boleto não ativado</Text>
                <Text style={ui.muted}>
                  Sua academia não ativou o boleto híbrido neste momento.
                  Você pode pagar por Pix ou cartão, se estiverem ativos.
                </Text>
              </Card>
            ) : boleto ? (
              <Card>
                <View style={styles.pixTopo}>
                  <Text style={styles.cardTitulo}>Boleto híbrido</Text>
                  <Selo texto="aguardando pagamento" tom="amarelo" />
                </View>
                {boleto.valor_fmt ? (
                  <Text style={styles.valorGrande}>
                    {comReais(boleto.valor_fmt)}
                  </Text>
                ) : null}
                {boleto.vencimento ? (
                  <Text style={ui.muted}>
                    Vencimento em {formatarData(boleto.vencimento)}. Pague
                    pelo boleto ou pelo QR Pix: pagando um, o outro é
                    cancelado.
                  </Text>
                ) : null}
                {boleto.codigo_barras ? (
                  <>
                    <Text style={styles.campoRotulo}>Linha digitável</Text>
                    <Pressionavel
                      aoTocar={() => void copiar(boleto.codigo_barras, 'boleto')}
                    >
                      <View style={styles.codigoCaixa}>
                        <Text style={styles.codigo}>{boleto.codigo_barras}</Text>
                        <Text style={styles.codigoToque}>tocar para copiar</Text>
                      </View>
                    </Pressionavel>
                    <Botao
                      texto={
                        copiado === 'boleto'
                          ? '✓ Linha digitável copiada'
                          : 'Copiar linha digitável'
                      }
                      aoTocar={() => void copiar(boleto.codigo_barras, 'boleto')}
                    />
                  </>
                ) : null}
                {boleto.qr_code_base64 ? (
                  <View style={styles.qrCaixa}>
                    <Image
                      source={{
                        uri: `data:image/png;base64,${boleto.qr_code_base64}`,
                      }}
                      style={styles.qr}
                      resizeMode="contain"
                    />
                  </View>
                ) : null}
                {boleto.boleto_url ? (
                  <Botao
                    texto="Abrir boleto em PDF ›"
                    variante="secundario"
                    aoTocar={() => void Linking.openURL(boleto.boleto_url)}
                  />
                ) : null}
                {'expira_em' in boleto && boleto.expira_em ? (
                  <Text style={ui.muted}>
                    {restanteExpiracao(boleto.expira_em, agora)}
                  </Text>
                ) : null}
                {'cobranca_id' in boleto && boleto.cobranca_id ? (
                  <Botao
                    texto="Cancelar este boleto"
                    aoTocar={() =>
                      setDialogo({
                        titulo: 'Cancelar boleto?',
                        mensagem:
                          'Este boleto híbrido pendente será cancelado, com o QR Pix dele. Você poderá emitir um novo.',
                        icone: '✕',
                        perigo: true,
                        textoCancelar: 'Voltar',
                        textoConfirmar: 'Cancelar boleto',
                        aoConfirmar: () =>
                          void cancelarBoleto(boleto.cobranca_id),
                      })
                    }
                    variante="perigo"
                    carregando={cancelandoBoleto}
                  />
                ) : null}
              </Card>
            ) : dados.plano.nome ? (
              <Card>
                <Text style={styles.cardTitulo}>Emitir boleto híbrido</Text>
                {dados.plano.valor_fmt ? (
                  <Text style={styles.valorGrande}>
                    {comReais(dados.plano.valor_fmt)}
                  </Text>
                ) : null}
                <Text style={ui.muted}>
                  Boleto com QR Pix da mesma cobrança. O provedor pede seu
                  endereço completo para emitir.
                </Text>
                {campoEndereco('cep', 'CEP', '90010-000', { teclado: 'numeric' })}
                <View style={styles.linhaCampos}>
                  {campoEndereco('rua', 'Rua', 'Sua rua', { flex: 3 })}
                  {campoEndereco('numero', 'Número', '123', { flex: 1 })}
                </View>
                {campoEndereco('bairro', 'Bairro', 'Seu bairro')}
                <View style={styles.linhaCampos}>
                  {campoEndereco('cidade', 'Cidade', 'Sua cidade', { flex: 3 })}
                  {campoEndereco('uf', 'UF', 'RS', { maiusculas: true, flex: 1 })}
                </View>
                <Botao
                  texto="Emitir boleto"
                  aoTocar={() => void emitirBoleto()}
                  carregando={emitindoBoleto}
                />
              </Card>
            ) : (
              <Card>
                <Text style={ui.muted}>
                  Fale com a recepção da sua academia para ativar um plano.
                </Text>
              </Card>
            )}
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
          <>
            <View style={styles.lista}>
              {historicoVisivel.map((pagamento, i) => {
                const selo = seloStatus(pagamento.status);
                const pago = selo.texto.startsWith('✓');
                return (
                  <Entrada
                    key={`${pagamento.cobranca_id ?? pagamento.mp_payment_id ?? i}-${i}`}
                    atraso={Math.min(i, 6) * 50}
                  >
                    <Card style={styles.historico}>
                      <View style={styles.historicoIcone}>
                        <Text style={styles.historicoIconeTexto}>
                          {pago ? '✓' : '◆'}
                        </Text>
                      </View>
                      <View style={styles.historicoTexto}>
                        <Text style={styles.historicoTitulo}>
                          {mesDoPagamento(pagamento.criado_em)} ·{' '}
                          {rotuloMetodo(pagamento.metodo)}
                        </Text>
                        <Text style={ui.muted}>
                          {rotuloStatusPagamento(pagamento.status)}
                          {pagamento.criado_em
                            ? ` em ${formatarDataHora(pagamento.criado_em)}`
                            : ''}
                        </Text>
                      </View>
                      <View
                        style={[styles.selo, { backgroundColor: selo.fundo }]}
                      >
                        <Text style={[styles.seloTexto, { color: selo.cor }]}>
                          {pagamento.valor_fmt
                            ? comReais(pagamento.valor_fmt)
                            : selo.texto}
                        </Text>
                      </View>
                    </Card>
                  </Entrada>
                );
              })}
            </View>
            {dados.pagamentos.length > 3 ? (
              <Botao
                texto={
                  historicoCompleto
                    ? 'Mostrar só os 3 últimos'
                    : `Ver histórico completo (${dados.pagamentos.length})`
                }
                variante="secundario"
                aoTocar={() => setHistoricoCompleto((v) => !v)}
              />
            ) : null}
          </>
        )}

        {anualPorMes !== null ? (
          <Entrada atraso={120}>
            <View style={styles.cardAnual}>
              <View style={styles.anualBrilho} />
              <Text style={styles.anualTitulo}>
                Plano anual: 2 meses grátis
              </Text>
              <Text style={styles.anualTexto}>
                {formatarReais(anualPorMes)}/mês no cartão recorrente,
                sem fidelidade escondida. A troca é feita com a
                academia.
              </Text>
              <Botao
                texto="Quero o anual"
                variante="escuro"
                carregando={pedindoAnual}
                aoTocar={() =>
                  setDialogo({
                    titulo: 'Migrar para o plano anual?',
                    mensagem: `Você pagaria ${formatarReais(anualPorMes)}/mês (2 meses grátis no ano). A troca é feita com a academia: enviamos seu pedido para a administração.`,
                    icone: '◆',
                    textoCancelar: 'Agora não',
                    textoConfirmar: 'Quero o anual',
                    aoConfirmar: () => void pedirPlanoAnual(),
                  })
                }
              />
            </View>
          </Entrada>
        ) : null}
      </Tela>
      <Dialogo
        dados={dialogo}
        aoFechar={() => setDialogo(null)}
        carregando={cancelando || cancelandoCartao}
      />
    </>
  );
}

const styles = StyleSheet.create({
  resumoPlano: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    marginBottom: spacing.sm,
  },
  resumoTexto: { flex: 1, gap: 1 },
  resumoRotulo: {
    color: colors.muted,
    fontSize: 13,
    fontWeight: '800',
    textTransform: 'uppercase',
    letterSpacing: 0.8,
  },
  resumoValor: { color: colors.text, fontSize: 30, fontWeight: '900' },
  pixCard: { alignItems: 'stretch' },
  pixTopo: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  cardTitulo: { color: colors.text, fontSize: 18, fontWeight: '900', flex: 1 },
  valorGrande: { color: colors.accent, fontSize: 38, fontWeight: '900' },
  cartaoNumero: { color: colors.text, fontSize: 26, fontWeight: '900' },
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
  codigo: { color: colors.muted, fontSize: 13 },
  codigoToque: { color: colors.accent, fontSize: 12, fontWeight: '800' },
  campoCaixa: { gap: 4 },
  campoRotulo: { color: colors.text, fontSize: 13, fontWeight: '800' },
  campoRotuloErro: { color: colors.danger },
  campo: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.sm,
    color: colors.text,
    fontSize: 16,
    minHeight: 52,
    paddingHorizontal: spacing.sm,
  },
  campoErro: { borderColor: colors.danger },
  campoErroTexto: { color: colors.danger, fontSize: 12, fontWeight: '700' },
  linhaCampos: { flexDirection: 'row', gap: spacing.sm },
  parcelasLinha: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  parcelaChip: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.sm,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  parcelaChipAtiva: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
  },
  parcelaTexto: { color: colors.text, fontSize: 15, fontWeight: '800' },
  parcelaTextoAtivo: { color: colors.onAccent },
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
  historicoTitulo: { color: colors.text, fontSize: 16, fontWeight: '900' },
  cardAnual: {
    backgroundColor: colors.accent,
    borderRadius: radius.xl,
    padding: spacing.lg,
    gap: spacing.sm,
    overflow: 'hidden',
  },
  anualBrilho: {
    position: 'absolute',
    right: -60,
    bottom: -90,
    width: 220,
    height: 220,
    borderRadius: 110,
    backgroundColor: '#FFFFFF',
    opacity: 0.16,
  },
  anualTitulo: {
    color: colors.onAccent,
    fontSize: 22,
    fontWeight: '900',
    letterSpacing: -0.4,
  },
  anualTexto: {
    color: 'rgba(22,19,0,0.78)',
    fontSize: 15,
    lineHeight: 21,
  },
  selo: { borderRadius: 999, paddingHorizontal: spacing.sm, paddingVertical: 6 },
  seloTexto: { fontSize: 12, fontWeight: '900' },
});
