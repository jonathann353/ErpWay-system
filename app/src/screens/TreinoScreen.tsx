import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { Image } from 'expo-image';
import { api } from '../api/client';
import type { ExercicioTreino, Treino } from '../api/types';
import {
  BarraProgresso,
  Botao,
  Card,
  Carregando,
  EstadoErro,
  EstadoVazio,
  Tela,
  formatarData,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';

function detalheExercicio(e: ExercicioTreino): string {
  const partes: string[] = [];
  if (e.serie != null && e.serie !== '') partes.push(`${e.serie} séries`);
  if (e.repeticoes != null && e.repeticoes !== '') partes.push(`${e.repeticoes} repetições`);
  if (e.carga != null && e.carga !== '') partes.push(`carga ${e.carga}`);
  if (e.intervalo != null && e.intervalo !== '') partes.push(`descanso ${e.intervalo}`);
  return partes.join(' · ');
}

function TimerDescanso() {
  const [restante, setRestante] = useState(0);
  const [rodando, setRodando] = useState(false);
  const intervalo = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (rodando && restante > 0) {
      intervalo.current = setInterval(() => setRestante((r) => Math.max(0, r - 1)), 1000);
    }
    return () => {
      if (intervalo.current) clearInterval(intervalo.current);
    };
  }, [rodando, restante > 0]);

  useEffect(() => {
    if (restante === 0) setRodando(false);
  }, [restante]);

  const minutos = Math.floor(restante / 60);
  const segundos = String(restante % 60).padStart(2, '0');

  return (
    <Card>
      <Text style={styles.cardTitulo}>Timer de descanso</Text>
      <Text style={styles.timer}>
        {minutos}:{segundos}
      </Text>
      <View style={styles.linha}>
        {[30, 60, 90].map((s) => (
          <Pressable
            key={s}
            style={styles.chip}
            onPress={() => {
              setRestante(s);
              setRodando(true);
            }}
          >
            <Text style={styles.chipTexto}>{s}s</Text>
          </Pressable>
        ))}
        <Pressable
          style={styles.chip}
          onPress={() => setRodando((r) => !r)}
          disabled={restante === 0}
        >
          <Text style={styles.chipTexto}>{rodando ? 'Pausar' : 'Continuar'}</Text>
        </Pressable>
        <Pressable
          style={styles.chip}
          onPress={() => {
            setRestante(0);
            setRodando(false);
          }}
        >
          <Text style={styles.chipTexto}>Zerar</Text>
        </Pressable>
      </View>
    </Card>
  );
}

