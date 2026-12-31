import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Animated,
  Easing,
  Modal,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  Vibration,
  View,
  type StyleProp,
  type ViewStyle,
} from 'react-native';
import { Image } from 'expo-image';
import { cabecalhoAutorizacao, urlFoto } from '../api/client';
import { colors, glowAmarelo, radius, sombra, spacing } from '../theme';

export function vibrar(padrao: number | number[] = 18) {
  try {
    Vibration.vibrate(padrao);
  } catch {
    // Aparelho sem vibração: segue sem erro.
  }
}

export function useDados<T>(buscar: (forcar: boolean) => Promise<T>) {
  const [dados, setDados] = useState<T | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [atualizando, setAtualizando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  const carregar = useCallback(
    async (puxar = false) => {
      if (puxar) setAtualizando(true);
      else setCarregando(true);
      setErro(null);
      try {
        setDados(await buscar(puxar));
      } catch (e) {
        setErro(e instanceof Error ? e.message : 'Algo deu errado. Tente de novo.');
      } finally {
        setCarregando(false);
        setAtualizando(false);
      }
    },
    // buscar é estável nas telas (useCallback) ou função do módulo api.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  useEffect(() => {
    void carregar();
  }, [carregar]);

  return { dados, setDados, carregando, atualizando, erro, recarregar: carregar };
}

/** Entrada animada em cascata: sobe e aparece, como app nativo. */
export function Entrada({
  atraso = 0,
  children,
  style,
}: {
  atraso?: number;
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
}) {
  const progresso = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    const animacao = Animated.timing(progresso, {
      toValue: 1,
      duration: 520,
      delay: atraso,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    });
    animacao.start();
    return () => animacao.stop();
  }, [progresso, atraso]);
  return (
    <Animated.View
      style={[
        style,
        {
          opacity: progresso,
          transform: [
            {
              translateY: progresso.interpolate({
                inputRange: [0, 1],
                outputRange: [22, 0],
              }),
            },
          ],
        },
      ]}
    >
      {children}
    </Animated.View>
  );
}

/** Toque com escala elástica e vibração curta. */
export function Pressionavel({
  aoTocar,
  children,
  style,
  desabilitado = false,
  rotulo,
}: {
  aoTocar?: () => void;
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  desabilitado?: boolean;
  rotulo?: string;
}) {
  const escala = useRef(new Animated.Value(1)).current;
  const animar = (para: number) =>
    Animated.spring(escala, {
      toValue: para,
      friction: 6,
      tension: 220,
      useNativeDriver: true,
    }).start();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={rotulo}
      disabled={desabilitado}
      style={style}
      onPressIn={() => animar(0.965)}
      onPressOut={() => animar(1)}
      onPress={() => {
        vibrar(10);
        aoTocar?.();
      }}
    >
      <Animated.View
        style={[style ? styles.pressionavelInterno : null,
          { transform: [{ scale: escala }] }]}
      >
        {children}
      </Animated.View>
    </Pressable>
  );
}

export function Tela({
  titulo,
  subtitulo,
  direita,
  atualizando,
  aoAtualizar,
  children,
}: {
  titulo?: string;
  subtitulo?: string;
  direita?: React.ReactNode;
  atualizando?: boolean;
  aoAtualizar?: () => void;
  children: React.ReactNode;
}) {
  return (
    <ScrollView
      style={styles.tela}
      contentContainerStyle={styles.conteudo}
      showsVerticalScrollIndicator={false}
      refreshControl={
        aoAtualizar ? (
          <RefreshControl
            refreshing={Boolean(atualizando)}
            onRefresh={aoAtualizar}
            tintColor={colors.accent}
            colors={[colors.accent]}
            progressBackgroundColor={colors.surfaceAlt}
          />
        ) : undefined
      }
    >
      {titulo ? (
        <Entrada>
          <View style={styles.cabecalho}>
            <View style={styles.cabecalhoTexto}>
              <Text style={styles.titulo}>{titulo}</Text>
              {subtitulo ? <Text style={styles.subtitulo}>{subtitulo}</Text> : null}
            </View>
            {direita}
          </View>
        </Entrada>
      ) : null}
      {children}
    </ScrollView>
  );
}

export function Card({
  children,
  style,
  destaque = false,
}: {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  destaque?: boolean;
}) {
  return (
    <View style={[styles.card, destaque && styles.cardDestaque, style]}>{children}</View>
  );
}

