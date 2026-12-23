# Fase 1 — Área do dono da plataforma

Tela exclusiva do dono do sistema, na identidade grafite/amarelo e
no desenho da prévia aprovada: menu lateral no desktop, barra
inferior fixa no mobile (Início | Academias | Convites |
Auditoria, item ativo em pílula amarela, sem hambúrguer), modais
centralizados também no mobile e rodapé padrão do sistema.

O dono gerencia cada academia daqui, sem entrar na conta dela:
não há impersonação. Acesso somente para superusuário ativo
conferido em `auth_user`; aluno, instrutor e admin de academia
recebem 403, e anônimo cai no login.

## Rotas

- `GET /plataforma/` — visão geral: KPIs (trial, ativas,
  suspensas/canceladas, convites pendentes), alertas automáticos
  (convite expirando em até 2 dias, trial vencendo em até 3 dias,
  academia suspensa), tabela de academias (3 linhas + Ver todas),
  busca e filtros por status/plano/módulo, convites pendentes,
  auditoria filtrável por academia e tipo de ação, e a seção
  Assinatura do sistema como próxima fase, sem valores.
- `POST /plataforma/academias/criar/` — cadastra em trial de
  14 dias, com configuração padrão, Pix manual ligado (demais
  métodos desligados) e convite do responsável criado. Depois de
  salvar, a tela reabre no perfil, aba Dados e edição, para
  conferir e corrigir qualquer informação.
- `POST /plataforma/academias/<id>/editar/` — salva dados e
  configuração. Slug é único; documento e telefone são gravados
  só com dígitos; e-mail é normalizado. Trocar responsável ou
  e-mail invalida o convite vigente e cria um novo. Tudo reflete
  em lista, KPIs, alertas, convites, checklist e auditoria.
- `POST /plataforma/academias/<id>/modulos/<modulo>/` — liga ou
  desliga um método de pagamento só naquela academia (Pix manual,
  Pix Automático, cartão recorrente, boleto híbrido, cartão
  parcelado, baixa manual), com auditoria.
- `POST /plataforma/academias/<id>/status/` — converter trial
  para ativa, suspender, reativar (volta ao status anterior;
  cancelada volta como trial de 14 dias) e cancelar. Suspender e
  cancelar exigem motivo, registrado na auditoria. Nada é apagado.
- `POST /plataforma/academias/<id>/convite/reenviar|cancelar/` —
  reemitir revoga o convite anterior e cria outro válido por
  7 dias; cancelar revoga o pendente. Só o hash do token fica no
  banco; o token cru nunca é gravado nem logado.
- `POST /plataforma/academias/<id>/implantacao/<item>/` — itens
  manuais do checklist (dados conferidos, configuração revisada).
  Os demais itens derivam de dados reais: módulos definidos,
  convite enviado e responsável aceitou.
- `POST /plataforma/academias.csv` — exporta as academias dos
  filtros atuais (ponto e vírgula, UTF-8 com BOM) e audita a
  exportação.

O perfil da academia é um modal largo com seis abas: Dados e
edição, Implantação e uso, Configuração, Módulos, Responsável e
convite e Status. Módulos e status valem na hora; dados e
configuração, ao salvar.

## Migration 0003 (gerada, não aplicada)

A prévia exige campos que a migration 0002 não tinha, então
`aluno/migrations/0003_area_do_dono.py` adiciona, sem aplicar:

- `plataforma_academia.nome_responsavel` — nome do responsável
  pelo contrato, editável depois do cadastro;
- `plataforma_academia.status_anterior` — para reativar voltar
  ao status anterior à suspensão;
- `plataforma_academia.trial_termina_em` — fim do trial de
  14 dias, base dos alertas;
- `plataforma_academia.implantacao_dados_conferidos` e
  `implantacao_config_revisada` — itens manuais do checklist;
- `plataforma_convite_academia.enviado_em` — quando o e-mail do
  convite sair de verdade; nulo mostra "envio pendente".

O `sqlmigrate` da 0003 só adiciona colunas nessas duas tabelas.

## Sem tabelas, a tela degrada

Enquanto as migrations 0002/0003 não forem aplicadas no alias
`erp` (ou o alias não estiver configurado), `/plataforma/` abre
com aviso honesto de que as tabelas ainda não foram aplicadas,
sem dado de demonstração, sem erro 500 e sem gravar nada. É o
estado esperado ao puxar esta branch antes da etapa de migrate.

## Limites honestos desta etapa

- **E-mail do convite ainda não sai.** O convite é criado (hash,
  prazo de 7 dias, uso único) e a tela mostra o envio como
  pendente. O envio entra junto com a tela de aceite do convite
  (responsável cria a senha e assume a administração da própria
  academia), para nenhum link apontar para uma página que ainda
  não existe. Nenhum e-mail real é enviado em teste.
- **2FA da conta do dono** ainda não existe; entra antes da
  primeira venda, junto com o endurecimento do login.
- **Assinatura do sistema** é próxima fase: plano SaaS fica
  registrado, mas não há preço, cobrança nem histórico ainda.
- **Uso e limites** (alunos/instrutores por academia) aparecem
  quando as tabelas de domínio tiverem `academia_id`; nenhum
  número é estimado.
- Métodos de pagamento além do Pix manual são flags: ligar a
  flag não implementa o método, que entra por etapas validadas.

## Validação local (sem migrate)

```bash
git fetch origin
git checkout fase1
git pull
python manage.py test aluno --settings=erpway.test_settings
python manage.py check --settings=erpway.test_settings
python manage.py makemigrations --check --dry-run --settings=erpway.test_settings
python manage.py runserver
```

Entrar com a conta superusuária, abrir a dashboard do admin e
clicar em **Área do dono** no menu (ou ir direto a
`/plataforma/`). Antes do migrate, o esperado é o aviso de
tabelas não aplicadas, KPIs zerados e nenhuma gravação. **Não
rodar `migrate` nesta etapa.**

## Aplicação futura das migrations

Etapa separada, com autorização própria, nesta ordem:

1. backup completo do Supabase conferido fora dos repositórios;
2. `python manage.py migrate --plan --database=erp`;
3. `python manage.py migrate --database=erp --fake-initial`;
4. validar `/plataforma/` cadastrando uma academia de teste,
   editando os dados, trocando o e-mail do responsável,
   ligando/desligando um módulo e mudando o status com motivo.
