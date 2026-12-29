import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AccessibilityInfo,
  Animated,
  Easing,
  Pressable,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { LogoW } from '../screens/LoginScreen';
import { colors, radius, sombra, spacing } from '../theme';

// Abertura do app nas mesmas variantes aprovadas no web:
// entrada/login e admin na versao 1 (particulas + aneis),
// aluno na versao 2 (barra e placas encaixando) e instrutor
// na versao 3 (grade KPI formando W + grafico). A animacao e
// pulavel, a barra acompanha o progresso real de quem chama e
// a tela do papel ja esta montada atras dela (sem tela preta).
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

function Particulas({ reduzido }: { reduzido: boolean }) {
  const pulso = useRef(new Animated.Value(0)).current;
  const pontos = useMemo(
    () =>
      Array.from({ length: 42 }, (_, i) => {
        const semente = (i * 137.5) % 100;
        return {
          left: `${(semente * 7.3 + i * 11) % 100}%` as const,
          top: `${(semente * 3.1 + i * 17) % 100}%` as const,
          tamanho: 2 + (i % 4),
          atraso: (i % 9) / 9,
        };
      }),
    [],
  );
  useEffect(() => {
    if (reduzido) return;
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulso, {
          toValue: 1,
          duration: 2600,
          easing: Easing.inOut(Easing.ease),
          useNativeDriver: true,
        }),
        Animated.timing(pulso, {
          toValue: 0,
          duration: 2600,
          easing: Easing.inOut(Easing.ease),
          useNativeDriver: true,
        }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [pulso, reduzido]);
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      {pontos.map((ponto, i) => (
        <Animated.View
          key={i}
          style={[
            styles.particula,
            {
              left: ponto.left,
              top: ponto.top,
              width: ponto.tamanho,
              height: ponto.tamanho,
              borderRadius: ponto.tamanho / 2,
              opacity: reduzido
                ? 0.35
                : pulso.interpolate({
                    inputRange: [0, 0.5, 1],
                    outputRange: [
                      0.15 + ponto.atraso * 0.3,
                      0.75,
                      0.15 + ponto.atraso * 0.3,
                    ],
                  }),
              transform: [
                {
                  translateY: reduzido
                    ? 0
                    : pulso.interpolate({
                        inputRange: [0, 1],
                        outputRange: [10, -26 - ponto.atraso * 22],
                      }),
                },
              ],
            },
          ]}
        />
      ))}
      {[0, 1, 2].map((anel) => (
        <Animated.View
          key={anel}
          style={[
            styles.anel,
            {
              width: 230 + anel * 110,
              height: 104 + anel * 48,
              borderRadius: 999,
              marginLeft: -(230 + anel * 110) / 2,
              marginTop: -(104 + anel * 48) / 2,
              opacity: 0.34 - anel * 0.09,
              transform: [
                {
                  rotate: reduzido
                    ? `${anel % 2 ? -8 : 8}deg`
                    : pulso.interpolate({
                        inputRange: [0, 1],
                        outputRange: [
                          `${anel % 2 ? -10 : 10}deg`,
                          `${anel % 2 ? 6 : -6}deg`,
                        ],
                      }),
                },
                {
                  scale: reduzido
                    ? 1
                    : pulso.interpolate({
                        inputRange: [0, 1],
                        outputRange: [0.97, 1.04],
                      }),
                },
              ],
            },
          ]}
        />
      ))}
    </View>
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
  const entrada = useRef(new Animated.Value(0)).current;
  const barra = useRef(new Animated.Value(0)).current;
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
    Animated.timing(entrada, {
      toValue: 1,
      duration: reduzido ? 1 : 850,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  }, [entrada, reduzido]);

  useEffect(() => {
    Animated.timing(barra, {
      toValue: pct / 100,
      duration: reduzido ? 1 : 280,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: false,
    }).start();
  }, [barra, pct, reduzido]);

  const variante = VARIANTE_POR_PAPEL[papel];
  const subtitulo =
    papel === 'admin'
      ? 'Painel da academia'
      : papel === 'instrutor'
        ? 'Área do instrutor'
        : papel === 'aluno'
          ? 'Seu treino'
          : 'Gestão para academias';
  const titulo = academia?.trim() || 'WayGym';
  const descricao = nome?.trim()
    ? `Bem-vindo, ${nome.trim().split(' ')[0]}`
    : 'Seu treino, sua evolução, num lugar só';

  return (
    <Pressable
      style={styles.fundo}
      onPress={aoPular}
      accessibilityRole="button"
      accessibilityLabel={`${etapa} ${pct}%. Toque para pular.`}
    >
      <View style={styles.brilho} />
      {variante === 'particulas' ? <Particulas reduzido={reduzido} /> : null}
      <Animated.View
        style={[
          styles.centro,
          {
            opacity: entrada,
            transform: [
              {
                translateY: entrada.interpolate({
                  inputRange: [0, 1],
                  outputRange: [26, 0],
                }),
              },
            ],
          },
        ]}
      >
        {variante === 'grade' ? (
          <GradeInstrutor reduzido={reduzido} />
        ) : variante === 'barra' ? (
          <BarraAluno reduzido={reduzido} />
        ) : (
          <LogoW tamanho={96} />
        )}
        <Text style={styles.subtitulo}>{subtitulo}</Text>
        <Text style={styles.titulo} numberOfLines={2}>
          {titulo}
        </Text>
        <Text style={styles.descricao}>{descricao}</Text>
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
          <View style={styles.linha} />
        )}
        <View
          style={styles.barraFundo}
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
          />
        </View>
        <Text style={styles.etapa}>
          {etapa} <Text style={styles.pct}>{pct}%</Text>
        </Text>
        <Pressable
          style={styles.pular}
          onPress={aoPular}
          accessibilityRole="button"
          accessibilityLabel={rotuloPular}
        >
          <Text style={styles.pularTexto}>{rotuloPular}</Text>
        </Pressable>
      </Animated.View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  fundo: {
    flex: 1,
    backgroundColor: '#060607',
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.lg,
    overflow: 'hidden',
  },
  brilho: {
    position: 'absolute',
    width: 520,
    height: 520,
    borderRadius: 260,
    backgroundColor: colors.accent,
    opacity: 0.08,
    top: '12%',
  },
  particula: {
    position: 'absolute',
    backgroundColor: colors.accent,
    shadowColor: colors.accent,
    shadowOpacity: 0.9,
    shadowRadius: 6,
    elevation: 2,
  },
  anel: {
    position: 'absolute',
    left: '50%',
    top: '42%',
    borderWidth: 1,
    borderColor: colors.accent,
  },
  centro: {
    width: '100%',
    maxWidth: 430,
    alignItems: 'center',
    zIndex: 2,
  },
  subtitulo: {
    marginTop: spacing.lg,
    color: colors.accent,
    letterSpacing: 4,
    textTransform: 'uppercase',
    fontSize: 11,
    fontWeight: '800',
    textAlign: 'center',
  },
  titulo: {
    marginTop: spacing.sm,
    color: colors.text,
    fontSize: 44,
    lineHeight: 48,
    fontWeight: '900',
    letterSpacing: -1,
    textAlign: 'center',
    textTransform: 'uppercase',
  },
  descricao: {
    marginTop: spacing.sm,
    color: colors.muted,
    fontSize: 15,
    textAlign: 'center',
  },
  linha: {
    width: 220,
    height: 2,
    marginTop: spacing.lg,
    backgroundColor: colors.accent,
    shadowColor: colors.accent,
    shadowOpacity: 0.8,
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
  barraFundo: {
    width: 300,
    maxWidth: '78%',
    height: 5,
    marginTop: spacing.lg,
    borderRadius: 99,
    backgroundColor: 'rgba(255,255,255,0.12)',
    overflow: 'hidden',
  },
  barraPreenchimento: {
    height: '100%',
    borderRadius: 99,
    backgroundColor: colors.accent,
  },
  etapa: {
    marginTop: spacing.sm,
    color: colors.muted,
    fontSize: 12,
    letterSpacing: 1.2,
    textTransform: 'uppercase',
    textAlign: 'center',
  },
  pct: { color: colors.accent, fontWeight: '900' },
  pular: {
    marginTop: spacing.lg,
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.28)',
    borderRadius: 99,
    paddingVertical: 10,
    paddingHorizontal: 22,
  },
  pularTexto: { color: colors.text, fontSize: 14, fontWeight: '700' },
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
