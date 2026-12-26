# Pacote 6 — autenticação (M03, M04, B01)

## M03 — rate limit distribuído
Quatro contadores no cache compartilhado (Redis em
staging/produção, obrigatório no boot; sem Redis degrada por
processo com aviso em log): par conta+IP com teto duro
(`DJANGO_LOGIN_MAX_TENTATIVAS`, janela
`DJANGO_LOGIN_JANELA_SEGUNDOS`), conta em qualquer IP
(`DJANGO_LOGIN_MAX_TENTATIVAS_CONTA`, spraying distribuído), IP
em qualquer conta (`DJANGO_LOGIN_MAX_TENTATIVAS_IP`) e teto
global (`DJANGO_LOGIN_MAX_TENTATIVAS_GLOBAL`). Conta/IP/global
passado o teto valem atraso progressivo desde a última falha
(máximo 60s), nunca tranca permanente: a vítima em IP
compartilhado entra com a senha certa depois da espera e o
sucesso limpa par+conta. Vale para login da academia, login do
dono, código 2FA e ativação do 2FA, em áreas separadas.

## M04 — 2FA do dono sem reuso e obrigatório
Código TOTP aceito uma única vez: o passo aceito fica gravado
(`ultimo_passo_totp`, migration `0015`, só gerada — ritual com
backup e autorização antes de aplicar; antes dela o anti-reuso
usa o cache compartilhado). Iniciar/confirmar/desativar exigem
senha atual e passam pelo rate limit. Dono sem 2FA ativo só
alcança a tela de ativação e o logout; dashboard e ações
redirecionam para a ativação guiada. Recuperação: códigos de
uso único; sem celular nem códigos, remover o registro
`plataforma_dois_fatores_dono` manualmente no banco e ativar de
novo na primeira entrada — sem bypass na aplicação.

## B01 — GET não muda estado
Logout da academia, logout do dono e sincronizar Pix só por
POST com CSRF; GET responde 405 e não altera sessão nem
pagamento.