export function Secao({
  titulo,
  acao,
  aoTocarAcao,
}: {
  titulo: string;
  acao?: string;
  aoTocarAcao?: () => void;
}) {
  return (
    <View style={styles.secao}>
      <Text style={styles.secaoTitulo}>{titulo}</Text>
      {acao ? (
        <Pressable onPress={aoTocarAcao} hitSlop={10}>
          <Text style={styles.secaoAcao}>{acao} ›</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

export function Avatar({
  nome,
  tamanho = 52,
  fotoUrl,
}: {
  nome: string;
  tamanho?: number;
  fotoUrl?: string | null;
}) {
  const iniciais = (nome ?? '')
    .split(' ')
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join('');
  const uri = urlFoto(fotoUrl);
  if (uri) {
    return (
      <Image
        source={{ uri, headers: cabecalhoAutorizacao() }}
        style={{ width: tamanho, height: tamanho, borderRadius: tamanho / 2 }}
        contentFit="cover"
        cachePolicy="memory-disk"
        accessibilityLabel={`Foto de ${nome}`}
      />
    );
  }
  return (
    <View
      style={[
        styles.avatar,
        { width: tamanho, height: tamanho, borderRadius: tamanho / 2 },
      ]}
    >
      <Text style={[styles.avatarTexto, { fontSize: tamanho * 0.36 }]}>
        {iniciais || 'W'}
      </Text>
    </View>
  );
}

export function Chip({
  texto,
  ativo = false,
  aoTocar,
}: {
  texto: string;
  ativo?: boolean;
  aoTocar?: () => void;
}) {
  return (
    <Pressionavel aoTocar={aoTocar}>
      <View style={[styles.chip, ativo && styles.chipAtivo]}>
        <Text style={[styles.chipTexto, ativo && styles.chipTextoAtivo]}>{texto}</Text>
      </View>
    </Pressionavel>
  );
}

export function Botao({
  texto,
  aoTocar,
  variante = 'primario',
  carregando = false,
  desabilitado = false,
}: {
  texto: string;
  aoTocar: () => void;
  variante?: 'primario' | 'secundario' | 'perigo' | 'escuro';
  carregando?: boolean;
  desabilitado?: boolean;
}) {
  const inativo = desabilitado || carregando;
  return (
    <Pressionavel aoTocar={aoTocar} desabilitado={inativo} rotulo={texto}>
      <View
        style={[
          styles.botao,
          variante === 'primario' && styles.botaoPrimario,
          variante === 'secundario' && styles.botaoSecundario,
          variante === 'perigo' && styles.botaoPerigo,
          variante === 'escuro' && styles.botaoEscuro,
          inativo && styles.botaoInativo,
        ]}
      >
        {carregando ? (
          <ActivityIndicator
            color={
              variante === 'primario'
                ? colors.onAccent
                : variante === 'escuro'
                  ? colors.accent
                  : colors.accent
            }
          />
        ) : (
          <Text
            style={[
              styles.botaoTexto,
              variante === 'primario'
                ? styles.botaoTextoPrimario
                : styles.botaoTextoSecundario,
              variante === 'perigo' && styles.botaoTextoPerigo,
              variante === 'escuro' && styles.botaoTextoEscuro,
            ]}
          >
            {texto}
          </Text>
        )}
      </View>
    </Pressionavel>
  );
}

function BlocoSkeleton({ altura, largura = '100%' }: { altura: number; largura?: string }) {
  const pulso = useRef(new Animated.Value(0.35)).current;
  useEffect(() => {
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulso, {
          toValue: 0.85,
          duration: 650,
          easing: Easing.inOut(Easing.ease),
          useNativeDriver: true,
        }),
        Animated.timing(pulso, {
          toValue: 0.35,
          duration: 650,
          easing: Easing.inOut(Easing.ease),
          useNativeDriver: true,
        }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [pulso]);
  return (
    <Animated.View
      style={[
        styles.skeleton,
        { height: altura, width: largura as never, opacity: pulso },
      ]}
    />
  );
}

/** Esqueleto da tela enquanto carrega, sem spinner solto. */
export function Carregando({ texto = 'Carregando…' }: { texto?: string }) {
  return (
    <View style={styles.skeletonTela} accessibilityLabel={texto}>
      <View style={styles.skeletonLinha}>
        <BlocoSkeleton altura={52} largura="52%" />
        <BlocoSkeleton altura={52} largura="20%" />
      </View>
      <BlocoSkeleton altura={190} />
      <View style={styles.skeletonLinha}>
        <BlocoSkeleton altura={96} largura="48%" />
        <BlocoSkeleton altura={96} largura="48%" />
      </View>
      <BlocoSkeleton altura={130} />
      <BlocoSkeleton altura={86} largura="72%" />
    </View>
  );
}

export function EstadoErro({
  mensagem,
  aoTentar,
}: {
  mensagem: string;
  aoTentar: () => void;
}) {
  return (
    <Entrada>
      <Card>
        <Text style={styles.erroIcone}>⚠</Text>
        <Text style={styles.erroTitulo}>Não foi possível carregar</Text>
        <Text style={styles.muted}>{mensagem}</Text>
        <Botao texto="Tentar de novo" aoTocar={aoTentar} variante="secundario" />
      </Card>
    </Entrada>
  );
}

export function EstadoVazio({
  titulo,
  texto,
  icone = '◇',
}: {
  titulo: string;
  texto: string;
  icone?: string;
}) {
  return (
    <Entrada>
      <Card style={styles.vazio}>
        <Text style={styles.vazioIcone}>{icone}</Text>
        <Text style={styles.vazioTitulo}>{titulo}</Text>
        <Text style={[styles.muted, styles.vazioTexto]}>{texto}</Text>
      </Card>
    </Entrada>
  );
}

export function BarraProgresso({
  percentual,
  altura = 10,
}: {
  percentual: number;
  altura?: number;
}) {
  const animado = useRef(new Animated.Value(0)).current;
  const alvo = Math.max(0, Math.min(100, percentual));
  useEffect(() => {
    Animated.timing(animado, {
      toValue: alvo,
      duration: 800,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: false,
    }).start();
  }, [animado, alvo]);
  return (
    <View style={[styles.barraFundo, { height: altura, borderRadius: altura / 2 }]}>
      <Animated.View
        style={[
          styles.barraCheia,
          {
            borderRadius: altura / 2,
            width: animado.interpolate({
              inputRange: [0, 100],
              outputRange: ['0%', '100%'],
            }),
          },
        ]}
      />
    </View>
  );
}

/** Anel de progresso animado, desenhado com meios-círculos. */
export function AnelProgresso({
  percentual,
  tamanho = 132,
  espessura = 13,
  children,
}: {
  percentual: number;
  tamanho?: number;
  espessura?: number;
  children?: React.ReactNode;
}) {
  const [graus, setGraus] = useState(0);
  const animado = useRef(new Animated.Value(0)).current;
  const alvo = Math.max(0, Math.min(100, percentual)) * 3.6;
  useEffect(() => {
    const id = animado.addListener(({ value }) => setGraus(value));
    Animated.timing(animado, {
      toValue: alvo,
      duration: 1000,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: false,
    }).start();
    return () => animado.removeListener(id);
  }, [animado, alvo]);

  const metade = (lado: 'direita' | 'esquerda', rotacao: number) => (
    <View
      style={{
        position: 'absolute',
        top: 0,
        width: tamanho / 2,
        height: tamanho,
        overflow: 'hidden',
        left: lado === 'direita' ? tamanho / 2 : 0,
      }}
    >
      <View
        style={{
          position: 'absolute',
          top: 0,
          left: lado === 'direita' ? -tamanho / 2 : 0,
          width: tamanho,
          height: tamanho,
          borderRadius: tamanho / 2,
          borderWidth: espessura,
          borderTopColor: colors.accent,
          borderRightColor: colors.accent,
          borderBottomColor: 'transparent',
          borderLeftColor: 'transparent',
          transform: [{ rotate: `${rotacao}deg` }],
        }}
      />
    </View>
  );

  return (
    <View style={{ width: tamanho, height: tamanho }}>
      <View
        style={{
          position: 'absolute',
          width: tamanho,
          height: tamanho,
          borderRadius: tamanho / 2,
          borderWidth: espessura,
          borderColor: colors.surfaceAlt,
        }}
      />
      {metade('direita', 45 - 180 + Math.min(graus, 180))}
      {graus > 180 ? metade('esquerda', 45 - 180 + graus) : null}
      <View style={styles.anelCentro}>{children}</View>
    </View>
  );
}

/** Escala com folga para os eixos: regua Y legivel (min/meio/max). */
function escalaGrafico(numeros: number[]) {
  const max = Math.max(...numeros);
  const min = Math.min(...numeros);
  const faixa = max - min;
  const folga = faixa > 0 ? faixa * 0.35 : Math.max(1, Math.abs(max) * 0.1);
  const eixoMax = max + folga;
  const eixoMin = min - folga;
  return {
    eixoMax,
    eixoMin,
    ticks: [eixoMax, (eixoMax + eixoMin) / 2, eixoMin],
  };
}

function formatarTick(valor: number, unidade: string) {
  const texto = Number.isInteger(valor)
    ? String(valor)
    : valor.toFixed(1).replace('.', ',').replace(',0', '');
  return `${texto}${unidade}`;
}

function BarraAnimada({ altura, atraso }: { altura: number; atraso: number }) {
  const animado = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.timing(animado, {
      toValue: altura,
      duration: 700,
      delay: atraso,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: false,
    }).start();
  }, [animado, altura, atraso]);
  return <Animated.View style={[styles.graficoBarra, { height: animado }]} />;
}

/**
 * Barras alinhadas pela base, com regua no eixo Y (valores) e
 * datas legiveis no eixo X, uma sob cada barra.
 */
export function GraficoBarras({
  labels,
  valores,
  unidade = '',
}: {
  labels: string[];
  valores: (number | null)[];
  unidade?: string;
}) {
  const numeros = valores.filter(
    (v): v is number => typeof v === 'number' && Number.isFinite(v),
  );
  if (numeros.length === 0) {
    return <Text style={styles.muted}>Ainda sem dados para o gráfico.</Text>;
  }
  const { eixoMax, eixoMin, ticks } = escalaGrafico(numeros);
  const alturaPlot = 120;
  const alturaBarra = (v: number) =>
    Math.max(4, ((v - eixoMin) / (eixoMax - eixoMin)) * alturaPlot);
  return (
    <View style={styles.graficoCaixa}>
      <View style={styles.graficoEixoY}>
        {ticks.map((tick, i) => (
          <Text
            key={i}
            style={[styles.graficoTickY, { top: [13, 73, 126][i] }]}
            numberOfLines={1}
          >
            {formatarTick(tick, unidade)}
          </Text>
        ))}
      </View>
      <View style={styles.graficoPlotColuna}>
        <View style={[styles.graficoPlot, { height: alturaPlot + 20 }]}>
          {[0, 0.5, 1].map((f) => (
            <View
              key={f}
              style={[
                styles.graficoGrade,
                { top: 20 + alturaPlot * f, left: 0, right: 0 },
              ]}
            />
          ))}
          <View style={styles.graficoBarrasLinha}>
            {valores.map((valor, i) => (
              <View
                key={`${labels[i] ?? i}-${i}`}
                style={styles.graficoColuna}
              >
                <Text style={styles.graficoValor} numberOfLines={1}>
                  {valor === null ? '—' : formatarTick(valor, unidade)}
                </Text>
                <BarraAnimada
                  altura={valor === null ? 4 : alturaBarra(valor)}
                  atraso={i * 70}
                />
              </View>
            ))}
          </View>
        </View>
        <View style={styles.graficoEixoX}>
          {labels.map((rotulo, i) => (
            <Text
              key={`${rotulo}-${i}`}
              style={styles.graficoTickX}
              numberOfLines={1}
              adjustsFontSizeToFit
            >
              {rotulo}
            </Text>
          ))}
        </View>
      </View>
    </View>
  );
}

/**
 * Linha de evolucao com pontos, regua no eixo Y (valores), datas
 * no eixo X sob cada ponto e area sob a linha recortada dentro
 * do grafico (sem vazar para fora do card).
 */
export function GraficoLinha({
  labels,
  valores,
  unidade = '',
  altura = 150,
  area = false,
}: {
  labels: string[];
  valores: (number | null)[];
  unidade?: string;
  altura?: number;
  /** Preenchimento amarelo sob a linha (card da previa). */
  area?: boolean;
}) {
  const [largura, setLargura] = useState(0);
  const pontos = valores
    .map((v, i) => ({ v, i }))
    .filter((p): p is { v: number; i: number } => p.v !== null && Number.isFinite(p.v));
  if (pontos.length === 0) {
    return <Text style={styles.muted}>Ainda sem dados para o gráfico.</Text>;
  }
  const { eixoMax, eixoMin, ticks } = escalaGrafico(pontos.map((p) => p.v));
  const margemEsquerda = 56;
  const margemDireita = 16;
  const topo = 24;
  const base = altura - 8;
  const util = Math.max(0, largura - margemEsquerda - margemDireita);
  const x = (i: number) =>
    margemEsquerda +
    (valores.length <= 1 ? util / 2 : (i / (valores.length - 1)) * util);
  const y = (v: number) =>
    topo + (1 - (v - eixoMin) / (eixoMax - eixoMin)) * (base - topo);
  const ultimo = pontos[pontos.length - 1];

  // Area sob a linha em tiras finas interpoladas, sempre dentro
  // do plot: nada de retangulo vazando para fora do card.
  const tiras: { left: number; width: number; top: number }[] = [];
  if (area && largura > 0 && pontos.length > 1) {
    const total = 48;
    const xIni = x(pontos[0]!.i);
    const xFim = x(ultimo!.i);
    for (let k = 0; k < total; k += 1) {
      const xk = xIni + ((xFim - xIni) * k) / total;
      let yk = y(ultimo!.v);
      for (let sIdx = 1; sIdx < pontos.length; sIdx += 1) {
        const a = pontos[sIdx - 1]!;
        const b = pontos[sIdx]!;
        if (xk <= x(b.i) || sIdx === pontos.length - 1) {
          const fracao =
            x(b.i) === x(a.i) ? 0 : (xk - x(a.i)) / (x(b.i) - x(a.i));
          yk = y(a.v) + (y(b.v) - y(a.v)) * Math.max(0, Math.min(1, fracao));
          break;
        }
      }
      tiras.push({
        left: xk,
        width: Math.max(1, (xFim - xIni) / total + 1),
        top: yk,
      });
    }
  }

  return (
    <View>
      <View
        style={{ height: altura, overflow: 'hidden' }}
        onLayout={(e) => setLargura(e.nativeEvent.layout.width)}
      >
        {ticks.map((tick, i) => (
          <View key={i}>
            <View
              style={[
                styles.graficoGrade,
                { top: y(tick), left: margemEsquerda, right: 0 },
              ]}
            />
            <Text
              style={[styles.graficoTickYLinha, { top: y(tick) - 8 }]}
              numberOfLines={1}
            >
              {formatarTick(tick, unidade)}
            </Text>
          </View>
        ))}
        <View
          style={[
            styles.graficoEixoVertical,
            { left: margemEsquerda, top: topo, height: base - topo },
          ]}
        />
        {tiras.map((tira, i) => (
          <View
            key={`area-${i}`}
            style={[
              styles.graficoArea,
              {
                left: tira.left,
                width: tira.width,
                top: tira.top,
                height: Math.max(0, base - tira.top),
              },
            ]}
          />
        ))}
        {largura > 0
          ? pontos.slice(1).map((p, k) => {
              const anterior = pontos[k];
              if (!anterior) return null;
              const x1 = x(anterior.i);
              const y1 = y(anterior.v);
              const x2 = x(p.i);
              const y2 = y(p.v);
              const comprimento = Math.hypot(x2 - x1, y2 - y1);
              const angulo = (Math.atan2(y2 - y1, x2 - x1) * 180) / Math.PI;
              return (
                <View
                  key={p.i}
                  style={[
                    styles.graficoSegmento,
                    {
                      width: comprimento,
                      left: (x1 + x2) / 2 - comprimento / 2,
                      top: (y1 + y2) / 2 - 2,
                      transform: [{ rotate: `${angulo}deg` }],
                    },
                  ]}
                />
              );
            })
          : null}
        {largura > 0
          ? pontos.map((p) => (
              <View
                key={`ponto-${p.i}`}
                style={[
                  styles.graficoPonto,
                  p === ultimo && styles.graficoPontoUltimo,
                  { left: x(p.i) - 5, top: y(p.v) - 5 },
                ]}
              />
            ))
          : null}
        {largura > 0 && ultimo ? (
          <Text
            style={[
              styles.graficoUltimoValor,
              {
                left: Math.min(Math.max(x(ultimo.i) - 30, margemEsquerda), Math.max(largura - 64, 0)),
                top: Math.max(y(ultimo.v) - 26, 0),
              },
            ]}
          >
            {formatarTick(ultimo.v, unidade)}
          </Text>
        ) : null}
      </View>
      <View style={{ height: 20, marginLeft: margemEsquerda, marginRight: margemDireita }}>
        {largura > 0
          ? labels.map((rotulo, i) => (
              <Text
                key={`${rotulo}-${i}`}
                style={[
                  styles.graficoTickXLinha,
                  {
                    left: Math.max(
                      0,
                      Math.min(
                        (valores.length <= 1
                          ? util / 2
                          : (i / (valores.length - 1)) * util) - 28,
                        Math.max(util - 56, 0),
                      ),
                    ),
                  },
                ]}
                numberOfLines={1}
              >
                {rotulo}
              </Text>
            ))
          : null}
      </View>
    </View>
  );
}


/** Selo pill da previa: Nova/Lida, Ativo, Treino de hoje etc. */
export function Selo({
  texto,
  tom = 'amarelo',
}: {
  texto: string;
  tom?: 'amarelo' | 'verde' | 'neutro' | 'vermelho' | 'escuro';
}) {
  return (
    <View
      style={[
        styles.selo,
        tom === 'amarelo' && styles.seloAmarelo,
        tom === 'verde' && styles.seloVerde,
        tom === 'neutro' && styles.seloNeutro,
        tom === 'vermelho' && styles.seloVermelho,
        tom === 'escuro' && styles.seloEscuro,
      ]}
    >
      <Text
        style={[
          styles.seloTexto,
          (tom === 'amarelo' || tom === 'verde') && styles.seloTextoEscuro,
          tom === 'escuro' && styles.seloTextoAmarelo,
          tom === 'vermelho' && styles.seloTextoClaro,
        ]}
      >
        {texto}
      </Text>
    </View>
  );
}

/**
 * Delta colorido dos KPIs da previa. `bomQuando` diz qual sinal
 * e positivo para aquele numero (peso caindo pode ser bom);
 * sem delta real, nao renderiza nada (nunca numero inventado).
 */
export function Delta({
  texto,
  valor,
  bomQuando = 'sobe',
}: {
  texto: string | null;
  valor: number | null;
  bomQuando?: 'sobe' | 'desce' | 'neutro';
}) {
  if (!texto || valor === null) return null;
  const bom =
    bomQuando === 'neutro' || valor === 0
      ? null
      : bomQuando === 'sobe'
        ? valor > 0
        : valor < 0;
  return (
    <Text
      style={[
        styles.delta,
        bom === true && styles.deltaBom,
        bom === false && styles.deltaRuim,
      ]}
    >
      {valor > 0 ? '▲ ' : valor < 0 ? '▼ ' : ''}
      {texto}
    </Text>
  );
}

/** Segmentado Pix | Cartao | Boleto da previa. */
export function Segmentado<T extends string>({
  opcoes,
  valor,
  aoTrocar,
}: {
  opcoes: { id: T; rotulo: string }[];
  valor: T;
  aoTrocar: (id: T) => void;
}) {
  return (
    <View style={styles.segmentado}>
      {opcoes.map((opcao) => {
        const ativo = opcao.id === valor;
        return (
          <Pressable
            key={opcao.id}
            style={[styles.segmentoBotao, ativo && styles.segmentoAtivo]}
            onPress={() => {
              vibrar(10);
              aoTrocar(opcao.id);
            }}
            accessibilityRole="tab"
            accessibilityState={{ selected: ativo }}
            accessibilityLabel={opcao.rotulo}
          >
            <Text
              style={[
                styles.segmentoTexto,
                ativo && styles.segmentoTextoAtivo,
              ]}
            >
              {opcao.rotulo}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

export interface BarraSemana {
  rotulo: string;
  percentual: number | null;
  hoje?: boolean;
}

/** Barras Seg-Dom da frequencia semanal (previa). */
export function BarrasSemana({ dias }: { dias: BarraSemana[] }) {
  return (
    <View style={styles.semana}>
      {dias.map((dia) => (
        <View key={dia.rotulo} style={styles.semanaColuna}>
          <View style={styles.semanaTrilho}>
            {dia.percentual !== null ? (
              <View
                style={[
                  styles.semanaBarra,
                  dia.percentual >= 100 && styles.semanaBarraCheia,
                  {
                    height: `${Math.max(6, Math.min(100, dia.percentual))}%`,
                  },
                ]}
              />
            ) : null}
          </View>
          <Text
            style={[styles.semanaRotulo, dia.hoje && styles.semanaHoje]}
          >
            {dia.rotulo}
          </Text>
        </View>
      ))}
    </View>
  );
}


export interface DialogoDados {
  titulo: string;
  mensagem: string;
  icone?: string;
  textoConfirmar?: string;
  textoCancelar?: string;
  perigo?: boolean;
  somenteOk?: boolean;
  aoConfirmar?: () => void;
}

/**
 * Confirmacao/aviso no padrao visual do app: fundo escurecido,
 * card grafite com borda amarela e botoes do sistema WayGym.
 * Nada de Alert branco do Android/iOS fora do padrao.
 */
export function Dialogo({
  dados,
  aoFechar,
  carregando = false,
}: {
  dados: DialogoDados | null;
  aoFechar: () => void;
  carregando?: boolean;
}) {
  const progresso = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    if (!dados) return;
    progresso.setValue(0);
    Animated.spring(progresso, {
      toValue: 1,
      friction: 9,
      tension: 90,
      useNativeDriver: true,
    }).start();
  }, [dados, progresso]);
  if (!dados) return null;
  return (
    <Modal visible transparent animationType="fade" onRequestClose={aoFechar}>
    <View style={styles.dialogoFundo}>
      <Pressable
        style={styles.dialogoToqueFundo}
        onPress={carregando ? undefined : aoFechar}
        accessibilityLabel="Fechar"
      />
      <Animated.View
        style={[
          styles.dialogoCard,
          {
            opacity: progresso,
            transform: [
              {
                translateY: progresso.interpolate({
                  inputRange: [0, 1],
                  outputRange: [36, 0],
                }),
              },
              {
                scale: progresso.interpolate({
                  inputRange: [0, 1],
                  outputRange: [0.96, 1],
                }),
              },
            ],
          },
        ]}
      >
        <View style={styles.dialogoBrilho} />
        <View
          style={[
            styles.dialogoIconeCaixa,
            dados.perigo && styles.dialogoIconePerigo,
          ]}
        >
          <Text style={styles.dialogoIcone}>{dados.icone ?? '◆'}</Text>
        </View>
        <Text style={styles.dialogoTitulo}>{dados.titulo}</Text>
        <Text style={styles.dialogoMensagem}>{dados.mensagem}</Text>
        <View style={styles.dialogoAcoes}>
          {!dados.somenteOk ? (
            <View style={styles.dialogoAcao}>
              <Botao
                texto={dados.textoCancelar ?? 'Cancelar'}
                aoTocar={aoFechar}
                variante="secundario"
                desabilitado={carregando}
              />
            </View>
          ) : null}
          <View style={styles.dialogoAcao}>
            <Botao
              texto={dados.textoConfirmar ?? 'Confirmar'}
              aoTocar={() => {
                if (dados.aoConfirmar) dados.aoConfirmar();
                else aoFechar();
              }}
              variante={dados.perigo ? 'perigo' : 'primario'}
              carregando={carregando}
            />
          </View>
        </View>
      </Animated.View>
    </View>
    </Modal>
  );
}

const FUSO_BR = 'America/Sao_Paulo';

export function formatarData(iso: string | null | undefined): string {
  if (!iso) return '—';
  const pura = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso.trim());
  if (pura) return `${pura[3]}/${pura[2]}/${pura[1]}`;
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return iso;
  return data.toLocaleDateString('pt-BR', { timeZone: FUSO_BR });
}

export function formatarDataHora(iso: string | null | undefined): string {
  if (!iso) return '—';
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return iso;
  return `${data.toLocaleDateString('pt-BR', { timeZone: FUSO_BR })} às ${data.toLocaleTimeString('pt-BR', {
    hour: '2-digit',
    minute: '2-digit',
    timeZone: FUSO_BR,
  })}`;
}

/** Mascara de digitacao dd/mm/aaaa para campo de data. */
export function mascaraDataBR(texto: string): string {
  const digitos = texto.replace(/\D/g, '').slice(0, 8);
  if (digitos.length <= 2) return digitos;
  if (digitos.length <= 4) return `${digitos.slice(0, 2)}/${digitos.slice(2)}`;
  return `${digitos.slice(0, 2)}/${digitos.slice(2, 4)}/${digitos.slice(4)}`;
}

/** dd/mm/aaaa valido -> aaaa-mm-dd (formato que o servidor espera). */
export function dataBRParaISO(texto: string): string | null {
  const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(texto.trim());
  if (!m) return null;
  const dia = Number(m[1]);
  const mes = Number(m[2]);
  const ano = Number(m[3]);
  const data = new Date(ano, mes - 1, dia);
  if (
    data.getFullYear() !== ano ||
    data.getMonth() !== mes - 1 ||
    data.getDate() !== dia
  ) {
    return null;
  }
  return `${m[3]}-${m[2]}-${m[1]}`;
}

/** aaaa-mm-dd (ou ISO) -> dd/mm/aaaa para preencher o campo. */
export function dataISOParaBR(iso: string | null | undefined): string {
  if (!iso) return '';
  const formatada = formatarData(iso);
  return formatada === '—' ? '' : formatada;
}

export const styles = StyleSheet.create({
  tela: { flex: 1, backgroundColor: colors.bg },
  conteudo: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.lg,
    paddingBottom: 120,
    gap: spacing.md,
  },
  cabecalho: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  cabecalhoTexto: { flex: 1, gap: 3 },
  titulo: { color: colors.text, fontSize: 30, fontWeight: '900', letterSpacing: -0.5 },
  subtitulo: { color: colors.muted, fontSize: 15 },
  card: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.lg,
    padding: spacing.md,
    gap: spacing.sm,
    ...sombra,
  },
  cardDestaque: {
    backgroundColor: colors.surfaceViva,
    borderColor: colors.accentEscuro,
  },
  secao: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginTop: spacing.sm,
  },
  secaoTitulo: { color: colors.text, fontSize: 19, fontWeight: '800' },
  secaoAcao: { color: colors.accent, fontSize: 14, fontWeight: '700' },
  avatar: {
    backgroundColor: colors.accent,
    alignItems: 'center',
    justifyContent: 'center',
    ...glowAmarelo,
  },
  avatarTexto: { color: colors.onAccent, fontWeight: '900' },
  chip: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: spacing.md,
    paddingVertical: 9,
    minHeight: 40,
    justifyContent: 'center',
  },
  chipAtivo: { backgroundColor: colors.accent, borderColor: colors.accent },
  chipTexto: { color: colors.text, fontWeight: '700', fontSize: 14 },
  chipTextoAtivo: { color: colors.onAccent },
  botao: {
    minHeight: 56,
    borderRadius: radius.md,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
  },
  botaoPrimario: { backgroundColor: colors.accent, ...glowAmarelo },
  botaoSecundario: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
  },
  botaoPerigo: {
    backgroundColor: 'transparent',
    borderColor: colors.danger,
    borderWidth: 1,
  },
  botaoInativo: { opacity: 0.45 },
  botaoTexto: { fontSize: 16, fontWeight: '800' },
  botaoTextoPrimario: { color: colors.onAccent },
  botaoTextoSecundario: { color: colors.text },
  botaoTextoPerigo: { color: colors.danger },
  botaoEscuro: { backgroundColor: colors.onAccent },
  botaoTextoEscuro: { color: colors.accent },
  selo: {
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 4,
    alignSelf: 'flex-start',
  },
  seloAmarelo: { backgroundColor: colors.accent },
  seloVerde: { backgroundColor: colors.success },
  seloNeutro: { backgroundColor: colors.surfaceAlt },
  seloVermelho: { backgroundColor: colors.danger },
  seloEscuro: { backgroundColor: 'rgba(22,19,0,0.16)' },
  seloTexto: { color: colors.muted, fontSize: 11, fontWeight: '900' },
  seloTextoEscuro: { color: colors.onAccent },
  seloTextoAmarelo: { color: colors.accent },
  seloTextoClaro: { color: '#FFFFFF' },
  delta: { color: colors.muted, fontSize: 12, fontWeight: '800' },
  deltaBom: { color: colors.success },
  deltaRuim: { color: colors.danger },
  segmentado: {
    flexDirection: 'row',
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 999,
    padding: 4,
    gap: 4,
  },
  segmentoBotao: {
    flex: 1,
    minHeight: 44,
    borderRadius: 999,
    alignItems: 'center',
    justifyContent: 'center',
  },
  segmentoAtivo: { backgroundColor: colors.accent, ...glowAmarelo },
  segmentoTexto: { color: colors.muted, fontSize: 15, fontWeight: '800' },
  segmentoTextoAtivo: { color: colors.onAccent },
  semana: { flexDirection: 'row', gap: spacing.xs, alignItems: 'flex-end' },
  semanaColuna: { flex: 1, alignItems: 'center', gap: 6 },
  semanaTrilho: {
    width: '72%',
    maxWidth: 30,
    height: 92,
    borderRadius: 9,
    backgroundColor: colors.surfaceAlt,
    justifyContent: 'flex-end',
    overflow: 'hidden',
  },
  semanaBarra: {
    width: '100%',
    backgroundColor: colors.accentEscuro,
    borderTopLeftRadius: 9,
    borderTopRightRadius: 9,
  },
  semanaBarraCheia: { backgroundColor: colors.accent },
  semanaRotulo: { color: colors.mutedFraco, fontSize: 11, fontWeight: '800' },
  semanaHoje: { color: colors.accent },
  graficoArea: {
    position: 'absolute',
    backgroundColor: colors.accent,
    opacity: 0.14,
  },
  skeletonTela: {
    flex: 1,
    backgroundColor: colors.bg,
    padding: spacing.md,
    paddingTop: spacing.lg,
    gap: spacing.md,
  },
  skeletonLinha: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.sm },
  skeleton: { backgroundColor: colors.surfaceAlt, borderRadius: radius.md },
  muted: { color: colors.muted, fontSize: 15, lineHeight: 21 },
  erroIcone: { color: colors.danger, fontSize: 26 },
  erroTitulo: { color: colors.text, fontSize: 18, fontWeight: '800' },
  vazio: { alignItems: 'center', paddingVertical: spacing.lg },
  vazioIcone: { color: colors.accent, fontSize: 34, fontWeight: '900' },
  vazioTitulo: { color: colors.text, fontSize: 18, fontWeight: '800', textAlign: 'center' },
  vazioTexto: { textAlign: 'center' },
  barraFundo: { backgroundColor: colors.surfaceAlt, overflow: 'hidden' },
  barraCheia: { height: '100%', backgroundColor: colors.accent },
  anelCentro: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 1,
  },
  graficoCaixa: { flexDirection: 'row', gap: spacing.xs },
  graficoEixoY: { width: 52, height: 140, position: 'relative' },
  graficoTickY: {
    position: 'absolute',
    right: 0,
    color: colors.mutedFraco,
    fontSize: 11,
    fontWeight: '700',
  },
  graficoPlotColuna: { flex: 1 },
  graficoPlot: {
    borderLeftWidth: 1,
    borderBottomWidth: 1,
    borderColor: colors.border,
    overflow: 'hidden',
  },
  graficoBarrasLinha: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: spacing.xs,
    paddingHorizontal: spacing.xs,
  },
  graficoColuna: {
    flex: 1,
    height: '100%',
    alignItems: 'center',
    justifyContent: 'flex-end',
    gap: 4,
  },
  graficoEixoX: {
    flexDirection: 'row',
    gap: spacing.xs,
    paddingHorizontal: spacing.xs,
    marginTop: 5,
  },
  graficoTickX: {
    flex: 1,
    color: colors.mutedFraco,
    fontSize: 11,
    fontWeight: '700',
    textAlign: 'center',
  },
  graficoTickYLinha: {
    position: 'absolute',
    left: 0,
    width: 48,
    textAlign: 'right',
    color: colors.mutedFraco,
    fontSize: 11,
    fontWeight: '700',
  },
  graficoTickXLinha: {
    position: 'absolute',
    top: 3,
    width: 56,
    textAlign: 'center',
    color: colors.mutedFraco,
    fontSize: 11,
    fontWeight: '700',
  },
  graficoEixoVertical: {
    position: 'absolute',
    width: 1,
    backgroundColor: colors.border,
  },
  graficoBarra: {
    width: '68%',
    minWidth: 14,
    backgroundColor: colors.accent,
    borderTopLeftRadius: 7,
    borderTopRightRadius: 7,
  },
  graficoValor: { color: colors.text, fontSize: 11, fontWeight: '700' },
  graficoLabel: { color: colors.mutedFraco, fontSize: 10, flex: 1, textAlign: 'center' },
  graficoGrade: {
    position: 'absolute',
    left: 0,
    right: 0,
    height: 1,
    backgroundColor: colors.border,
    opacity: 0.55,
  },
  graficoSegmento: {
    position: 'absolute',
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.accent,
  },
  graficoPonto: {
    position: 'absolute',
    width: 10,
    height: 10,
    borderRadius: 5,
    backgroundColor: colors.bg,
    borderWidth: 3,
    borderColor: colors.accent,
  },
  graficoPontoUltimo: { backgroundColor: colors.accent },
  graficoUltimoValor: {
    position: 'absolute',
    width: 64,
    textAlign: 'center',
    color: colors.accent,
    fontSize: 14,
    fontWeight: '900',
  },
  graficoRotulos: { flexDirection: 'row', marginTop: 2 },
  pressionavelInterno: { flex: 1 },
  dialogoFundo: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    zIndex: 60,
    elevation: 60,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.lg,
    backgroundColor: 'rgba(5,5,7,0.78)',
  },
  dialogoToqueFundo: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
  },
  dialogoCard: {
    width: '100%',
    maxWidth: 420,
    backgroundColor: colors.surfaceViva,
    borderColor: colors.accentEscuro,
    borderWidth: 1,
    borderRadius: radius.xl,
    padding: spacing.lg,
    gap: spacing.sm,
    overflow: 'hidden',
    ...sombra,
  },
  dialogoBrilho: {
    position: 'absolute',
    right: -70,
    top: -70,
    width: 180,
    height: 180,
    borderRadius: 90,
    backgroundColor: colors.accent,
    opacity: 0.12,
  },
  dialogoIconeCaixa: {
    width: 54,
    height: 54,
    borderRadius: 27,
    backgroundColor: colors.accent,
    alignItems: 'center',
    justifyContent: 'center',
    ...glowAmarelo,
  },
  dialogoIconePerigo: { backgroundColor: colors.danger },
  dialogoIcone: { color: colors.onAccent, fontSize: 24, fontWeight: '900' },
  dialogoTitulo: { color: colors.text, fontSize: 22, fontWeight: '900' },
  dialogoMensagem: { color: colors.muted, fontSize: 15, lineHeight: 22 },
  dialogoAcoes: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.sm },
  dialogoAcao: { flex: 1 },
});
