import React from 'react';
import { StyleSheet, View } from 'react-native';
import { colors } from '../theme';

// Equivalente ao radial-gradient do web (animacoes.css):
// radial-gradient(900px 560px at 50% 38%,
//   rgba(255,208,0,.10), transparent 60%), #060607
// Sem biblioteca de gradiente: elipses concentricas com alfa
// pequeno empilhadas, a maior bem transparente na borda e o
// centro somando ~10% de amarelo. Um circulo solido com
// opacidade vira um disco marrom chapado no celular (foi o
// defeito visto na abertura), por isso nada de fundo solido.
const CAMADAS = 24;

interface Props {
  // Centro do brilho, em % da tela (padrao: o 50%/38% do web).
  esquerda?: number;
  topo?: number;
  // Tamanho da elipse externa; a parte visivel do web some
  // antes da borda (transparent em 60%).
  largura?: number;
  altura?: number;
  // Alfa total no centro (web: 0.10).
  intensidade?: number;
}

export default function BrilhoRadial({
  esquerda = 50,
  topo = 38,
  largura = 540,
  altura = 336,
  intensidade = 0.1,
}: Props) {
  const alfaCamada = intensidade / CAMADAS;
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      {Array.from({ length: CAMADAS }, (_, i) => {
        // Da maior (borda, quase invisivel) para a menor.
        const fracao = 1 - i / CAMADAS;
        const w = largura * fracao;
        const h = altura * fracao;
        return (
          <View
            key={i}
            style={{
              position: 'absolute',
              left: `${esquerda}%`,
              top: `${topo}%`,
              width: w,
              height: h,
              marginLeft: -w / 2,
              marginTop: -h / 2,
              borderRadius: Math.max(w, h) / 2,
              backgroundColor: colors.accent,
              opacity: alfaCamada,
            }}
          />
        );
      })}
    </View>
  );
}
