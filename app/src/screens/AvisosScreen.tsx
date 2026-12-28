import React, { useCallback, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { api } from '../api/client';
import type { Notificacao } from '../api/types';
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
import { colors } from '../theme';

export default function AvisosScreen({ aoMudarNaoLidas }: { aoMudarNaoLidas: (n: number) => void }) {
  const buscar = useCallback(() => api.notificacoes(), []);
  const { dados, setDados, carregando, atualizando, erro, recarregar } = useDados(buscar);
  const [marcando, setMarcando] = useState(false);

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
        dados.nao_lidas > 0 ? `${dados.nao_lidas} aviso(s) novo(s)` : 'Você está em dia'
      }
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      {dados.nao_lidas > 0 ? (
        <Botao
          texto="Marcar todos como lidos"
          aoTocar={() => void marcarTodas()}
          variante="secundario"
          carregando={marcando}
        />
      ) : null}
      {dados.notificacoes.length === 0 ? (
        <EstadoVazio
          titulo="Nenhum aviso"
          texto="Avisos da academia e do seu instrutor aparecem aqui."
        />
      ) : (
        dados.notificacoes.map((notificacao) => (
          <Pressable key={notificacao.id} onPress={() => void marcarUma(notificacao)}>
            <Card>
              <View style={styles.linha}>
                <Text style={styles.titulo}>{notificacao.titulo}</Text>
                <Text style={notificacao.lida ? styles.lida : styles.nova}>
                  {notificacao.lida ? 'Lida' : 'Nova'}
                </Text>
              </View>
              <Text style={ui.muted}>{notificacao.mensagem}</Text>
              <Text style={styles.quando}>{formatarDataHora(notificacao.criado_em)}</Text>
            </Card>
          </Pressable>
        ))
      )}
    </Tela>
  );
}

const styles = StyleSheet.create({
  linha: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 },
  titulo: { color: colors.text, fontSize: 16, fontWeight: '700', flex: 1 },
  nova: { color: colors.success, fontWeight: '800' },
  lida: { color: colors.muted, fontWeight: '600' },
  quando: { color: colors.muted, fontSize: 12 },
});
