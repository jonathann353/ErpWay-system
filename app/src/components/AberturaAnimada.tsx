import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AccessibilityInfo,
  Animated,
  Easing,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { LogoW } from '../screens/LoginScreen';
import BrilhoRadial from './BrilhoRadial';
import { colors, radius, sombra, spacing } from '../theme';

// Abertura do app igual a abertura da versao web no celular
// (templates/accounts/login.html + static/css/animacoes.css +
// static/js/animacoes.js): fundo #060607 com brilho radial e
// vinheta, 150 particulas amarelas subindo, 3 aneis elipticos
// grandes inclinados girando em sentidos alternados, logo W
// de 72px, GESTAO PARA ACADEMIAS, WAY SYSTEMS em degrade
// branco->amarelo, SUA ACADEMIA, SOB CONTROLE, linha amarela
// crescendo, barra dourada e botao Pular, com entradas
// escalonadas nos mesmos tempos do web. Pos-login mantem as
// variantes por papel: admin variacao da 1 (particulas +
// aneis), aluno versao 2 (barra/placas), instrutor versao 3
// (grade W + grafico). Pulavel, barra no progresso real de
// quem chama e tela do papel montada atras (sem tela preta).
export type PapelAnimacao = 'abertura' | 'admin' | 'instrutor' | 'aluno';

export const VARIANTE_POR_PAPEL: Record<PapelAnimacao, string> = {
  abertura: 'particulas',
  admin: 'particulas',
  instrutor: 'grade',
  aluno: 'barra',
};

export const DURACAO_ABERTURA_MS = 10000;
export const DURACAO_POS_LOGIN_MS: Record<string, number> = {
  admin: 3000,
  instrutor: 3000,
  aluno: 2600,
};

// Amarelo da animacao web (--anim / #ffd000 do animacoes.css).
const AMARELO = '#FFD000';

interface CartaoReal {
  rotulo: string;
  valor: string;
}

interface Props {
  papel: PapelAnimacao;
  nome?: string | null;
  academia?: string | null;
  etapa: string;
  progresso: number;
  aoPular: () => void;
  rotuloPular?: string;
  // Cards so com dado real de quem chama; sem dado, sem card
  // (nunca numero inventado na abertura).
  cards?: CartaoReal[];
}

