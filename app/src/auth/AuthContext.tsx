import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import * as LocalAuthentication from 'expo-local-authentication';
import * as SecureStore from 'expo-secure-store';
import { api, carregarTokens, CHAVE_BIOMETRIA, registrarExpiracaoSessao } from '../api/client';
import type { AlunoResumo } from '../api/types';

interface AuthEstado {
  aluno: AlunoResumo | null;
  restaurando: boolean;
  bloqueado: boolean;
  entrar: (username: string, password: string) => Promise<void>;
  sair: () => Promise<void>;
  desbloquear: () => Promise<boolean>;
}

const AuthContext = createContext<AuthEstado | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [aluno, setAluno] = useState<AlunoResumo | null>(null);
  const [restaurando, setRestaurando] = useState(true);
  const [bloqueado, setBloqueado] = useState(false);

  useEffect(() => {
    registrarExpiracaoSessao(() => {
      setAluno(null);
      setBloqueado(false);
    });
    (async () => {
      try {
        const temTokens = await carregarTokens();
        if (temTokens) {
          // Confirma a sessão (e renova o access token se preciso) antes de abrir.
          const eu = await api.eu();
          setAluno({
            cod_aluno: eu.aluno.cod_aluno,
            nome: eu.aluno.nome,
            academia_nome: eu.aluno.academia_nome,
          });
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
        setAluno(null);
      } finally {
        setRestaurando(false);
      }
    })();
  }, []);

  const entrar = useCallback(async (username: string, password: string) => {
    const resposta = await api.login(username.trim(), password);
    setBloqueado(false);
    setAluno(resposta.aluno);
  }, []);

  const sair = useCallback(async () => {
    await api.logout();
    setAluno(null);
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
    <AuthContext.Provider value={{ aluno, restaurando, bloqueado, entrar, sair, desbloquear }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthEstado {
  const contexto = useContext(AuthContext);
  if (!contexto) throw new Error('useAuth fora do AuthProvider');
  return contexto;
}
