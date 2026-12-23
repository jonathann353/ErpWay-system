# Fase 3 — camada de serviço e views finas

Refatoração sem mudar comportamento: mesmas URLs, nomes de
rota (54, inventário idêntico antes/depois), templates,
textos, status HTTP, permissões, tenant, trial somente
leitura, flags, limites e fluxos. Models, migrations,
tabelas e `app_label` intocados; `makemigrations --check`
sem mudanças. Suíte: 240 testes antes, 249 depois (9 novos
só nas fronteiras do serviço).

## Contrato

- **View fina**: autentica/autoriza o papel, lê a entrada
  (POST, corpo JSON, arquivo, sessão), monta o contexto,
  chama o serviço e traduz o resultado nos mesmos
  template/redirect/JSON/mensagem/status de antes.
- **Serviço**: recebe tenant e ator explícitos, sem
  `request` nem template. Devolve `Resultado` (dados,
  mensagem, status) ou levanta `ErroDominio` com a mesma
  mensagem e o mesmo status que a view devolvia.
- **Contexto** (`core/servicos.py`): `ContextoOperacao`
  carrega academia, ator, usuário, notificação amarrada e
  flags já lidas. `exigir_escrita()` trava trial vencido
  somente leitura, `exigir_modulo()` trava flag desligada
  e o limite de alunos ativos trava no cadastro/ativação —
  no serviço também, não só no middleware/view. Sem
  academia (legado), o comportamento histórico permanece:
  módulo ligado e sem somente-leitura.
- Papel continua permissão, não domínio: nenhuma regra é
  duplicada por papel. Pagamento notifica só o admin;
  exercício concluído pelo aluno é definitivo; dono da
  plataforma é papel separado, sem entrar na academia.

## Mapa de serviços

| Domínio | Serviço | View fina |
|---|---|---|
| `core` | `servicos.py` (contexto/erro/resultado), `servicos_notificacoes.py`, pacotes `leituras_orm/` e `escritas_orm/` por domínio | `base.py` (guardas, clientes, wrappers) |
| `contas` | `servicos.py` (login, emissão de convite), `servicos_convite.py` (aceites) | `views.py`, `convites_views.py` |
| `academia` | `servicos.py` (gestão em modais, dashboard), `servicos_telas.py` (perfil/dashboard instrutor), `servicos_relatorios.py`, `servicos_importacao.py`, pacote `importacao/` (parse, validação, gravação, conferência), `onboarding.py` | `views_admin.py`, `views_aluno.py`, `views_instrutor.py`, `relatorios.py`, `importacao_views.py` |
| `treinos` | `servicos.py` (treino, exercício, avaliação, catálogo) | `views.py` |
| `pagamentos` | `servicos.py` (Pix idempotente, webhook, faturamento) | `views.py` |
| `plataforma` | `servicos.py` (academias do dono), `servicos_dono.py` (login, dashboard, 2FA) | `academias.py`, `views_dono.py` |

Código novo entra no serviço do domínio; a view só traduz.
Regra que precisa de tenant/ator recebe `ContextoOperacao`;
auditoria recebe IP explícito; link de convite recebe a
base explícita. Rate limit de login/convite recebe IP
explícito, com a mesma chave de antes.

## Compatibilidade

Nomes históricos continuam importáveis dos caminhos
antigos (fachadas de reexportação em `importacao/`,
`escritas_orm/`, `leituras_orm/` e nas views). Quem faz
patch em teste aponta para o módulo onde a função mora
agora (ex.: `dominios.pagamentos.servicos`,
`dominios.core.leituras_orm.base`); as asserções não
mudaram. O nome do logger acompanha o módulo novo.

## Linhas antes → depois (maiores arquivos)

| Arquivo | Antes | Depois |
|---|---:|---:|
| `academia/importacao.py` | 1.055 | pacote, maior módulo 396 |
| `core/escritas_orm.py` | 901 | pacote, maior módulo 291 |
| `pagamentos/views.py` | 846 | 135 (serviço 722) |
| `academia/views_admin.py` | 796 | 220 (serviço 686) |
| `treinos/views.py` | 637 | 151 (serviço 567) |
| `contas/convites_views.py` | 585 | 54 (serviço 551) |
| `core/leituras_orm.py` | 581 | pacote, maior módulo 163 |
| `plataforma/views_dono.py` | 492 | 92 (serviço 455) |
| `contas/views.py` | 481 | 130 (serviço 420) |
| `plataforma/academias.py` | 466 | 178 (serviço 292) |

## Limites honestos

- Nada aqui aplica migration, faz merge ou deploy: as
  `0005`–`0008` seguem geradas e não aplicadas, no passo
  separado com backup, plano e autorização.
- O isolamento no banco real continua dependendo de
  aplicar `0005`/`0006`, reiniciar e fazer o backfill.
- Serviços ainda chamam a camada ORM/fallback existente;
  aposentar a API Flask rota a rota é a Fase 4.
- Mover models para apps por domínio continua passo
  próprio, depois das migrations e do backfill.