// Pseudo-aleatorio deterministico: mesma distribuicao a cada
// abertura, sem Math.random mudando o desenho entre renders.
function aleatorio(semente: number) {
  const x = Math.sin(semente * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

interface Ponto {
  esquerda: number;
  z: number;
  tamanho: number;
  velocidade: number;
  fase: number;
}

function Particula({
  ponto,
  altura,
  reduzido,
}: {
  ponto: Ponto;
  altura: number;
  reduzido: boolean;
}) {
  const subida = useRef(new Animated.Value(ponto.fase)).current;
  // Web: p.y -= velocidade * z a cada quadro (~60/s), volta
  // para baixo ao sair pelo topo.
  const duracao = Math.min(
    90000,
    ((altura + 24) / (ponto.velocidade * ponto.z * 60)) * 1000,
  );
  useEffect(() => {
    if (reduzido) return;
    let loop: Animated.CompositeAnimation | null = null;
    const primeira = Animated.timing(subida, {
      toValue: 1,
      duration: duracao * (1 - ponto.fase),
      easing: Easing.linear,
      useNativeDriver: true,
    });
    primeira.start(({ finished }) => {
      if (!finished) return;
      subida.setValue(0);
      loop = Animated.loop(
        Animated.timing(subida, {
          toValue: 1,
          duration: duracao,
          easing: Easing.linear,
          useNativeDriver: true,
        }),
      );
      loop.start();
    });
    return () => {
      primeira.stop();
      loop?.stop();
    };
  }, [subida, duracao, ponto.fase, reduzido]);
  const diametro = Math.max(1.5, ponto.tamanho * ponto.z * 2);
  return (
    <Animated.View
      style={[
        styles.particula,
        {
          left: `${ponto.esquerda * 100}%`,
          width: diametro,
          height: diametro,
          borderRadius: diametro / 2,
          opacity: 0.18 + ponto.z * 0.24,
          transform: [
            {
              translateY: subida.interpolate({
                inputRange: [0, 1],
                outputRange: [altura + 12, -12],
              }),
            },
          ],
        },
      ]}
    />
  );
}

function Anel({
  indice,
  reduzido,
}: {
  indice: number;
  reduzido: boolean;
}) {
  const giro = useRef(new Animated.Value(0)).current;
  const pulso = useRef(new Animated.Value(0)).current;
  // Web: elipses de raio (180+i*75) x (60+i*35), centradas no
  // meio da tela, girando tempo*(i%2?1:-1) com tempo += 0.008
  // por quadro: uma volta a cada ~13s, sentidos alternados, e
  // o raio x respirando com sin(tempo)*12.
  const largura = 360 + indice * 150;
  const altura = 120 + indice * 70;
  useEffect(() => {
    if (reduzido) return;
    // Oval de galaxia: inclinacao diagonal fixa oscilando
    // poucos graus, nunca gira ate ficar vertical.
    const loopGiro = Animated.loop(
      Animated.sequence([
        Animated.timing(giro, {
          toValue: 1,
          duration: 6500,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: true,
        }),
        Animated.timing(giro, {
          toValue: 0,
          duration: 6500,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: true,
        }),
      ]),
    );
    const loopPulso = Animated.loop(
      Animated.sequence([
        Animated.timing(pulso, {
          toValue: 1,
          duration: 6500,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: true,
        }),
        Animated.timing(pulso, {
          toValue: 0,
          duration: 6500,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: true,
        }),
      ]),
    );
    loopGiro.start();
    loopPulso.start();
    return () => {
      loopGiro.stop();
      loopPulso.stop();
    };
  }, [giro, pulso, reduzido]);
  const sentido = indice % 2 ? 1 : -1;
  return (
    <Animated.View
      style={[
        styles.anel,
        {
          width: largura,
          height: altura,
          marginLeft: -largura / 2,
          marginTop: -altura / 2,
          borderColor: `rgba(255,208,0,${0.13 - indice * 0.028})`,
          transform: [
            {
              rotate: reduzido
                ? `${sentido * (24 + indice * 7)}deg`
                : giro.interpolate({
                    inputRange: [0, 1],
                    outputRange: [
                      `${sentido * (19 + indice * 7)}deg`,
                      `${sentido * (29 + indice * 7)}deg`,
                    ],
                  }),
            },
            {
              scaleX: reduzido
                ? 1
                : pulso.interpolate({
                    inputRange: [0, 1],
                    outputRange: [1 - 12 / largura, 1 + 12 / largura],
                  }),
            },
          ],
        },
      ]}
    />
  );
}

function Particulas({ reduzido }: { reduzido: boolean }) {
  const { height } = useWindowDimensions();
  // Web: 150 pontos, z entre 0.3 e 2.3, tamanho ate 2 e
  // velocidade entre 0.2 e 1.0 por quadro.
  const pontos = useMemo<Ponto[]>(
    () =>
      Array.from({ length: 150 }, (_, i) => ({
        esquerda: aleatorio(i + 1),
        z: aleatorio(i + 301) * 2 + 0.3,
        tamanho: aleatorio(i + 601) * 2,
        velocidade: aleatorio(i + 901) * 0.8 + 0.2,
        fase: aleatorio(i + 1201),
      })),
    [],
  );
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      {pontos.map((ponto, i) => (
        <Particula key={i} ponto={ponto} altura={height} reduzido={reduzido} />
      ))}
      {[0, 1, 2].map((anel) => (
        <Anel key={anel} indice={anel} reduzido={reduzido} />
      ))}
    </View>
  );
}

// Vinheta do web (.anim-veu): radial transparente no centro
// escurecendo para rgba(0,0,0,.68) nas bordas. Aneis
// concentricos com alfa pequeno somam o escurecimento para
// fora, sem disco solido.
function Veu() {
  const { width, height } = useWindowDimensions();
  const camadas = 16;
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      {Array.from({ length: camadas }, (_, i) => {
        const fracao = 0.18 + (i / camadas) * 1.05;
        const w = width * 1.5 * fracao;
        const h = height * 1.25 * fracao;
        return (
          <View
            key={i}
            style={{
              position: 'absolute',
              left: '50%',
              top: '50%',
              width: w,
              height: h,
              marginLeft: -w / 2,
              marginTop: -h / 2,
              borderRadius: Math.max(w, h) / 2,
              borderWidth: Math.max(width, height) / camadas,
              borderColor: 'rgba(0,0,0,0.055)',
            }}
          />
        );
      })}
    </View>
  );
}

