# API do aplicativo WayGym (`/api/app/v1/`)

Base do app nativo (React Native + Expo, pasta `app/`), aluno e
instrutor no mesmo app (abas por papel). Mesmas regras do sistema web: nenhum endpoint recebe
`cod_aluno` de fora, o escopo de tenant nasce do token e os
dados vêm dos mesmos serviços das telas.

## Versão do app (público)

- `GET /api/app/v1/versao/` — sem token: `versao_atual`
  (`WAYGYM_APP_VERSAO_ATUAL`, subir junto com `app/app.json` e
  `app/atualizacao.json` a cada release), `notas` (o que foi
  ajustado, de `app/atualizacao.json`) e os links de download.
- **Atualização dentro do app (OTA)**, como nos apps da loja:
  `GET /api/app/ota/manifest/` fala o protocolo
  `expo-updates` v1 sem conta Expo/EAS. O workflow pode
  exportar o bundle, montar o manifesto com hash de cada
  arquivo (`app/scripts/publicar-ota.js`) e publicar na
  release fixa `app-ota`; sem manifesto na release, o
  servidor extrai bundle/assets do APK já publicado
  (`assets/app.config`, `assets/app.manifest`,
  `assets/index.android.bundle` e `res/`) e serve os arquivos
  em `GET /api/app/ota/arquivos/<md5>.<ext>` — toda build de
  APK vira também atualização interna, sem cópia manual de
  workflow (foi a falta disso que fez a v1.0.25 baixar o APK
  da v1.0.26). O servidor confere plataforma/runtime e
  entrega o manifesto em `multipart/mixed` (runtime
  incompatível: `204`). `GET /api/app/v1/versao/` também
  devolve `runtime_atual`: mesmo runtime no aparelho nunca
  vira download de APK. Ao abrir e ao voltar ao primeiro
  plano, havendo versão nova de tela/lógica, o app avisa com
  as notas e o botão **Atualizar** baixa só o código novo por
  dentro e aplica ao reabrir — sem baixar/instalar o
  aplicativo de novo. Ao finalizar, mostra o card
  **Atualização concluída** com a versão nova e o que foi
  ajustado. **Depois** cala aquela atualização no aparelho.
- `runtimeVersion` (`app/app.json`) só muda quando muda parte
  nativa (dependência nativa/configuração): aí o OTA não
  serve para o binário antigo e o aviso cai para baixar o
  aplicativo atualizado pelo link estável. A primeira versão
  com OTA (v1.0.25) ainda se instala uma vez pelo APK; dela
  em diante, tela/lógica entra por dentro do app.

## Autenticação

- `POST /api/app/v1/login/` `{username, password, dispositivo}`
  — mesma conta do web, mesmo rate limit e mensagem única.
  Aluno e instrutor entram; admin recebe 403 (área própria).
- Resposta: `access_token` (15 min), `refresh_token` (30 dias),
  `expira_em_segundos`, `papel` (`aluno`|`instrutor`),
  `usuario {papel, nome, academia_nome, cod_aluno, cod_instrutor,
  foto_url}` e `aluno`/`instrutor` (um deles `null`). O token
  carrega o papel: token de aluno em rota de instrutor (e o
  contrário) recebe 403.
- `POST /api/app/v1/refresh/` `{refresh_token}` — rotaciona:
  cada uso emite par novo e invalida o refresh anterior.
  Reuso de refresh antigo revoga a família inteira (sinal de
  token roubado); o caminho é entrar de novo com a senha.
- `POST /api/app/v1/logout/` Bearer + `{refresh_token}` —
  revoga a família; o acesso ainda dentro da validade também
  para de funcionar na hora.
- Sem migration nova: a família do refresh mora em
  `plataforma_dispositivo_confiavel` (0016) com papel
  `aluno_app`/`instrutor_app`, só hash HMAC do identificador. Banco pré-0016
  usa o cache compartilhado com o mesmo contrato.
