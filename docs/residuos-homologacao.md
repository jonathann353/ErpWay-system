# Resíduos da auditoria de homologação (25/12/2026)

Mapeamento em 27/12/2026 sobre a main `eeb0b29` e fechamento em código.

## Já fechados pelos Pacotes 1–8 e trabalhos posteriores
- C01 sessões no PostgreSQL; H01/H02 isolamento fail-closed;
  H03 dependências com lockfile (resíduo Pillow sem correção
  publicada); H04 Pix órfão reconcilia; H05/H06 corridas de
  importação/onboarding com lock; H07 LGPD operacional;
  H08/H09 staging, CI, backup/restore ensaiado, monitoramento e
  rollback provados; cobrança SaaS implementada e provada.
- M02 flags fail-closed; M03 rate limit distribuído; M04 2FA
  obrigatório sem reuso; M05 CSV neutralizado; M06 tetos de
  importação; M07 SRI/CSP (Tailwind local; compilar CSS segue
  como melhoria); M09 router de imagem; M10 convite com lock;
  M13 KPI Decimal/sem teto silencioso; M14 validação de API.
- B01 logout/Pix POST; B03 login genérico; B04 foto legada e
  template morto; B06 polling 15s; B07 modais padrão único.

## Fechados nesta rodada
- M08: gate do dono fail-closed com banco configurado.
- M11: aula experimental exige data/hora futuras, instrutor
  ativo e sem conflito; presença/conversão com trava otimista
  (convertida terminal mesmo em corrida).
- M12: excluir/inativar confere linhas atingidas; instrutor
  com aluno ativo não é excluído/inativado sem redistribuir.
- B02: webhook com janela de frescor do `ts` (10 min) contra
  replay, além da assinatura e da conferência de valor.
- B08: `pt-br` e `America/Sao_Paulo`; README atualizado.
- M01/M10: migration `0018` preparada (não aplicada): valida
  constraints NOT VALID da 0016 se não houver legado sem
  academia e cria uniques case-insensitive de username/e-mail.
  Aplicar só pelo ritual, com backup.

## Restantes honestos
- Aplicar a `0018` pelo ritual nos bancos (local e staging).
- Backup agendado/PITR e deploy de produção (orçamento).
- Revisão jurídica de privacidade/termos/contrato.
- Domínio e marca INPI (adiados por orçamento).
- Tailwind compilado e CSP sem `unsafe-eval` fechados em
  2026-12-27 (nonce nos blocos; `unsafe-inline` so em atributos);
  performance/a11y finas (B06/B07) como melhoria contínua.