// Titulo com o degrade do web: linear-gradient(90deg, #fff
// 30%, #ffd000 85%) recortado no texto. Sem biblioteca de
// degrade, cada letra recebe a cor da sua posicao.
function corDoTitulo(fracao: number) {
  const t = Math.max(0, Math.min(1, (fracao - 0.3) / 0.55));
  const r = Math.round(255 + (255 - 255) * t);
  const g = Math.round(255 + (208 - 255) * t);
  const b = Math.round(255 + (0 - 255) * t);
  return `rgb(${r},${g},${b})`;
}

function Titulo({ texto, tamanho }: { texto: string; tamanho: number }) {
  const letras = texto.toUpperCase().split('');
  return (
    <Text
      style={[styles.titulo, { fontSize: tamanho, lineHeight: tamanho * 1.02 }]}
      numberOfLines={2}
      adjustsFontSizeToFit
      minimumFontScale={0.55}
    >
      {letras.map((letra, i) => (
        <Text key={i} style={{ color: corDoTitulo(i / Math.max(1, letras.length - 1)) }}>
          {letra}
        </Text>
      ))}
    </Text>
  );
}

function BarraAluno({ reduzido }: { reduzido: boolean }) {
  const entrada = useRef(new Animated.Value(reduzido ? 1 : 0)).current;
  useEffect(() => {
    if (reduzido) return;
    Animated.timing(entrada, {
      toValue: 1,
      duration: 900,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  }, [entrada, reduzido]);
  const placas: { texto: string; altura: number; largura: number; lado: number }[] = [
    { texto: '20', altura: 132, largura: 40, lado: -1 },
    { texto: '15', altura: 110, largura: 34, lado: -1 },
    { texto: '10', altura: 88, largura: 29, lado: -1 },
    { texto: '10', altura: 88, largura: 29, lado: 1 },
    { texto: '15', altura: 110, largura: 34, lado: 1 },
    { texto: '20', altura: 132, largura: 40, lado: 1 },
  ];
  return (
    <View style={styles.haltere} accessibilityElementsHidden>
      {placas.slice(0, 3).map((placa, i) => (
        <Animated.View
          key={`e${placa.texto}-${i}`}
          style={[
            styles.placa,
            { width: placa.largura, height: placa.altura },
            {
              opacity: entrada,
              transform: [
                {
                  translateX: entrada.interpolate({
                    inputRange: [0, 1],
                    outputRange: [placa.lado * (90 - i * 18), 0],
                  }),
                },
              ],
            },
          ]}
        >
          <Text style={styles.placaTexto}>{placa.texto}</Text>
        </Animated.View>
      ))}
      <Animated.View
        style={[
          styles.eixo,
          { transform: [{ scaleX: entrada }], opacity: entrada },
        ]}
      />
      {placas.slice(3).map((placa, i) => (
        <Animated.View
          key={`d${placa.texto}-${i}`}
          style={[
            styles.placa,
            { width: placa.largura, height: placa.altura },
            {
              opacity: entrada,
              transform: [
                {
                  translateX: entrada.interpolate({
                    inputRange: [0, 1],
                    outputRange: [placa.lado * (54 + i * 18), 0],
                  }),
                },
              ],
            },
          ]}
        >
          <Text style={styles.placaTexto}>{placa.texto}</Text>
        </Animated.View>
      ))}
    </View>
  );
}

function GradeInstrutor({ reduzido }: { reduzido: boolean }) {
  const entrada = useRef(new Animated.Value(reduzido ? 1 : 0)).current;
  useEffect(() => {
    if (reduzido) return;
    Animated.timing(entrada, {
      toValue: 1,
      duration: 1400,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  }, [entrada, reduzido]);
  // Grade 7x5 formando W, a mesma da versao 3 do web.
  const blocos = Array.from({ length: 35 }, (_, i) => {
    const linha = Math.floor(i / 7);
    const coluna = i % 7;
    const aceso =
      coluna === 0 ||
      coluna === 6 ||
      (linha >= 2 && (coluna === 1 || coluna === 5)) ||
      (linha === 4 && coluna === 3) ||
      (linha === 3 && (coluna === 2 || coluna === 4));
    return { i, aceso };
  });
  const pontosGrafico = [54, 44, 48, 30, 34, 16, 8];
  return (
    <View style={styles.gradeCaixa} accessibilityElementsHidden>
      <View style={styles.grade}>
        {blocos.map(({ i, aceso }) => (
          <Animated.View
            key={i}
            style={[
              styles.bloco,
              aceso && styles.blocoAceso,
              {
                opacity: entrada.interpolate({
                  inputRange: [0, Math.min(1, i / 35 + 0.25), 1],
                  outputRange: [0.15, 1, 1],
                }),
                transform: [
                  {
                    scale: entrada.interpolate({
                      inputRange: [0, Math.min(1, i / 35 + 0.25), 1],
                      outputRange: [0.6, 1, 1],
                    }),
                  },
                ],
              },
            ]}
          />
        ))}
      </View>
      <View style={styles.grafico}>
        {pontosGrafico.slice(0, -1).map((y, i) => {
          const x1 = i * 52;
          const x2 = (i + 1) * 52;
          const y2 = pontosGrafico[i + 1] ?? y;
          const comprimento = Math.hypot(x2 - x1, y2 - y);
          const angulo = (Math.atan2(y2 - y, x2 - x1) * 180) / Math.PI;
          return (
            <Animated.View
              key={i}
              style={[
                styles.traco,
                {
                  left: x1,
                  top: y,
                  width: comprimento,
                  opacity: entrada.interpolate({
                    inputRange: [0.25 + i * 0.1, 0.45 + i * 0.1, 1],
                    outputRange: [0, 1, 1],
                  }),
                  transform: [{ rotate: `${angulo}deg` }],
                },
              ]}
            />
          );
        })}
      </View>
    </View>
  );
}

export default function AberturaAnimada({
  papel,
  nome,
  academia,
  etapa,
  progresso,
  aoPular,
  rotuloPular = 'Pular',
  cards,
}: Props) {
  const [reduzido, setReduzido] = useState(false);
  const { width } = useWindowDimensions();
  const barra = useRef(new Animated.Value(0)).current;
  // Entradas escalonadas do web: logo, titulo, subtitulo,
  // descricao, linha, barra e Pular.
  const entradas = useRef(
    Array.from({ length: 7 }, () => new Animated.Value(0)),
  ).current;
  const pct = Math.max(0, Math.min(100, Math.round(progresso)));

  useEffect(() => {
    let ativo = true;
    AccessibilityInfo.isReduceMotionEnabled()
      .then((valor) => {
        if (ativo) setReduzido(valor);
      })
      .catch(() => null);
    return () => {
      ativo = false;
    };
  }, []);

  useEffect(() => {
    if (reduzido) {
      entradas.forEach((valor) => valor.setValue(1));
      return;
    }
    // Tempos do animacoes.css: logo .9s, titulo 1.1s/.15s,
    // subtitulo .8s/.35s, descricao .8s/.7s, linha 1.4s/.8s,
    // barra .6s/.9s, Pular .8s/1s.
    const tempos: [number, number][] = [
      [900, 0],
      [1100, 150],
      [800, 350],
      [800, 700],
      [1400, 800],
      [600, 900],
      [800, 1000],
    ];
    const animacoes = entradas.map((valor, i) =>
      Animated.timing(valor, {
        toValue: 1,
        duration: tempos[i]?.[0] ?? 800,
        delay: tempos[i]?.[1] ?? 0,
        easing: Easing.out(Easing.cubic),
        useNativeDriver: true,
      }),
    );
    const conjunto = Animated.parallel(animacoes);
    conjunto.start();
    return () => conjunto.stop();
  }, [entradas, reduzido]);

  useEffect(() => {
    Animated.timing(barra, {
      toValue: pct / 100,
      duration: reduzido ? 1 : 300,
      easing: Easing.out(Easing.ease),
      useNativeDriver: false,
    }).start();
  }, [barra, pct, reduzido]);

  const variante = VARIANTE_POR_PAPEL[papel];
  const abertura = papel === 'abertura';
  const subtitulo =
    papel === 'admin'
      ? 'Painel da academia'
      : papel === 'instrutor'
        ? 'Área do instrutor'
        : papel === 'aluno'
          ? 'Seu treino'
          : 'Gestão para academias';
  // Abertura sempre Way Systems, como no web; pos-login usa o
  // nome da academia quando existe.
  const titulo = abertura ? 'Way Systems' : academia?.trim() || 'Way Systems';
  const descricao = abertura
    ? 'Sua academia, sob controle'
    : nome?.trim()
      ? `Bem-vindo, ${nome.trim().split(' ')[0]}`
      : 'Gestão para academias';
  // clamp(2.2rem, 8vw, 4.6rem) do web.
  const tamanhoTitulo = Math.max(35, Math.min(74, width * 0.08));
  const larguraBarra = Math.min(300, width * 0.7);

  const sobe = (indice: number, distancia = 16, escala = 1) => ({
    opacity: entradas[indice],
    transform: [
      {
        translateY: entradas[indice]?.interpolate({
          inputRange: [0, 1],
          outputRange: [distancia, 0],
        }),
      },
      {
        scale: entradas[indice]?.interpolate({
          inputRange: [0, 1],
          outputRange: [escala, 1],
        }),
      },
    ],
  });

  return (
    <Pressable
      style={styles.fundo}
      onPress={aoPular}
      accessibilityRole="button"
      accessibilityLabel={`${etapa} ${pct}%. Toque para pular.`}
    >
      <BrilhoRadial />
      {variante === 'particulas' ? <Particulas reduzido={reduzido} /> : null}
      <Veu />
      <View style={styles.centro}>
        <Animated.View style={sobe(0, 34, 0.7)}>
          {variante === 'grade' ? (
            <GradeInstrutor reduzido={reduzido} />
          ) : variante === 'barra' ? (
            <BarraAluno reduzido={reduzido} />
          ) : (
            <LogoW tamanho={72} />
          )}
        </Animated.View>
        <Animated.View style={sobe(2)}>
          <Text style={styles.subtitulo} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.7}>{subtitulo}</Text>
        </Animated.View>
        <Animated.View style={sobe(1, 48, 0.92)}>
          <Titulo texto={titulo} tamanho={tamanhoTitulo} />
        </Animated.View>
        <Animated.View style={sobe(3)}>
          <Text style={styles.descricao} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.7}>{descricao}</Text>
        </Animated.View>
        {cards && cards.length > 0 ? (
          <View style={styles.cards}>
            {cards.slice(0, 3).map((card) => (
              <View key={card.rotulo} style={styles.card}>
                <Text style={styles.cardValor}>{card.valor}</Text>
                <Text style={styles.cardRotulo}>{card.rotulo}</Text>
              </View>
            ))}
          </View>
        ) : (
          <Animated.View
            style={[styles.linha, { transform: [{ scaleX: entradas[4] }] }]}
          />
        )}
        <Animated.View style={[styles.barraCaixa, sobe(5)]}>
          <View
            style={[styles.barraFundo, { width: larguraBarra }]}
            accessibilityRole="progressbar"
            accessibilityValue={{ min: 0, max: 100, now: pct }}
          >
            <Animated.View
              style={[
                styles.barraPreenchimento,
                {
                  width: barra.interpolate({
                    inputRange: [0, 1],
                    outputRange: ['0%', '100%'],
                  }),
                },
              ]}
            >
              <View style={[styles.barraDegrade, { width: larguraBarra }]}>
                {Array.from({ length: 16 }, (_, i) => {
                  const t = i / 15;
                  const r = Math.round(184 + (255 - 184) * t);
                  const g = Math.round(134 + (208 - 134) * t);
                  const b = Math.round(11 + (0 - 11) * t);
                  return (
                    <View
                      key={i}
                      style={{ flex: 1, backgroundColor: `rgb(${r},${g},${b})` }}
                    />
                  );
                })}
              </View>
            </Animated.View>
          </View>
          <Text style={styles.etapa}>
            {etapa} <Text style={styles.pct}>{pct}%</Text>
          </Text>
        </Animated.View>
        <Animated.View style={sobe(6)}>
          <Pressable
            style={styles.pular}
            onPress={aoPular}
            accessibilityRole="button"
            accessibilityLabel={rotuloPular}
          >
            <Text style={styles.pularTexto}>{rotuloPular}</Text>
          </Pressable>
        </Animated.View>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  fundo: {
    flex: 1,
    backgroundColor: '#060607',
    alignItems: 'center',
    justifyContent: 'center',
    padding: 24,
    overflow: 'hidden',
  },
  particula: {
    position: 'absolute',
    top: 0,
    backgroundColor: AMARELO,
    shadowColor: AMARELO,
    shadowOpacity: 0.9,
    shadowRadius: 6,
    elevation: 2,
  },
  anel: {
    position: 'absolute',
    left: '50%',
    top: '50%',
    borderWidth: 1,
    borderRadius: 999,
    shadowColor: AMARELO,
    shadowOpacity: 0.5,
    shadowRadius: 8,
  },
  centro: {
    width: '100%',
    maxWidth: 760,
    alignItems: 'center',
    zIndex: 2,
  },
  subtitulo: {
    fontFamily: 'Inter_700Bold',
    marginTop: 22,
    color: AMARELO,
    letterSpacing: 4.6,
    textTransform: 'uppercase',
    fontSize: 11,
    fontWeight: '700',
    textAlign: 'center',
  },
  titulo: {
    fontFamily: 'Inter_900Black',
    marginTop: 9,
    fontWeight: '900',
    letterSpacing: 1.4,
    textAlign: 'center',
    textTransform: 'uppercase',
    textShadowColor: 'rgba(255,208,0,0.35)',
    textShadowRadius: 24,
    textShadowOffset: { width: 0, height: 0 },
  },
  descricao: {
    fontFamily: 'Inter_400Regular',
    marginTop: 13,
    color: '#A7A7AD',
    letterSpacing: 2.2,
    textTransform: 'uppercase',
    fontSize: 11,
    textAlign: 'center',
    alignSelf: 'stretch',
    paddingHorizontal: 8,
    includeFontPadding: false,
  },
  linha: {
    width: 220,
    height: 2,
    marginTop: 26,
    backgroundColor: AMARELO,
    shadowColor: AMARELO,
    shadowOpacity: 0.9,
    shadowRadius: 10,
    elevation: 4,
  },
  cards: {
    flexDirection: 'row',
    gap: spacing.sm,
    width: '100%',
    marginTop: spacing.lg,
  },
  card: {
    flex: 1,
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radius.md,
    paddingVertical: spacing.md,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    ...sombra,
  },
  cardValor: { color: colors.text, fontSize: 26, fontWeight: '900' },
  cardRotulo: {
    marginTop: 4,
    color: colors.muted,
    fontSize: 10,
    fontWeight: '800',
    letterSpacing: 1.4,
    textTransform: 'uppercase',
    textAlign: 'center',
  },
  barraCaixa: { alignItems: 'center' },
  barraFundo: {
    height: 5,
    marginTop: 19,
    borderRadius: 99,
    backgroundColor: 'rgba(255,255,255,0.12)',
    overflow: 'hidden',
  },
  barraPreenchimento: {
    height: '100%',
    borderRadius: 99,
    overflow: 'hidden',
  },
  barraDegrade: { height: '100%', flexDirection: 'row' },
  etapa: {
    marginTop: 10,
    color: '#9A9AA1',
    fontSize: 12,
    letterSpacing: 1.6,
    textTransform: 'uppercase',
    textAlign: 'center',
  },
  pct: { color: AMARELO, fontWeight: '700' },
  pular: {
    marginTop: 26,
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.25)',
    borderRadius: 99,
    paddingVertical: 9,
    paddingHorizontal: 19,
  },
  pularTexto: { color: '#D8D8DC', fontSize: 13 },
  haltere: {
    height: 150,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
  },
  placa: {
    borderRadius: 12,
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.18)',
    alignItems: 'center',
    justifyContent: 'center',
    ...sombra,
  },
  placaTexto: { color: colors.accent, fontWeight: '900', fontSize: 13 },
  eixo: {
    width: 118,
    height: 12,
    borderRadius: 99,
    backgroundColor: colors.accent,
    shadowColor: colors.accent,
    shadowOpacity: 0.65,
    shadowRadius: 12,
    elevation: 5,
  },
  gradeCaixa: { alignItems: 'center' },
  grade: {
    width: 7 * 24 + 6 * 6,
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  bloco: {
    width: 24,
    height: 24,
    borderRadius: 6,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.08)',
  },
  blocoAceso: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
    shadowColor: colors.accent,
    shadowOpacity: 0.65,
    shadowRadius: 10,
    elevation: 4,
  },
  grafico: {
    width: 312,
    height: 64,
    marginTop: spacing.md,
  },
  traco: {
    position: 'absolute',
    height: 3,
    borderRadius: 99,
    backgroundColor: colors.accent,
    transformOrigin: '0 50%',
  },
});
