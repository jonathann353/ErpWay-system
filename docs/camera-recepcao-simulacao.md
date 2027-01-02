# Câmera de recepção — simulação com o celular como webcam

Provar o caminho inteiro sem comprar câmera: o celular
conectado ao PC vira a webcam, o simulador desenha a área
demarcada, detecta a presença do rosto dentro dela e pergunta
a decisão ao WayGym pela mesma API de acesso das catracas
(`POST /api/acesso/v1/decidir/`, método `camera_recepcao`).
Aluno ativo e em dia: presença marcada no histórico de
acessos. Vencido além da carência, inativo ou desconhecido:
bloqueado com o motivo, igual à catraca. A mesma pessoa
parada na área não marca de novo: precisa sair da área e
respeitar o cooldown anti-duplicidade (60 s por padrão).

## Limite honesto desta simulação

Isto **não é reconhecimento facial**: nenhuma imagem sai do
PC, nenhum quadro é salvo e nenhum modelo de rosto é criado.
A câmera detecta *presença* na área; a identificação vem do
código do aluno de teste informado no comando, ou de um QR
lido pela câmera (`--qr`). Identificar pelo rosto de verdade
é o passo de bancada seguinte, com consentimento do aluno
(LGPD — rosto é dado sensível), foto boa de cadastro, limite
de confiança com confirmação da recepção abaixo dele e a
biblioteca/fornecedor escolhidos com o equipamento. Quem não
consentir entra por QR, CPF ou catraca.

## Antes de começar (uma vez)

1. Na pasta do projeto no PC (Git Bash): `git pull`.
2. O acesso precisa da migration `0025_acesso_catracas`
   aplicada pelo ritual nos ambientes que for usar e, no
   staging, do Manual Deploy depois do ritual. Sem a 0025 a
   tela Acesso avisa que aguarda o ritual e a API recusa sem
   fingir liberação.
3. Instale a biblioteca da câmera no PC (uma vez):
   `pip install opencv-python`
4. Instale um aplicativo de webcam no celular e o cliente
   dele no PC (DroidCam ou Iriun, por exemplo) e conecte o
   celular por USB ou Wi-Fi. Para o PC ele vira uma câmera
   comum. Aponte o celular para onde você vai passar, com o
   rosto bem iluminado, como ficaria a câmera da recepção.

## Preparar a academia de teste

1. Entre no WayGym como admin (local:
   `http://127.0.0.1:8000`, com o servidor local no ar; ou o
   staging) e abra **Acesso**.
2. Ligue o controle de acesso, confira as regras (carência,
   bloquear inadimplente) e toque **Salvar acesso**.
3. Copie a chave do conector que aparece uma única vez.
   Ela vai só no comando abaixo, no seu PC — nunca no chat.
4. Anote o código de um aluno ativo e em dia para ser o
   aluno de teste da simulação.

## Testar a conexão (sem câmera)

Na pasta do projeto, trocando servidor, chave e código:

```
python docs/simulador-camera-recepcao.py --teste-sem-camera --servidor http://127.0.0.1:8000 --chave wg_COLE_A_CHAVE --identificador CODIGO_DO_ALUNO
```

Esperado: `[LIBERADO] Nome do aluno -- Acesso liberado.` e
`Passagens disparadas na sequência: 1`. Isso já marcou uma
presença de verdade: confira em **Acesso → últimos acessos**,
com método `camera_recepcao`. Com `--dry-run` no lugar da
chave, ele só mostra o que enviaria, sem marcar nada.

Se vier `BLOQUEADO`, o motivo diz o porquê (chave errada,
controle desligado, aluno vencido/inativo, sem conexão).
Corrija e repita este passo antes de abrir a câmera.

## Rodar com o celular como webcam

1. Descubra o índice da câmera do celular:

   ```
   python docs/simulador-camera-recepcao.py --listar-cameras
   ```

   A webcam do próprio PC costuma ser `0`; o celular,
   geralmente `1` ou `2`. Se nenhuma abrir, confira o
   aplicativo de webcam conectado e feche programas que
   estejam usando a câmera.

2. Rode o simulador com esse índice:

   ```
   python docs/simulador-camera-recepcao.py --camera 1 --servidor http://127.0.0.1:8000 --chave wg_COLE_A_CHAVE --identificador CODIGO_DO_ALUNO
   ```

3. Abre a janela da câmera com a **área demarcada** em
   amarelo. Passe pela área olhando para o celular e fique
   um instante dentro dela: o rosto ganha o contorno, a
   passagem confirma e o topo da janela mostra
   `Liberado: Nome -- Acesso liberado.` (verde) ou o bloqueio
   com o motivo (vermelho). O terminal imprime o mesmo.
4. Fique parado na área: **não** marca de novo. Saia da área,
   espere sair do cooldown (ou aperte `R` para rearmar na
   hora) e passe de novo para marcar outra presença.
   `Q` fecha o simulador.
5. Confira em **Acesso → últimos acessos**: cada passagem
   com horário, nome, método `camera_recepcao` e o motivo.

Variações para provar as regras: rode com o código de um
aluno vencido além da carência (bloqueia), de um inativo
(bloqueia) e com `--direcao saida` (saída de identificado
sempre libera). Com `--qr`, em vez do código fixo, mostre
para a câmera um QR contendo o código/CPF/e-mail do aluno.

## Se algo não funcionar

- **Janela preta ou câmera errada:** troque o `--camera`
  pelo índice que o `--listar-cameras` mostrou entregando
  imagem; no celular, confirme que o aplicativo de webcam
  está transmitindo.
- **Rosto não detecta:** mais luz no rosto, chegue mais
  perto do celular e olhe para ele ao passar; óculos escuros
  e contraluz derrubam a detecção.
- **Marcou e não marca de novo:** é a anti-duplicidade —
  saia da área e aguarde o cooldown, ou aperte `R`.
- **`Sem conexao com o WayGym`:** servidor local parado ou
  endereço errado; no staging, confira se o deploy está Live.
- **`Chave do conector não reconhecida`:** gere uma chave
  nova na tela Acesso (Salvar acesso) e use a nova no
  comando; a antiga deixa de valer.

## Da simulação para a academia

O desenho é o mesmo: troca-se o celular pela câmera IP da
recepção e o simulador pelo conector local definitivo, que
continua perguntando a decisão ao WayGym e marcando a
presença com a mesma regra das catracas. O que falta decidir
na bancada: identificação facial de verdade (consentimento,
foto de cadastro, confiança mínima, confirmação da recepção)
ou QR do app como identificação, e a câmera/posição final na
recepção.
