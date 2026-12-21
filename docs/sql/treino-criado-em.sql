-- Rodar uma vez no SQL Editor do Supabase.
-- Adiciona o carimbo de criacao que falta em public.treino.
-- O backfill usa data_inicio ao meio-dia de Sao Paulo como aproximacao:
-- a data exata de criacao dos treinos antigos nao existe no schema atual.
alter table public.treino
  add column if not exists criado_em timestamptz;

update public.treino
set criado_em = ((data_inicio::timestamp + interval '12 hours')
                 at time zone 'America/Sao_Paulo')
where criado_em is null
  and data_inicio is not null;

update public.treino
set criado_em = now()
where criado_em is null;

alter table public.treino
  alter column criado_em set default now(),
  alter column criado_em set not null;

create index if not exists treino_instrutor_criado_em_idx
  on public.treino (cod_instrutor, criado_em desc);
