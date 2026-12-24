# Fase 1 — fundação multi-tenant e área do dono da plataforma

Desenho executável do primeiro pacote da Fase 1. A parte em código
deste pacote é `aluno/plataforma.py` com testes: constantes e regras
puras, sem tocar no banco atual nem nas três telas. **Nenhum
model/migration nasce antes do DDL real** (ver
`exportar-ddl-real.md`): model espelho com `db_column` chutado é
defeito silencioso.

## Decisões que este desenho aplica

- Um sistema só, sem fork por cliente: variação entre academias é
  configuração e feature flag, nunca código separado.
- Cadastro por convite. O dono da plataforma cadastra a academia,
  ativa os módulos e o sistema envia e-mail de convite ao
  responsável pelo contrato; ele entra, encontra a academia pronta e
  administra a própria academia.
- Várias assinaturas por aluno no modelo, uma principal mais
  adicionais na operação, cobrança consolidada quando os ciclos
  coincidirem; ciclos desencontrados geram cobranças separadas.
- Assinatura (contrato), cobrança (fatura do ciclo, com itens) e
  pagamento (tentativa/liquidação por método, com ID do provedor e
  webhook idempotente) são conceitos separados.
- Métodos de pagamento por etapas atrás de flag: Pix manual já
  funciona e nasce ligado; Pix Automático, cartão recorrente, boleto
  híbrido, cartão parcelado e baixa manual nascem desligados e são
  apresentados na venda como fase seguinte, sem prometer como
  disponível o que não foi validado em produção.
- A conta do provedor de pagamento é de cada academia; o ERP não
  custodia dinheiro de aluno e nunca guarda número de cartão.
- Banco atual é de teste; ao finalizar, banco novo com schema limpo
  pelas migrations.
- Padrões configuráveis: vencimento no aniversário da matrícula
  (academia pode trocar para dia fixo), cinco papéis modelados
  (owner, admin, recepção, instrutor, aluno) com três ativos agora.

## Área do dono da plataforma

Separada das áreas de cada academia, só do dono do sistema (conta
separada, dois fatores). Nela: cadastro e ciclo de vida da academia
(trial, ativa, suspensa, cancelada), plano do SaaS e limites,
módulos/flags por academia, cobrança da assinatura do próprio
sistema, presets de implantação, saúde das integrações sem exibir
segredo e métricas da plataforma. Toda ação do dono sobre uma
academia fica na trilha de auditoria; suporte é exceção auditada e
temporária, nunca impersonação silenciosa. Dono da plataforma não é
o owner da academia: são níveis diferentes.

Ativar módulo ou mudar configuração de uma academia é operação de
dados e não interrompe as outras. Código novo e migration são da
plataforma inteira e entram por deploy controlado, compatível com
todas ao mesmo tempo; a liberação por academia continua por flag.

## Isolamento entre academias

Regra: toda tabela de negócio carrega `academia_id`, toda consulta
filtra por ele e FK composta impede ligação entre academias
diferentes mesmo se a aplicação errar. Neste pacote, a regra está
especificada e testada como função pura
(`exigir_mesma_academia`/`filtrar_da_academia` em
`aluno/plataforma.py`). Com o DDL real e os models, o mesmo teste
vira integração: duas academias de teste, acesso cruzado recebe
403/404, provado por teste automatizado antes de qualquer venda.

## Sequência dos próximos pacotes

1. Jonathan exporta o DDL real e confere (roteiro próprio).
2. Conferência inventário × DDL; conexão ORM sem uso nas views;
   models espelho fiéis, leitura conferida contra o cliente
   Supabase atual.
3. Tabelas novas da plataforma no banco novo (academia, plano do
   SaaS, flags, convites, auditoria) com migrations; área do dono
   mínima: cadastrar academia, ativar módulos, enviar convite.
4. Leituras e escritas só-ERP viram ORM, uma tabela por commit,
   testes verdes a cada passo, sem dual-write.
5. Assinaturas/cobranças/pagamentos modelados; Pix manual segue
   funcionando atrás da flag que já nasce ligada.
6. Cliente Supabase sai das views quando o grep zerar; API Flask só
   aposenta na Fase 4, rota a rota.

Critério de pronto da Fase 1: banco único via ORM sem dual-write,
duas academias isoladas por teste, dono cadastra academia e o
convite chega, responsável opera só a própria academia, Pix manual
segue funcionando, backup restaura e a suíte inteira está verde.
