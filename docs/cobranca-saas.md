# Cobrança SaaS (mensalidade do sistema)

Tabela fechada em 2026-12-27: Essencial R$ 149/mês até 100 alunos
ativos, Profissional R$ 249 até 300, Premium R$ 449 até 700;
implantação R$ 499/799/1.199. O dono pode ajustar o valor de uma
academia específica na aba **Assinatura** do modal dela.

## Fluxo

1. Dono salva a assinatura (plano, valores, dia de vencimento).
2. Dono gera a cobrança de mensalidade ou implantação (pendente
   não duplica).
3. Admin da academia abre **Assinatura** na tela dele e gera o Pix
   com a conta Mercado Pago da plataforma (credenciais de ambiente
   existentes, as mesmas do webhook).
4. O webhook `/webhook/` confirma pelo provedor, separado pela
   referência `erpway-saas-v1-...`; a baixa é idempotente e estende
   o período pago em 30 dias. Valor divergente nunca baixa.
5. Baixa manual pelo dono exige motivo e fica na auditoria.

## Atraso

Vencido o período pago, são 7 dias de carência operando normal.
Depois disso a academia entra em somente leitura, igual ao trial
vencido, até regularizar. Pagar a assinatura continua liberado em
somente leitura.

## Migration

As tabelas `plataforma_assinatura_saas` e
`plataforma_cobranca_saas` nascem na migration `0017_cobranca_saas`,
aplicada pelo ritual (`python manage.py ritual_migrations`). Antes
dela, as telas abrem e a cobrança recusa com aviso honesto.