export default function TreinoScreen({ aoAbrirCatalogo }: { aoAbrirCatalogo: () => void }) {
  const buscar = useCallback(() => api.treinos(), []);
  const { dados, setDados, carregando, atualizando, erro, recarregar } = useDados(buscar);
  const [selecionado, setSelecionado] = useState<ExercicioTreino | null>(null);
  const [concluindo, setConcluindo] = useState<number | null>(null);

  function confirmarConclusao(exercicio: ExercicioTreino) {
    Alert.alert(
      'Concluir exercício?',
      `"${exercicio.nome_exercicio}" será marcado como concluído e não poderá ser desmarcado.`,
      [
        { text: 'Cancelar', style: 'cancel' },
        { text: 'Concluir', onPress: () => void concluir(exercicio) },
      ],
    );
  }

  async function concluir(exercicio: ExercicioTreino) {
    setConcluindo(exercicio.cod_exercicio);
    try {
      await api.concluirExercicio(exercicio.cod_exercicio);
      setDados((anteriores) =>
        (anteriores ?? []).map((treino) => ({
          ...treino,
          exercicios: treino.exercicios.map((e) =>
            e.cod_exercicio === exercicio.cod_exercicio ? { ...e, concluido: true } : e,
          ),
        })),
      );
      setSelecionado((atual) =>
        atual && atual.cod_exercicio === exercicio.cod_exercicio
          ? { ...atual, concluido: true }
          : atual,
      );
    } catch (e) {
      Alert.alert('Não foi possível concluir', e instanceof Error ? e.message : 'Tente de novo.');
    } finally {
      setConcluindo(null);
    }
  }

  if (carregando) return <Carregando texto="Carregando seu treino…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Treino">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }

  return (
    <Tela
      titulo="Meu treino"
      subtitulo="Toque num exercício para ver o GIF e os detalhes"
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Botao texto="Ver catálogo de exercícios" aoTocar={aoAbrirCatalogo} variante="secundario" />
      <TimerDescanso />
      {dados.length === 0 ? (
        <EstadoVazio
          titulo="Nenhum treino ativo"
          texto="Quando seu instrutor montar seu treino, ele aparece aqui."
        />
      ) : (
        dados.map((treino: Treino) => {
          const total = treino.exercicios.length;
          const feitos = treino.exercicios.filter((e) => e.concluido).length;
          return (
            <View key={treino.cod_treino} style={styles.grupo}>
              <Card>
                <Text style={styles.cardTitulo}>
                  {treino.tipo_treino}
                  {treino.objetivo ? ` · ${treino.objetivo}` : ''}
                </Text>
                <Text style={ui.muted}>
                  {formatarData(treino.data_inicio)} até {formatarData(treino.data_final)}
                  {treino.validade_status ? ` · ${treino.validade_status}` : ''}
                </Text>
                <BarraProgresso percentual={total > 0 ? (feitos / total) * 100 : 0} />
                <Text style={ui.muted}>
                  {feitos} de {total} exercícios concluídos
                </Text>
              </Card>
              {treino.exercicios.map((exercicio) => (
                <Pressable key={exercicio.cod_exercicio} onPress={() => setSelecionado(exercicio)}>
                  <Card style={styles.exercicio}>
                    {exercicio.gif_url ? (
                      <Image
                        source={{ uri: exercicio.gif_url }}
                        style={styles.gifPequeno}
                        contentFit="cover"
                        cachePolicy="memory-disk"
                      />
                    ) : (
                      <View style={[styles.gifPequeno, styles.gifVazio]}>
                        <Text style={styles.gifVazioTexto}>W</Text>
                      </View>
                    )}
                    <View style={styles.exercicioTexto}>
                      <Text style={styles.exercicioNome}>{exercicio.nome_exercicio}</Text>
                      <Text style={ui.muted}>{detalheExercicio(exercicio) || 'Sem detalhes'}</Text>
                      <Text style={exercicio.concluido ? styles.feito : styles.pendente}>
                        {exercicio.concluido ? '✓ Concluído' : 'Pendente'}
                      </Text>
                    </View>
                  </Card>
                </Pressable>
              ))}
            </View>
          );
        })
      )}

      <Modal
        visible={selecionado !== null}
        animationType="slide"
        transparent
        onRequestClose={() => setSelecionado(null)}
      >
        <View style={styles.modalFundo}>
          <View style={styles.modal}>
            {selecionado ? (
              <>
                {selecionado.gif_url ? (
                  <Image
                    source={{ uri: selecionado.gif_url }}
                    style={styles.gifGrande}
                    contentFit="contain"
                    cachePolicy="memory-disk"
                  />
                ) : null}
                <Text style={styles.cardTitulo}>{selecionado.nome_exercicio}</Text>
                <Text style={ui.muted}>{detalheExercicio(selecionado) || 'Sem detalhes'}</Text>
                {selecionado.observacao ? (
                  <Text style={ui.muted}>Observação: {selecionado.observacao}</Text>
                ) : null}
                {selecionado.gif_instrucao ? (
                  <Text style={ui.muted}>Dica: {selecionado.gif_instrucao}</Text>
                ) : null}
                {selecionado.concluido ? (
                  <Text style={styles.feito}>✓ Exercício concluído</Text>
                ) : (
                  <Botao
                    texto="Marcar como concluído"
                    aoTocar={() => confirmarConclusao(selecionado)}
                    carregando={concluindo === selecionado.cod_exercicio}
                  />
                )}
                <Botao texto="Fechar" aoTocar={() => setSelecionado(null)} variante="secundario" />
              </>
            ) : null}
          </View>
        </View>
      </Modal>
    </Tela>
  );
}

const styles = StyleSheet.create({
  grupo: { gap: spacing.sm },
  cardTitulo: { color: colors.text, fontSize: 18, fontWeight: '800' },
  exercicio: { flexDirection: 'row', alignItems: 'center' },
  gifPequeno: { width: 72, height: 72, borderRadius: radius.sm, backgroundColor: colors.surfaceAlt },
  gifVazio: { alignItems: 'center', justifyContent: 'center' },
  gifVazioTexto: { color: colors.accent, fontSize: 28, fontWeight: '900' },
  exercicioTexto: { flex: 1, gap: 2 },
  exercicioNome: { color: colors.text, fontSize: 16, fontWeight: '700' },
  feito: { color: colors.success, fontWeight: '700' },
  pendente: { color: colors.muted, fontWeight: '600' },
  timer: { color: colors.accent, fontSize: 44, fontWeight: '900', textAlign: 'center' },
  linha: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs, justifyContent: 'center' },
  chip: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    minHeight: 44,
    justifyContent: 'center',
  },
  chipTexto: { color: colors.text, fontWeight: '700' },
  modalFundo: { flex: 1, backgroundColor: 'rgba(0,0,0,0.7)', justifyContent: 'flex-end' },
  modal: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    padding: spacing.md,
    gap: spacing.sm,
    maxHeight: '92%',
  },
  gifGrande: { width: '100%', height: 280, borderRadius: radius.md, backgroundColor: colors.surfaceAlt },
});
