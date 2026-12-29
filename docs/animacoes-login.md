# Animações de entrada e pós-login

- Entrada/login: versão 1 (partículas e anéis grafite/amarelo,
  logo e nome, barra de carregamento) por 10 segundos,
  pulável a qualquer momento; o formulário já está atrás e
  surge quando a animação sai. Erro de login não repete a
  animação. Depois dela, partículas e anéis suaves seguem
  como fundo atrás do login (sem bloquear leitura, clique ou
  teclado; pausam com a aba oculta e ficam parados com
  movimento reduzido).
- Fechamento/logout (academia e dono): mesma animação por
  10 segundos, pulável, depois de a sessão já ter sido
  encerrada no servidor — a animação nunca atrasa o
  encerramento por segurança.
- Pós-login (`/bem-vindo/`, destino guardado na sessão com uso
  único e validado como caminho interno): admin vê variação da
  versão 1 com logo/nome da unidade, instrutor a versão 3
  (grade KPI formando W e gráfico), aluno a versão 2 (barra e
  placas encaixando).
- Cards de admin/instrutor com dados reais do banco no escopo
  do papel: alunos ativos (status ativo canônico), treinos
  vigentes hoje (início até hoje, validade não vencida, não
  concluídos) e presença (taxa das aulas experimentais
  resolvidas, a mesma do KPI da dashboard; sem aula resolvida
  ou sem leitura, traço — nunca percentual inventado).
- Pular por clique, toque ou tecla; botão Entrar agora/Pular;
  `prefers-reduced-motion` encerra quase de imediato; sem
  JavaScript, meta refresh e link levam ao destino e a abertura
  do login fica oculta. CSS/JS próprios em
  `static/css/animacoes.css` e `static/js/animacoes.js`
  (CSP `self`, sem biblioteca externa).


## Progresso real (2026-12-26)

A animacao pos-login fica na tela enquanto a tela do papel e
buscada e preparada atras dela: validacoes/banco/renderizacao
no servidor e depois CSS/JS/imagens. A barra anda com essas
etapas e a tela pronta substitui a animacao sem tela preta.
Pular navega direto; falha de pre-carregamento avisa e abre o
painel pela navegacao normal; sessao/dispositivo recusados
voltam para quem decide, o servidor.

## App WayGym (Android/iPhone)

- Abertura do app: versao 1 (particulas e aneis, logo W,
  barra com progresso real da restauracao da sessao) por ate
  10 segundos, pulavel a qualquer momento; login e tela do
  papel ja montados atras dela, sem tela preta. Erro de login
  nao repete a abertura.
- Pos-login no app: aluno ve a versao 2 (barra e placas
  encaixando) e instrutor a versao 3 (grade formando W e
  grafico), enquanto os dados da tela inicial carregam atras
  da animacao; a barra so fecha em 100% com os dados prontos
  (ou no limite de seguranca) e "Entrar agora" pula na hora.
  Admin segue a variacao da versao 1 quando o app do admin
  existir; cards so com dado real, nunca numero inventado.
- Icone do app: W amarelo sobre grafite com aneis, gerado por
  `app/scripts/gerar-icones.js` (postinstall e workflow do
  APK, antes do prebuild) para `app/assets/icon.png` e
  `adaptive-icon.png`, apontados no `app/app.json`. E o icone
  que aparece no menu do celular, no lugar do robo padrao.

- Splash nativa do app: grafite `#060607` com o W amarelo
  (plugin `expo-splash-screen` no `app/app.json`, imagem
  gerada sem aneis), segurada ate a abertura animada montar.
  Sem isso o Android mostrava tela branca com grade/elipses
  antes da animacao. O fundo da abertura/login/trava usa o
  mesmo degradê radial amarelo suave do web
  (`BrilhoRadial`, elipses em camadas), nunca circulo solido
  translucido, que no celular vira disco marrom chapado.
