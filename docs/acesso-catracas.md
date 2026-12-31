# Acesso e catracas

A catraca identifica a pessoa; o WayGym decide se pode entrar,
com o cadastro e a mensalidade que a academia já mantém no
sistema. Não importa a marca: a integração é sempre o conector
na recepção falando com o WayGym, sem abrir porta no roteador.

## Modos (tela Acesso do admin)

O modo manda nos campos, igual ao Financeiro:

1. **Catraca moderna (rede/IP)** — catraca com leitor facial,
   digital, cartão ou QR. Informe o endereço dela na rede da
   academia; o conector conversa com ela e pergunta a decisão
   a cada passagem.
2. **Catraca antiga (relé na botoeira)** — a catraca simples só
   destrava por pulso elétrico. Um relé de rede ou USB ligado
   na botoeira libera um giro quando o WayGym autoriza.
   Configure pulso (500 ms atende a maioria) e canal.
3. **Sincronizar com o sistema atual** — a academia mantém o
   sistema de acesso que já usa. O WayGym entrega a lista de
   quem pode entrar (e até quando) e recebe as passagens de
   volta para o histórico.
4. **Recepção com QR do app** — sem catraca: o aluno mostra o
   QR/código na recepção e a decisão sai na hora (simulador da
   tela Acesso ou conector com leitor).

## Regras

- Aluno inativo e credencial não reconhecida sempre bloqueiam.
- Mensalidade vencida bloqueia depois da carência configurada
  (padrão 5 dias); dentro da carência entra com aviso.
- Aula experimental de hoje libera, se a academia permitir.
- Anti-passback opcional: nova entrada exige saída registrada.
- Saída de quem foi identificado sempre libera.
- Sem internet, o conector aplica a política da tela: última
  lista sincronizada (padrão), liberar todo mundo ou bloquear.

## Implantação

1. Admin abre **Acesso**, escolhe o modo, liga o controle,
   confere as regras e toca **Salvar acesso**. A chave do
   conector aparece uma única vez: copie.
2. Na recepção, com Python instalado, rode o conector:
   `python conector-catraca.py --servidor https://SEU-WAYGYM --chave wg_...`
   (modo relé: acrescente `--rele-url http://IP-DO-RELE/rele`).
   O arquivo é `docs/conector-catraca.py`, sem dependências.
3. Toque **Testar conexão** na tela Acesso: ela diz se o
   conector já falou com o WayGym.
4. Use **Simular passagem** com código, CPF ou e-mail de um
   aluno em dia e de um vencido antes de liberar a fila.

## API do conector

Autenticação: `Authorization: Bearer <chave da academia>`.
A chave vale só para a academia dela e fica guardada como hash.

- `POST /api/acesso/v1/decidir/` — `{"identificador": "123",
  "direcao": "entrada", "metodo": "facial"}` devolve
  `{"liberado": true, "nome": "...", "motivo": "...",
  "rele_pulso_ms": 500, "rele_canal": 1}` e registra a tentativa.
- `GET /api/acesso/v1/sincronizar/` — lista de autorizados com
  identificadores e `valido_ate`, para offline e para o sistema
  atual.
- `POST /api/acesso/v1/eventos/` — passagem registrada no
  sistema atual volta para o histórico do WayGym.

Limite honesto: cada fabricante tem seu protocolo local; o
conector cobre a decisão, a sincronização, o offline e o relé.
Ligar um leitor específico (facial/digital de uma marca) é o
passo de bancada com o equipamento da academia.