- No aparelho: tokens só no cofre do sistema
  (`expo-secure-store`), senha nunca é guardada, biometria
  opcional para reabrir o app.
- Aluno/instrutor inativado ou academia suspensa depois do
  login: a API recusa e revoga a família.

## Endpoints do aluno (Bearer)

| Rota | O que devolve/faz |
| --- | --- |
| `GET inicio/` | abertura numa chamada: eu + treinos + avaliações + pagamentos + notificações (um `dados_perfil` só; o app guarda em cache curto por tela) |
| `GET eu/` | aluno (com meu cadastro: e-mail, telefone, documento mascarado, nascimento, aluno desde com data de cadastro, foto_url; objetivo é métrica do instrutor e não vai ao app), plano, KPIs, treino de hoje, última avaliação, pagamento |
| `POST eu/contato/` | aluno altera o próprio e-mail/telefone (mesma trava do web; documento/plano/status não mudam pelo app) |
| `POST eu/cadastro/` | Meu cadastro no formato do modal web (nome, sobrenome, CPF, nascimento, sexo, telefone, e-mail) pelo mesmo serviço `completar_cadastro`: ciência de privacidade/termos obrigatória ao salvar (já dada volta marcada/desabilitada), CPF/telefone/e-mail novos só valem após validação da administração, CPF vai mascarado e vazio mantém o atual; `eu/` embute `cadastro` com faltantes/pendentes/ciência |
| `GET conferencia/` · `POST conferencia/exclusao/` · `GET conferencia/exportar/?formato=json\|csv` | Conferência do aluno: pendências do próprio cadastro (ajuste em Meus dados), exportar os próprios dados e solicitar exclusão (decisão do admin, nada apaga na hora), pelos serviços LGPD do web |
| `GET eu/foto/` · `POST eu/foto/` · `POST eu/foto/remover/` | foto de perfil do próprio aluno: ver bytes (Bearer), trocar (multipart `foto`, mesma validação/recorte do web) e remover |
| `GET treinos/` | treinos com exercícios e GIF do catálogo |
| `POST exercicios/<id>/concluir/` | conclusão definitiva (não desmarca) |
| `GET catalogo/` | catálogo WayGym com `gif_url` |
| `GET avaliacoes/` | histórico, gráfico peso/IMC, diferenças |
| `GET notificacoes/?desde=` | avisos Nova/Lida do próprio aluno |
| `POST notificacoes/lidas/` | marca lidas (`{ids}` ou todas) |
| `GET pagamentos/` | plano, histórico (Mercado Pago + cobranças do aluno: Pix banco direto, boleto, cartão, com `metodo`), Pix pendente com `cobranca_id`/`qr_code` quando não há `mp_payment_id`, `metodos {pix_manual, cartao_recorrente, boleto_hibrido}` ativos no gateway da academia, `cartao_salvo {assinatura_id, bandeira, final, status, proxima_cobranca, valor_fmt}` (ou `null`) e `boleto_pendente {cobranca_id, codigo_barras, boleto_url, vencimento, valor_fmt, qr_code}` (ou `null`); leitura de métodos/cartão/boleto é fail-soft e nunca quebra o payload |
| `POST pagamentos/pix/` | gera Pix pelo gateway da academia (banco direto inclusive), valor do plano no servidor |
| `POST pagamentos/pix/cancelar/` | cancela o próprio Pix pendente: `{mp_payment_id}` no Mercado Pago ou `{cobranca_id}` no banco direto/outro gateway (sem id, cancela a cobrança Pix pendente do próprio aluno) |
| `POST pagamentos/boleto/` | emite boleto híbrido do próprio aluno: corpo só com endereço `{cep, rua, numero, bairro, cidade, uf}`; valor/plano/gateway são do servidor (`emitir_boleto_hibrido`) |
| `POST pagamentos/cartao/cancelar/` | cancela o cartão recorrente salvo do próprio aluno: `{assinatura_id}` conferido contra aluno+academia+método (id alheio = 404) |
| `POST pagamentos/plano-anual/` | interesse no plano anual (card "2 meses grátis"): avisa só o admin, sem duplicar em 24h; a troca é feita com a academia |

