import React, { useCallback, useState } from 'react';
import { Share, StyleSheet, Text, TextInput, View } from 'react-native';
import { api } from '../api/client';
import type { PapelApp, PendenciaAluno } from '../api/types';
import {
  Botao,
  Card,
  Carregando,
  Chip,
  Dialogo,
  Entrada,
  EstadoErro,
  EstadoVazio,
  Secao,
  Selo,
  Tela,
  formatarData,
  styles as ui,
  useDados,
  vibrar,
  type DialogoDados,
} from '../components/ui';
import { colors, radius, spacing } from '../theme';

/**
 * Conferencia nas configuracoes, como no web: pendencias de
 * cadastro, exportar meus dados e solicitar exclusao.
 * Instrutor confere as pendencias dos alunos dele (dar OK,
 * sinalizar divergencia, avisar), sem documento/financeiro.
 * Aluno ve as pendencias dele e ajusta em Meus dados.
 */
export default function ConferenciaScreen({
  papel,
  aoAbrirMeusDados,
}: {
  papel: PapelApp;
  aoAbrirMeusDados: () => void;
}) {
  const buscar = useCallback(
    (forcar: boolean) => api.conferencia(forcar), []);
  const { dados, carregando, atualizando, erro, recarregar } =
    useDados(buscar);
  const [motivo, setMotivo] = useState('');
  const [divergencia, setDivergencia] = useState('');
  const [sinalizando, setSinalizando] =
    useState<PendenciaAluno | null>(null);
  const [trabalhando, setTrabalhando] = useState(false);
  const [dialogo, setDialogo] = useState<DialogoDados | null>(null);

  if (carregando) return <Carregando texto="Carregando conferência…" />;
  if (erro || !dados) {
    return (
      <Tela titulo="Conferência">
        <EstadoErro
          mensagem={erro ?? 'Sem dados.'}
          aoTentar={() => void recarregar()}
        />
      </Tela>
    );
  }

  function aviso(titulo: string, mensagem: string, icone = '✓') {
    setDialogo({
      titulo, mensagem, icone, somenteOk: true, textoConfirmar: 'OK',
    });
  }

  async function exportar(formato: 'json' | 'csv') {
    setTrabalhando(true);
    try {
      const conteudo = await api.exportarMeusDados(formato);
      await Share.share({
        title: `Meus dados WayGym (${formato.toUpperCase()})`,
        message: conteudo,
      });
    } catch (e) {
      aviso(
        'Não foi possível exportar',
        e instanceof Error ? e.message : 'Tente de novo.', '!');
    } finally {
      setTrabalhando(false);
    }
  }

  function confirmarExclusao() {
    setDialogo({
      titulo: 'Solicitar exclusão?',
      mensagem:
        'O pedido vai para a administração da academia decidir, '
        + `com prazo operacional de ${dados?.prazo_solicitacao_dias} `
        + 'dias. Nada é apagado agora; se aprovado, seus '
        + 'identificadores são anonimizados.',
      icone: '!',
      perigo: true,
      textoCancelar: 'Cancelar',
      textoConfirmar: 'Solicitar exclusão',
      aoConfirmar: () => {
        setDialogo(null);
        void (async () => {
          setTrabalhando(true);
          try {
            const resposta = await api.solicitarExclusao(
              motivo.trim());
            vibrar();
            setMotivo('');
            await recarregar(true);
            aviso('Solicitação de exclusão', resposta.mensagem);
          } catch (e) {
            aviso(
              'Não foi possível solicitar',
              e instanceof Error ? e.message : 'Tente de novo.',
              '!');
          } finally {
            setTrabalhando(false);
          }
        })();
      },
    });
  }

  async function acaoFila(
    acao: 'ok' | 'sinalizar' | 'avisar', item: PendenciaAluno,
  ) {
    if (acao === 'sinalizar' && !divergencia.trim()) {
      aviso(
        'Sinalizar divergência',
        'Descreva o que está errado no plano, treino ou vínculo.',
        '!');
      return;
    }
    setTrabalhando(true);
    try {
      const resposta = await api.conferenciaAcao({
        acao,
        cod_aluno: item.cod_aluno,
        divergencia: acao === 'sinalizar' ? divergencia.trim() : '',
      });
      vibrar();
      setSinalizando(null);
      setDivergencia('');
      await recarregar(true);
      aviso('Conferência', resposta.mensagem);
    } catch (e) {
      aviso(
        'Não foi possível concluir',
        e instanceof Error ? e.message : 'Tente de novo.', '!');
    } finally {
      setTrabalhando(false);
    }
  }

  const cadastro = dados.cadastro;
  const fila = dados.fila ?? [];
  const pendenciaPropria =
    cadastro.faltantes_rotulos.length > 0
    || cadastro.pendentes_validacao.length > 0
    || Boolean(cadastro.divergencia)
    || (cadastro.estado !== '' && cadastro.estado !== 'validado');

  return (
    <Tela
      titulo="Conferência"
      subtitulo={papel === 'instrutor'
        ? 'Pendências dos seus alunos e seus dados'
        : 'Pendências do seu cadastro e seus dados'}
      atualizando={atualizando}
      aoAtualizar={() => void recarregar(true)}
    >
      <Entrada>
        <Secao titulo="Pendências" />
        {papel === 'instrutor' ? (
          fila.length === 0 ? (
            <Card>
              <EstadoVazio
                titulo="Nenhum aluno aguardando conferência"
                texto="Quando um aluno seu completar o cadastro, ele aparece aqui para você dar o OK ou sinalizar."
              />
            </Card>
          ) : (
            fila.map((item) => (
              <Card key={item.cod_aluno} style={styles.pendencia}>
                <View style={styles.pendenciaTopo}>
                  <Text style={styles.pendenciaNome}>{item.nome}</Text>
                  <Selo texto={item.estado_label} tom="amarelo" />
                </View>
                <Text style={ui.muted}>
                  {item.campos_pendentes.length > 0
                    ? `Pendências: ${item.campos_pendentes.join(', ')}`
                    : 'Sem campos pendentes.'}
                </Text>
                {item.divergencia ? (
                  <Text style={styles.erroTexto}>
                    Divergência: {item.divergencia}
                  </Text>
                ) : null}
                {sinalizando?.cod_aluno === item.cod_aluno ? (
                  <>
                    <TextInput
                      value={divergencia}
                      onChangeText={setDivergencia}
                      placeholder="O que está errado no plano, treino ou vínculo?"
                      placeholderTextColor={colors.mutedFraco}
                      multiline
                      style={styles.entrada}
                      accessibilityLabel="Divergência"
                    />
                    <View style={styles.acoes}>
                      <View style={styles.acao}>
                        <Botao
                          texto="Sinalizar"
                          carregando={trabalhando}
                          aoTocar={() => void acaoFila('sinalizar', item)}
                        />
                      </View>
                      <View style={styles.acao}>
                        <Botao
                          texto="Cancelar"
                          variante="secundario"
                          aoTocar={() => {
                            setSinalizando(null);
                            setDivergencia('');
                          }}
                        />
                      </View>
                    </View>
                  </>
                ) : (
                  <View style={styles.acoes}>
                    <View style={styles.acao}>
                      <Botao
                        texto="Dar OK"
                        carregando={trabalhando}
                        aoTocar={() => void acaoFila('ok', item)}
                      />
                    </View>
                    <View style={styles.acao}>
                      <Botao
                        texto="Sinalizar"
                        variante="secundario"
                        aoTocar={() => setSinalizando(item)}
                      />
                    </View>
                    {item.estado === 'pendente'
                      || item.estado === 'sinalizado' ? (
                      <View style={styles.acao}>
                        <Botao
                          texto="Avisar aluno"
                          variante="secundario"
                          carregando={trabalhando}
                          aoTocar={() => void acaoFila('avisar', item)}
                        />
                      </View>
                    ) : null}
                  </View>
                )}
              </Card>
            ))
          )
        ) : (
          <Card style={styles.pendencia}>
            {pendenciaPropria ? (
              <>
                {cadastro.estado_label ? (
                  <View style={styles.pendenciaTopo}>
                    <Text style={styles.pendenciaNome}>
                      Seu cadastro
                    </Text>
                    <Selo texto={cadastro.estado_label} tom="amarelo" />
                  </View>
                ) : null}
                {cadastro.faltantes_rotulos.length > 0 ? (
                  <Text style={ui.muted}>
                    Ainda faltam:{' '}
                    {cadastro.faltantes_rotulos.join(', ')}.
                  </Text>
                ) : null}
                {cadastro.pendentes_validacao.length > 0 ? (
                  <Text style={ui.muted}>
                    Aguardando validação da administração:{' '}
                    {cadastro.pendentes_validacao.join(', ')}.
                  </Text>
                ) : null}
                {cadastro.divergencia ? (
                  <Text style={styles.erroTexto}>
                    Divergência sinalizada: {cadastro.divergencia}
                  </Text>
                ) : null}
                <Text style={ui.muted}>
                  Ajuste o dado que estiver errado em Meus dados.
                </Text>
              </>
            ) : (
              <EstadoVazio
                titulo="Nenhuma pendência"
                texto="Seu cadastro está completo e validado."
              />
            )}
            <Botao
              texto="Ajustar em Meus dados"
              aoTocar={aoAbrirMeusDados}
            />
          </Card>
        )}
      </Entrada>

      <Entrada atraso={70}>
        <Secao titulo="Exportar meus dados" />
        <Card style={styles.pendencia}>
          <Text style={ui.muted}>
            Cadastro, treinos, avaliações e notificações seus,
            somente da sua academia (versão {dados.versao_textos}).
          </Text>
          <View style={styles.acoes}>
            <View style={styles.acao}>
              <Botao
                texto="Exportar JSON"
                carregando={trabalhando}
                aoTocar={() => void exportar('json')}
              />
            </View>
            <View style={styles.acao}>
              <Botao
                texto="Exportar CSV"
                variante="secundario"
                carregando={trabalhando}
                aoTocar={() => void exportar('csv')}
              />
            </View>
          </View>
        </Card>
      </Entrada>

      <Entrada atraso={140}>
        <Secao titulo="Solicitar exclusão" />
        <Card style={styles.pendencia}>
          {!dados.lgpd_disponivel ? (
            <Text style={ui.muted}>
              Aguardando a migration de privacidade ser aplicada.
              Nada é gravado até lá.
            </Text>
          ) : (
            <>
              <Text style={ui.muted}>
                O pedido vai para a administração da academia
                decidir, com prazo operacional de{' '}
                {dados.prazo_solicitacao_dias} dias. Se aprovado,
                seus identificadores são anonimizados e o histórico
                que precisa ser retido permanece sem o seu nome.
              </Text>
              <TextInput
                value={motivo}
                onChangeText={setMotivo}
                placeholder="Motivo (opcional)"
                placeholderTextColor={colors.mutedFraco}
                maxLength={500}
                style={styles.entrada}
                accessibilityLabel="Motivo da solicitação de exclusão"
              />
              <Botao
                texto="Solicitar exclusão"
                variante="perigo"
                carregando={trabalhando}
                aoTocar={confirmarExclusao}
              />
              {dados.solicitacoes.length > 0 ? (
                <>
                  <Text style={styles.pendenciaNome}>
                    Suas solicitações
                  </Text>
                  {dados.solicitacoes.map((pedido) => (
                    <View key={pedido.id} style={styles.solicitacao}>
                      <Chip
                        texto={`${formatarData(pedido.criado_em)} · ${pedido.status_label}`}
                      />
                      <Text style={ui.muted}>
                        Prazo até {formatarData(pedido.prazo_resposta)}
                        {pedido.prazo_vencido ? ' · prazo vencido' : ''}
                        {pedido.decisao_motivo
                          ? ` · ${pedido.decisao_motivo}` : ''}
                      </Text>
                    </View>
                  ))}
                </>
              ) : null}
            </>
          )}
        </Card>
      </Entrada>

      <Dialogo dados={dialogo} aoFechar={() => setDialogo(null)} />
    </Tela>
  );
}

const styles = StyleSheet.create({
  pendencia: { gap: spacing.sm },
  pendenciaTopo: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  pendenciaNome: { color: colors.text, fontSize: 16, fontWeight: '800' },
  erroTexto: { color: colors.danger, fontSize: 13, fontWeight: '700' },
  entrada: {
    color: colors.text,
    fontSize: 15,
    fontWeight: '700',
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    minHeight: 50,
  },
  acoes: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  acao: { flex: 1, minWidth: 120 },
  solicitacao: { gap: spacing.xs },
});
