# Pacote 7 — integridade, flags, validação e dispositivo

Fecha os médios M01 (integridade multi-tenant de transição),
M02 (flags fail-open/configuração decorativa) e M14 (validação
de API/relatório), e adiciona vínculo de dispositivo com step-up.

## Flags e configuração

- Academia vinculada com flag ilegível fecha o módulo, inclusive
  Pix/cobrança. Só o legado realmente sem `academia_id` mantém o
  padrão histórico ligado.
- Snapshot de revalidação guarda cada módulo implementado
  (`pix_manual`, `aulas_experimentais`, `notificações`,
  `relatorios_pdf`); nenhum herda o estado do Pix.
- Dono alterna aulas, notificações e relatórios no perfil da
  academia, além dos módulos de pagamento.
- Vencimento, assinaturas, cobrança, matrícula, tolerância e
  bloqueio são rotulados como preferências registradas para a
  fase de cobrança recorrente; ainda não governam a operação.

## Validação

- Corpo JSON precisa ser objeto e ter no máximo 256 KB.
- Exercícios: no máximo 100 por envio; série 1–100, repetição
  1–1000, carga finita 0–1000 kg; booleanos não viram número.
- Avaliação: peso/altura/meta finitos e plausíveis, data não
  futura e IMC calculado no servidor.
- Plano: mensalidade positiva finita, matrícula zero ou positiva,
  teto de R$ 1.000.000 e nome limitado.
- Relatório: teto de linhas, célula CSV neutralizada contra
  fórmula e gráfico só com IMC finito/plausível.
- Catálogo de GIFs pinado no commit conhecido `6eaf83c`, com
  teto de tamanho/itens e caminho relativo `.gif` validado.

## Dispositivo e step-up

- Primeiro acesso (login ou aceite de convite) vincula a sessão
  ao aparelho: cookie HttpOnly aleatório, fingerprint grosseiro
  (navegador/sistema/idioma) e rede aproximada. Só hashes HMAC
  são guardados; sem User-Agent bruto, IP preciso ou token.
- Troca de rede sozinha não barra (IP móvel).
- Outro aparelho ou fingerprint incompatível pede confirmação:
  2FA/recuperação para o dono, senha para os demais, com rate
  limit. Sucesso gira a sessão, troca o vínculo e envia aviso
  por e-mail sem código/token/IP/fingerprint.
- Cookie de geração antiga após rotação revoga a família
  inteira; a sessão atual também cai no próximo pedido.
- Ações sensíveis (excluir aluno/instrutor, exportar dados,
  importar, cancelar Pix, ações do dono sobre academias e
  solicitação LGPD) pedem step-up recente
  (`ERP_STEP_UP_JANELA_SEGUNDOS`, padrão 15 minutos).
- Sessão anterior ao Pacote 7 confirma uma vez antes de vincular;
  cookie antigo não vira confiável no escuro.
- Retenção padrão de 180 dias
  (`ERP_RETENCAO_DISPOSITIVOS_DIAS`); exportação LGPD leva só
  metadados, anonimização apaga vínculos e `retencao_dados`
  expurga expirados/revogados/antigos com `--aplicar`.

## Migration 0016 (gerada, não aplicada neste pacote)

`0016_pacote7_dispositivo_integridade` cria
`plataforma_dispositivo_confiavel` e, no PostgreSQL, uniques por
academia, checks de `academia_id` obrigatório e FKs compostas
cross-tenant. Constraints nascem `NOT VALID`: bloqueiam escrita
nova inválida sem fingir que linhas legadas foram validadas.
Uniques globais de slug/documento/e-mail são removidas pelo nome
real do catálogo; `mp_payment_id` continua global por ser
identificador do provedor.

Antes da 0016, dispositivo/step-up roda por sessão + cache
compartilhado (Redis em staging/produção; sem Redis degrada por
processo). Aplicar segue o ritual: backup conferido,
`preparar_migrations_fase1` (`pronto_0014`, `pronto_0015` ou
`pronto_0016` conforme o estado), autorização explícita e
`python manage.py migrate aluno --database=erp`.
