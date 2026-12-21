-- Saneamento de treino.conclusao a partir dos exercicios.
-- true: treino com exercicios e todos concluidos.
-- false: treino com exercicio e algum pendente (concluido null/false).
-- Treino sem exercicio fica como esta. Nao apaga dado.
update public.treino t
set conclusao = (
  select bool_and(coalesce(e.concluido, false))
  from public.exercicio e
  where e.cod_treino = t.cod_treino
)
where exists (
  select 1 from public.exercicio e where e.cod_treino = t.cod_treino
)
and t.conclusao is distinct from (
  select bool_and(coalesce(e.concluido, false))
  from public.exercicio e
  where e.cod_treino = t.cod_treino
);

-- Conferencia depois de rodar:
-- select conclusao, count(*) from public.treino group by conclusao;
