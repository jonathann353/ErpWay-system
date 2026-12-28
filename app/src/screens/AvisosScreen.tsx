import React, { useCallback, useMemo, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import type { Notificacao } from '../api/types';
import {
  Botao,
  Card,
  Carregando,
  Chip,
  Entrada,
  EstadoErro,
  EstadoVazio,
  Pressionavel,
  Tela,
  formatarDataHora,
  styles as ui,
  useDados,
} from '../components/ui';
import { colors, spacing } from '../theme';

function iconeDoTipo(tipo: string): string {
  const t = tipo.toLowerCase();
  if (t.includes('treino') || t.includes('exercicio')) return '🏋';
  if (t.includes('pag') || t.includes('pix') || t.includes('mensal')) return '◆';
  if (t.includes('avalia')) return '↗';
  if (t.includes('aula') || t.includes('agenda')) return '◷';
  return '🔔';
}

function quando(iso: string): string {
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return formatarDataHora(iso);
  const agora = new Date();
  const minutos = Math.floor((agora.getTime() - data.getTime()) / 60000);
  if (minutos < 1) return 'agora';
  if (minutos < 60) return `há ${minutos} min`;
  const horas = Math.floor(minutos / 60);
  if (horas < 24 && data.getDate() === agora.getDate()) return `há ${horas} h`;
  const ontem = new Date(agora);
  ontem.setDate(agora.getDate() - 1);
  if (data.toDateString() === ontem.toDateString()) return 'ontem';
  return formatarDataHora(iso);
}

export default function AvisosScreen({
  aoMudarNaoLidas,
}: {
  aoMudarNaoLidas: (n: number) => void;
}) {
  const buscar = useCallback((forcar: boolean) => api.notificacoes(forcar), []);
  const { dados, setDados, carregando, atualizando, erro, recarregar } =
    useDados(buscar);
  const [marcando, setMarcando] = useState(false);
  const [filtro, setFiltro] = useState<'todos' | 'novos'>('todos');

  const visiveis = useMemo(
    () =>
      (dados?.notificacoes ?? []).filter(
        (n) => filtro === 'todos' || !n.lida,
      ),
    [dados, filtro],
  );

  function aplicar(notificacoes: Notificacao[]) {
    const naoLidas = notificacoes.filter((n) => !n.lida).length;
    setDados({ notificacoes, nao_lidas: naoLidas });
    aoMudarNaoLidas(naoLidas);
  }

  async function marcarUma(notificacao: Notificacao) {
    if (notificacao.lida || !dados) return;
    aplicar(
      dados.notificacoes.map((n) =>
        n.id === notificacao.id ? { ...n, lida: true, nova: false } : n,
      ),
    );
    try {
      await api.marcarLidas([notificacao.id]);
    } catch {
      void recarregar(true);
    }
  }

  async function marcarTodas() {
    if (!dados) return;
    setMarcando(true);
    aplicar(dados.notificacoes.map((n) => ({ ...n, lida: true, nova: false })));
    try {
      await api.marcarLidas();
    } catch {
      void recarregar(true);
    } finally {
      setMarcando(false);
    }
  }

  if (carregando) return <Carregando texto="Carregando seus avisos…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Avisos">
        <EstadoErro mensagem={erro ?? 'Sem dados.'} aoTentar={() => void recarregar()} />
      </Tela>
    );
  }

  return (
    <Tela
      titulo="Avisos"
      subtitulo={
        dados.nao_lidas > 0
          ? `${dados.nao_lidas} aviso(s) novo(s) para você`
          : 'Você está em dia ✓'
      }
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Entrada atraso={40}>
        <View style={styles.filtros}>
          <Chip
            texto="Todas"
            ativo={filtro === 'todos'}
            aoTocar={() => setFiltro('todos')}
          />
          <Chip
            texto={`Novas${dados.nao_lidas > 0 ? ` (${dados.nao_lidas})` : ''}`}
            ativo={filtro === 'novos'}
            aoTocar={() => setFiltro('novos')}
          />
          <View style={styles.espaco} />
          {dados.nao_lidas > 0 ? (
            <Chip
              texto={marcando ? 'Marcando…' : 'Marcar todas lidas'}
              aoTocar={() => void marcarTodas()}
            />
          ) : null}
        </View>
      </Entrada>

      {visiveis.length === 0 ? (
        <EstadoVazio
          icone="🔔"
          titulo={filtro === 'novos' ? 'Nenhuma notificação nova' : 'Nenhum aviso'}
          texto="Avisos da academia e do seu instrutor aparecem aqui."
        />
      ) : (
        <View style={styles.lista}>
          {visiveis.map((notificacao, i) => (
            <Entrada key={notificacao.id} atraso={Math.min(i, 7) * 45}>
              <Pressionavel aoTocar={() => void marcarUma(notificacao)}>
                <Card
                  style={[
                    styles.aviso,
                    !notificacao.lida && styles.avisoNovo,
                  ]}
                >
                  <View
                    style={[
                      styles.iconeCaixa,
                      !notificacao.lida && styles.iconeCaixaNova,
                    ]}
                  >
                    <Text style={styles.icone}>{iconeDoTipo(notificacao.tipo)}</Text>
                  </View>
                  <View style={styles.texto}>
                    <View style={styles.linhaTitulo}>
                      <Text
                        style={[
                          styles.titulo,
                          notificacao.lida && styles.tituloLido,
                        ]}
                        numberOfLines={2}
                      >
                        {notificacao.titulo}
                      </Text>
                      {!notificacao.lida ? (
                        <View style={styles.seloNova}>
                          <Text style={styles.seloNovaTexto}>Nova</Text>
                        </View>
                      ) : (
                        <View style={styles.seloLida}><Text style={styles.lida}>Lida</Text></View>
                      )}
                    </View>
                    <Text style={ui.muted}>{notificacao.mensagem}</Text>
                    <Text style={styles.quando}>{quando(notificacao.criado_em)}</Text>
                  </View>
                  {!notificacao.lida ? <View style={styles.ponto} /> : null}
                </Card>
              </Pressionavel>
            </Entrada>
          ))}
        </View>
      )}
      {dados.nao_lidas > 0 ? (
        <Botao
          texto="Marcar todas como lidas"
          aoTocar={() => void marcarTodas()}
          variante="secundario"
          carregando={marcando}
        />
      ) : null}
    </Tela>
  );
}

const styles = StyleSheet.create({
  filtros: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  espaco: { flex: 1 },
  lista: { gap: spacing.sm },
  aviso: { flexDirection: 'row', alignItems: 'flex-start' },
  avisoNovo: { borderColor: colors.accentEscuro, backgroundColor: colors.surfaceViva },
  iconeCaixa: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconeCaixaNova: { backgroundColor: colors.accent },
  icone: { fontSize: 20 },
  texto: { flex: 1, gap: 3 },
  linhaTitulo: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    gap: spacing.sm,
  },
  titulo: { color: colors.text, fontSize: 16, fontWeight: '800', flex: 1 },
  tituloLido: { color: colors.muted },
  seloNova: {
    backgroundColor: colors.success,
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 3,
  },
  seloNovaTexto: { color: '#062B16', fontSize: 11, fontWeight: '900' },
  seloLida: {
    backgroundColor: colors.surfaceAlt,
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 3,
  },
  lida: { color: colors.muted, fontSize: 11, fontWeight: '900' },
  quando: { color: colors.mutedFraco, fontSize: 12, fontWeight: '600' },
  ponto: {
    width: 10,
    height: 10,
    borderRadius: 5,
    backgroundColor: colors.success,
    marginTop: 6,
  },
});
