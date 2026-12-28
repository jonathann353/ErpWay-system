import React, { useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import {
  Card,
  Carregando,
  Entrada,
  EstadoErro,
  Selo,
  Tela,
  styles as ui,
  useDados,
} from '../components/ui';
import { conquistas, treinoConcluido } from '../lib/derivados';
import { colors, spacing } from '../theme';

/**
 * Conquistas: aberta pelo icone de trofeu no cabecalho, ao lado
 * do sino. Marcos reais de treinos concluidos; o que ainda nao
 * foi atingido fica apagado, sem numero inventado.
 */
export default function ConquistasScreen() {
  const buscar = useCallback(async (forcar: boolean) => {
    const inicio = await api.inicio(forcar);
    return { eu: inicio.eu, treinos: inicio.treinos ?? [] };
  }, []);
  const { dados, carregando, atualizando, erro, recarregar } =
    useDados(buscar);

  if (carregando) return <Carregando texto="Carregando suas conquistas…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Conquistas">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }

  const treinosConcluidos =
    dados.treinos.filter(treinoConcluido).length ||
    dados.eu.kpis.treinos_concluidos;
  const lista = conquistas(treinosConcluidos);
  const atingidas = lista.filter((c) => c.atingida).length;
  const proxima = lista.find((c) => !c.atingida);

  return (
    <Tela
      titulo="Conquistas"
      subtitulo={`${atingidas} de ${lista.length} marcos atingidos`}
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Entrada>
        <Card destaque style={styles.resumo}>
          <Text style={styles.resumoIcone}>🏆</Text>
          <View style={styles.resumoTexto}>
            <Text style={styles.resumoValor}>
              {treinosConcluidos}{' '}
              {treinosConcluidos === 1
                ? 'treino concluído'
                : 'treinos concluídos'}
            </Text>
            <Text style={ui.muted}>
              {proxima
                ? `Faltam ${proxima.marco - treinosConcluidos} para "${proxima.titulo}".`
                : 'Todos os marcos atingidos. Continue assim!'}
            </Text>
          </View>
        </Card>
      </Entrada>

      <View style={styles.grade}>
        {lista.map((conquista, i) => (
          <Entrada
            key={conquista.marco}
            atraso={70 + i * 60}
            style={styles.caixa}
          >
            <Card
              style={[
                styles.cartao,
                !conquista.atingida && styles.bloqueada,
              ]}
            >
              <Text style={styles.icone}>
                {conquista.atingida ? '🏆' : '🔒'}
              </Text>
              <Text
                style={[
                  styles.titulo,
                  !conquista.atingida && styles.tituloBloqueado,
                ]}
              >
                {conquista.titulo}
              </Text>
              <Selo
                texto={
                  conquista.atingida
                    ? 'Conquistada'
                    : `${treinosConcluidos}/${conquista.marco}`
                }
                tom={conquista.atingida ? 'amarelo' : 'neutro'}
              />
            </Card>
          </Entrada>
        ))}
      </View>
    </Tela>
  );
}

const styles = StyleSheet.create({
  resumo: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  resumoIcone: { fontSize: 40 },
  resumoTexto: { flex: 1, gap: 2 },
  resumoValor: { color: colors.text, fontSize: 22, fontWeight: '900' },
  grade: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  caixa: { flexBasis: '48%', flexGrow: 1 },
  cartao: {
    flex: 1,
    alignItems: 'center',
    minHeight: 140,
    justifyContent: 'center',
  },
  bloqueada: { opacity: 0.45 },
  icone: { fontSize: 32 },
  titulo: {
    color: colors.text,
    fontSize: 15,
    fontWeight: '800',
    textAlign: 'center',
  },
  tituloBloqueado: { color: colors.muted },
});
