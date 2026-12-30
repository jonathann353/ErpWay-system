import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import * as LocalAuthentication from 'expo-local-authentication';
import * as SecureStore from 'expo-secure-store';
import { api, ApiError, carregarTokens, CHAVE_BIOMETRIA, papelDoApp, registrarExpiracaoSessao } from '../api/client';
import type { UsuarioResumo } from '../api/types';
import { registrarPush, removerPush } from '../lib/push';

interface AuthEstado {
  /** Usuario logado (aluno ou instrutor); aluno = alias. */
  usuario: UsuarioResumo | null;
  aluno: UsuarioResumo | null;
  restaurando: boolean;
  bloqueado: boolean;
  entrar: (username: string, password: string) => Promise<void>;
  sair: () => Promise<void>;
  desbloquear: () => Promise<boolean>;
  atualizarFoto: (fotoUrl: string | null) => void;
}

const AuthContext = createContext<AuthEstado | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [usuario, setUsuario] = useState<UsuarioResumo | null>(null);
  const [restaurando, setRestaurando] = useState(true);
  const [bloqueado, setBloqueado] = useState(false);

  useEffect(() => {
    registrarExpiracaoSessao(() => {
      setUsuario(null);
      setBloqueado(false);
    });
    (async () => {
      try {
        const temTokens = await carregarTokens();
        if (temTokens) {
          // Confirma a sessão (e renova o access token se preciso)
          // antes de abrir. Falha temporaria (rede/servidor) nao
          // apaga a sessao: tenta de novo algumas vezes; so a
          // expiracao definitiva volta para o login.
          let restaurado: UsuarioResumo | null = null;
          for (let tentativa = 0; tentativa < 3 && !restaurado; tentativa += 1) {
            try {
              if (papelDoApp() === 'admin') {
                const eu = await api.adminEu();
                restaurado = { ...eu.admin, papel: 'admin' };
              } else if (papelDoApp() === 'instrutor') {
                const eu = await api.instrutorEu();
                restaurado = { ...eu.instrutor, papel: 'instrutor' };
              } else {
                const eu = await api.eu();
                restaurado = {
                  papel: 'aluno',
                  cod_aluno: eu.aluno.cod_aluno,
                  cod_instrutor: null,
                  nome: eu.aluno.nome,
                  academia_nome: eu.aluno.academia_nome,
                  foto_url: eu.aluno.foto_url ?? null,
                };
              }
            } catch (e) {
              if (!(e instanceof ApiError) || !e.temporaria || tentativa === 2) throw e;
              await new Promise((r) => setTimeout(r, 2000));
            }
          }
          if (!restaurado) throw new Error('sem sessao');
          setUsuario(restaurado);
          void registrarPush();
          const biometriaAtiva = (await SecureStore.getItemAsync(CHAVE_BIOMETRIA)) === '1';
          if (biometriaAtiva) {
            const [temHardware, temCadastro] = await Promise.all([
              LocalAuthentication.hasHardwareAsync(),
              LocalAuthentication.isEnrolledAsync(),
            ]);
            if (temHardware && temCadastro) setBloqueado(true);
          }
        }
      } catch {
        setUsuario(null);
      } finally {
        setRestaurando(false);
      }
    })();
  }, []);

  const entrar = useCallback(async (username: string, password: string) => {
    const resposta = await api.login(username.trim(), password);
    setBloqueado(false);
    setUsuario(resposta.usuario);
    void registrarPush();
  }, []);

  // Foto trocada/removida reflete no cabecalho na hora, sem
  // esperar fechar e abrir o app (parecia que nao salvou).
  const atualizarFoto = useCallback((fotoUrl: string | null) => {
    setUsuario((atual) =>
      atual ? { ...atual, foto_url: fotoUrl } : atual);
  }, []);

  const sair = useCallback(async () => {
    await removerPush();
    await api.logout();
    setUsuario(null);
    setBloqueado(false);
  }, []);

  const desbloquear = useCallback(async () => {
    const resultado = await LocalAuthentication.authenticateAsync({
      promptMessage: 'Desbloquear o WayGym',
      cancelLabel: 'Cancelar',
      fallbackLabel: 'Usar senha do aparelho',
    });
    if (resultado.success) setBloqueado(false);
    return resultado.success;
  }, []);

  return (
    <AuthContext.Provider value={{ usuario, aluno: usuario, restaurando, bloqueado, entrar, sair, desbloquear, atualizarFoto }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthEstado {
  const contexto = useContext(AuthContext);
  if (!contexto) throw new Error('useAuth fora do AuthProvider');
  return contexto;
}