## Endpoints do instrutor (Bearer, papel instrutor)

Mesmo padrão de segurança do aluno. Regra de produto: só alunos
vinculados a ele; nenhum payload traz documento/CPF, plano,
mensalidade ou pagamento; sem impersonação (montar treino e
avaliação acontecem na área do instrutor, pelos mesmos serviços
do web).

| Rota | O que devolve/faz |
| --- | --- |
| `GET instrutor/inicio/` | abertura numa chamada: instrutor, KPIs, alunos por status (gráfico), KPIs agrupados de treinos/avaliações vencendo e vencidos e cadastros aguardando conferência (total em destaque, subitens com `tendencia_7d` de aumento/diminuição vs. 7 dias atrás), treinos da semana (gráfico), pendências de treino, KPIs de aulas, alunos dele (contato/objetivo/foto/validade do treino/avaliação base), agenda experimental e notificações |
| `GET instrutor/eu/` · `POST instrutor/eu/contato/` · `GET/POST instrutor/eu/foto/` · `POST instrutor/eu/foto/remover/` | Meus dados/meu cadastro do instrutor: e-mail/telefone editáveis (só contato muda) e foto de perfil, sem documento |
| `POST instrutor/eu/cadastro/` | Meu cadastro do instrutor no formato do modal web (nome, sobrenome, Confef, função, telefone, e-mail) pelo mesmo serviço do web, com ciência obrigatória; `instrutor/eu/` embute `cadastro` |
| `GET instrutor/conferencia/` · `POST instrutor/conferencia/acao/` · `POST instrutor/conferencia/exclusao/` · `GET instrutor/conferencia/exportar/` | Conferência do instrutor: fila só dos alunos dele (dar OK, sinalizar divergência, avisar aluno, sem documento/financeiro) e exportar/solicitar exclusão dos próprios dados |
| `GET instrutor/alunos/<id>/` | ficha do aluno dele (404 se não for dele): contato, treinos com GIFs, avaliações e avaliação base; sem financeiro |
| `POST instrutor/alunos/<id>/contato/` | altera só e-mail/telefone do aluno dele (trava do web) |
| `POST instrutor/alunos/<id>/treinos/` | monta treino + exercícios (catálogo ou manual) com dia/início/validade/objetivo; avisa o aluno |
| `POST instrutor/alunos/<id>/avaliacoes/` | nova avaliação: altura travada na primeira (servidor), meta/observações pré-preenchidas e editáveis, IMC recalculado |
| `GET instrutor/catalogo/` | catálogo WayGym com `gif_url` |
| `POST instrutor/agenda/<id>/presenca/` | `{resultado: compareceu\|faltou\|cancelada}` na aula experimental dele; avisa o admin |
| `GET instrutor/notificacoes/` · `POST instrutor/notificacoes/lidas/` | avisos Nova/Lida do próprio instrutor |

Erros: `{erro: "...", codigo: "..."}`. `401 sessao_expirada`
pede refresh (uma tentativa) ou novo login; `429 rate_limit`
pede aguardar um minuto.

## Rodar o app no celular (Expo Go)

Ver `app/README.md`: instalar o Expo Go, `npm install` em
`app/`, apontar `EXPO_PUBLIC_API_URL` para o IP da máquina na
mesma rede Wi-Fi (servidor local) ou para o staging depois do
deploy, `npx expo start` e escanear o QR.

Cadastrar ou trocar cartão não acontece no app: exige a
tokenização do provedor de pagamento, feita no sistema web da
academia. No app, a aba Cartão mostra o cartão salvo
(bandeira/final/status/próxima cobrança), permite cancelar e
orienta o cadastro pelo web, sem botão falso. O card do plano
anual calcula o equivalente mensal do plano atual (10/12 do
valor, 2 meses grátis) e o botão registra o pedido para o
admin; a troca de plano é feita com a academia.
