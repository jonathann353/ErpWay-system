from django.urls import path
from .dominios.app import views as app_views
from .dominios.academia import importacao_views, relatorios
from .dominios.academia import views_admin, views_aluno, views_instrutor
from .dominios.contas import animacao as animacao_views
from .dominios.contas import convites_views
from .dominios.contas import views as contas_views
from .dominios.core import base as core_base
from .dominios.core import dispositivo_views, imagens_views, lgpd_views
from .dominios.pagamentos import views as pagamentos_views
from .dominios.pagamentos import views_gateway, views_metodos
from .dominios.plataforma import academias as plataforma_academias
from .dominios.plataforma import views_assinatura
from .dominios.plataforma import views_dono as plataforma_views
from .dominios.treinos import views as treinos_views

urlpatterns = [
    # API do aplicativo WayGym (aluno): token curto + refresh
    # rotativo revogavel, so os dados do proprio aluno.
    path('api/app/v1/login/', app_views.login, name='app_login'),
    path('api/app/v1/refresh/', app_views.refresh,
         name='app_refresh'),
    path('api/app/v1/logout/', app_views.logout, name='app_logout'),
    path('api/app/v1/inicio/', app_views.inicio,
         name='app_inicio'),
    path('api/app/v1/eu/', app_views.eu, name='app_eu'),
    path('api/app/v1/eu/contato/', app_views.eu_contato,
         name='app_eu_contato'),
    path('api/app/v1/eu/foto/', app_views.eu_foto,
         name='app_eu_foto'),
    path('api/app/v1/eu/foto/remover/', app_views.eu_foto_remover,
         name='app_eu_foto_remover'),
    path('api/app/v1/treinos/', app_views.treinos,
         name='app_treinos'),
    path('api/app/v1/exercicios/<int:cod_exercicio>/concluir/',
         app_views.concluir_exercicio, name='app_concluir_exercicio'),
    path('api/app/v1/catalogo/', app_views.catalogo,
         name='app_catalogo'),
    path('api/app/v1/avaliacoes/', app_views.avaliacoes,
         name='app_avaliacoes'),
    path('api/app/v1/notificacoes/', app_views.notificacoes,
         name='app_notificacoes'),
    path('api/app/v1/notificacoes/lidas/',
         app_views.notificacoes_lidas, name='app_notificacoes_lidas'),
    path('api/app/v1/pagamentos/', app_views.pagamentos,
         name='app_pagamentos'),
    path('api/app/v1/pagamentos/pix/', app_views.gerar_pix,
         name='app_gerar_pix'),
    path('api/app/v1/pagamentos/pix/cancelar/',
         app_views.cancelar_pix, name='app_cancelar_pix'),
    path('api/app/v1/pagamentos/boleto/',
         app_views.emitir_boleto, name='app_emitir_boleto'),
    path('api/app/v1/pagamentos/cartao/cancelar/',
         app_views.cancelar_cartao, name='app_cancelar_cartao'),
    path('api/app/v1/pagamentos/plano-anual/',
         app_views.solicitar_plano_anual,
         name='app_solicitar_plano_anual'),
    # Fase 6: textos legais publicos e saude do sistema.
    path('privacidade/', lgpd_views.privacidade,
         name='privacidade'),
    path('termos/', lgpd_views.termos, name='termos'),
    path('healthz/', lgpd_views.healthz, name='healthz'),
    # Direitos do titular: exportar os proprios dados e
    # solicitar exclusao; admin exporta a academia dele e
    # decide as solicitacoes dela. Dono nao entra.
    path('meus-dados/', lgpd_views.meus_dados,
         name='meus_dados'),
    path('meus-dados/exportar.<str:formato>',
         lgpd_views.exportar_meus_dados,
         name='exportar_meus_dados'),
    path('meus-dados/academia.<str:formato>',
         lgpd_views.exportar_academia,
         name='exportar_academia'),
    path('dashboard/', views_admin.dashboard, name='dashboard'),
    path('financeiro/', views_gateway.financeiro_gateway, name='financeiro_gateway'),
    path('financeiro/mercadopago/conectar/', views_gateway.mercadopago_conectar, name='mercadopago_conectar'),
    path('financeiro/mercadopago/callback/', views_gateway.mercadopago_callback, name='mercadopago_callback'),
    path('financeiro/mercadopago/desconectar/', views_gateway.mercadopago_desconectar, name='mercadopago_desconectar'),
    path('financeiro/stripe/conectar/', views_gateway.stripe_conectar, name='stripe_conectar'),
    path('financeiro/stripe/callback/', views_gateway.stripe_callback, name='stripe_callback'),
    path('webhook/<str:gateway>/', pagamentos_views.webhook_gateway, name='webhook_gateway'),
    path('assinatura/cobranca/<int:cobranca_id>/pix/',
         views_assinatura.assinatura_pix, name='assinatura_pix'),
    path('Aluno/', views_admin.Aluno, name='aluno'),
    # path('instrutor/', views.instrutor_view, name='instrutor'),
    # path('salvar-treino/', views.salvar_treino, name='salvar_treino'),
    path("", contas_views.login_view, name='login'),
    # Animacao pos-login por papel, antes da tela destino.
    path("bem-vindo/", animacao_views.bem_vindo, name='bem_vindo'),
    # Cadastro publico fechado (B02): a rota so explica que o
    # acesso e por convite; nenhuma conta nasce nela.
    path("register/", contas_views.register_view, name="register"),
    # Aceite do convite de primeiro acesso: link pessoal de uso
    # unico enviado por e-mail ao responsavel pelo contrato.
    path('convite/<str:token>/', convites_views.convite_aceitar,
         name='convite_aceitar'),
    # Logo da academia para quem tem convite valido dela; sem
    # convite valido, 404. Nenhuma imagem e publica.
    path('convite/<str:token>/logo/', imagens_views.convite_logo,
         name='convite_logo'),
    # Primeiro acesso de aluno/instrutor (B02): convite emitido
    # pelo admin a partir do modal, aceite de uso unico.
    path('convite/primeiro-acesso/<str:token>/',
         convites_views.convite_primeiro_acesso_aceitar,
         name='convite_primeiro_acesso_aceitar'),
    path('convite/primeiro-acesso/<str:token>/logo/',
         imagens_views.convite_primeiro_acesso_logo,
         name='convite_primeiro_acesso_logo'),
    # Foto/logo autenticados e isolados por tenant/papel.
    path('imagens/logo/<int:academia_id>/',
         imagens_views.logo_academia, name='imagem_logo'),
    path('imagens/foto/<str:papel>/<int:codigo>/',
         imagens_views.foto_pessoa, name='imagem_foto'),
    path('convite-primeiro-acesso/<str:papel>/<int:codigo>/',
         contas_views.enviar_convite_primeiro_acesso,
         name='enviar_convite_primeiro_acesso'),
    # Importacao assistida e onboarding: admin importa/valida na
    # academia dele, instrutor da OK nos alunos dele, aluno e
    # instrutor completam o proprio cadastro. Dono nao entra.
    path('importacao/', importacao_views.importacao_view,
         name='importacao'),
    path('importacao/modelo.csv', importacao_views.modelo_planilha,
         name='importacao_modelo'),
    path('conferencia/', importacao_views.conferencia_instrutor,
         name='conferencia_instrutor'),
    path('completar-cadastro/', importacao_views.completar_cadastro,
         name='completar_cadastro'),
    path('logout/', contas_views.logout_view, name='logout'),
    path('confirmar-dispositivo/', dispositivo_views.confirmar_dispositivo,
         name='confirmar_dispositivo'),
    path('Aluno/editar/<int:cod_aluno>/', views_admin.editar_aluno, name='editar_aluno'),
    path('buscar/', views_admin.buscar_global, name='buscar_global'),
    path('filtrar/', views_admin.filtrar_alunos, name='filtrar_alunos'),
    path('cadastrar-aluno/', views_admin.cadastrar_aluno, name='cadastrar_aluno'),
    path('cadastrar-instrutor/', views_admin.cadastrar_instrutor, name='cadastrar_instrutor'),
    path('gerenciar-plano/', views_admin.gerenciar_plano, name='gerenciar_plano'),
    path('agendar-aula-experimental/', views_admin.agendar_aula_experimental, name='agendar_aula_experimental'),
    path('aula-experimental/<int:aula_id>/presenca/', views_admin.presenca_aula_experimental, name='presenca_aula_experimental'),
    path('aula-experimental/<int:aula_id>/converter/', views_admin.converter_aula_experimental, name='converter_aula_experimental'),
    path('relatorio/csv/', relatorios.relatorio_csv, name='relatorio_csv'),
    path('notificacoes/', core_base.notificacoes, name='notificacoes'),
    path('notificacoes/lidas/', core_base.notificacoes_lidas, name='notificacoes_lidas'),
    path('perfil/<int:cod_aluno>/', views_aluno.perfil, name='perfil'),
    path('listar/instrutor/', views_admin.listar_instrutores, name='listar_instrutores'),
    path('instrutor/dashboard/', views_instrutor.dashboard_instrutor, name='dashboard_instrutor_sem_codigo'),
    path('dashboard_instrutor/<int:cod_instrutor>/', views_instrutor.dashboard_instrutor, name='dashboard_instrutor'),
    path('adicionar-treino/', treinos_views.adicionar_treino, name='adicionar_treino'),
    path("api/treinos/aluno/<int:cod_aluno>/", treinos_views.listar_treinos_do_aluno, name="listar_treinos_do_aluno"),
    path("api/catalogo-exercicios/", treinos_views.catalogo_exercicios, name="catalogo_exercicios"),
    path("adicionar-exercicios/", treinos_views.adicionar_exercicios_ao_treino, name="adicionar_exercicios_ao_treino"),
    path("editar-exercicio/<int:cod_exercicio>/", treinos_views.editar_exercicio, name="editar_exercicio"),
    path('avaliacao/do/instrutor/<int:cod_instrutor>/', treinos_views.salvar_avaliacao, name='salvar_avaliacao'),
    path('avaliacoes/<int:cod_aluno>/', treinos_views.listar_avaliacoes, name='listar_avaliacoes'),
    path('atualizar/exercicio/<int:cod_aluno>/<int:cod_exercicio>/', treinos_views.atualizar_status, name='atualizar_status'),
    path('pagamento/<int:cod_aluno>/', pagamentos_views.criar_pagamento_pix, name='criar_pagamento_pix'),
    path('pagamento/<int:cod_aluno>/cancelar/<str:mp_payment_id>/', pagamentos_views.cancelar_pagamento_pix, name='cancelar_pagamento_pix'),
    path('webhook/', pagamentos_views.webhook_mercadopago, name='webhook_mercadopago'),
    path('dashboard/pagamentos/<int:cod_aluno>/', pagamentos_views.listar_pagamentos, name='listar_pagamentos'),
    path('pagamento/atualizar/<str:payment_id>/', pagamentos_views.atualizar_status_pagamento, name='atualizar_status_pagamento'),
    path('pagamento/<int:cod_aluno>/metodos/', views_metodos.metodos_pagamento, name='metodos_pagamento'),
    path('pagamento/<int:cod_aluno>/cartao-recorrente/', views_metodos.autorizar_cartao, name='autorizar_cartao_recorrente'),
    path('pagamento/<int:cod_aluno>/pix-automatico/', views_metodos.autorizar_pix_automatico, name='autorizar_pix_automatico'),
    path('pagamento/<int:cod_aluno>/cartao-parcelado/', views_metodos.pagar_parcelado, name='pagar_cartao_parcelado'),
    path('pagamento/<int:cod_aluno>/boleto-hibrido/', views_metodos.emitir_boleto, name='emitir_boleto_hibrido'),
    path('pagamento/<int:cod_aluno>/assinatura/<int:assinatura_id>/cancelar/', views_metodos.cancelar_assinatura, name='cancelar_assinatura_aluno'),
    path('pagamento/<int:cod_aluno>/baixa-manual/', views_metodos.baixa_manual, name='baixa_manual_aluno'),
    path('pagamento/<int:cod_aluno>/gateway/', views_metodos.cobrar_gateway, name='cobrar_gateway_aluno'),
    path('relatorio/pdf/<int:cod_aluno>/', relatorios.gerar_relatorio_pdf, name='gerar_relatorio_pdf'),
    path('relatorio/pdf/instrutor/<int:cod_instrutor>/', relatorios.gerar_relatorio_pdf_instrutor, name='gerar_relatorio_pdf_instrutor'),
    path('instrutor/editar/<int:cod_instrutor>/', views_admin.editar_instrutor, name='editar_instrutor'),
    path('Aluno/excluir/<int:cod_aluno>/', views_admin.excluir_aluno, name='excluir_aluno'),
    path('instrutor/excluir/<int:cod_instrutor>/', views_admin.excluir_instrutor, name='excluir_instrutor'),
    # Area do dono da plataforma: papel, login e rotas proprios,
    # separados do admin da academia (sem impersonacao).
    path('dono/login/', plataforma_views.dono_login, name='dono_login'),
    path('dono/sair/', plataforma_views.dono_logout, name='dono_logout'),
    path('dono/dois-fatores/', plataforma_views.dono_dois_fatores,
         name='dono_dois_fatores'),
    path('dono/', plataforma_views.dono_dashboard, name='dono_dashboard'),
    path('dono/academias/criar/', plataforma_academias.academia_criar, name='dono_academia_criar'),
    path('dono/academias.csv', plataforma_academias.academias_csv, name='dono_academias_csv'),
    path('dono/academias/<int:academia_id>/editar/', plataforma_academias.academia_editar, name='dono_academia_editar'),
    path('dono/academias/<int:academia_id>/modulos/<str:modulo>/', plataforma_academias.academia_modulo, name='dono_academia_modulo'),
    path('dono/academias/<int:academia_id>/status/', plataforma_academias.academia_status, name='dono_academia_status'),
    path('dono/academias/<int:academia_id>/convite/<str:acao>/', plataforma_academias.academia_convite, name='dono_academia_convite'),
    path('dono/academias/<int:academia_id>/implantacao/<str:item>/', plataforma_academias.academia_implantacao, name='dono_academia_implantacao'),
    path('dono/academias/<int:academia_id>/revogar-admin/', plataforma_academias.academia_revogar_admin, name='dono_academia_revogar_admin'),
    path('dono/academias/<int:academia_id>/logo/', plataforma_academias.academia_logo, name='dono_academia_logo'),
    path('dono/academias/<int:academia_id>/assinatura/<str:acao>/', plataforma_academias.academia_assinatura, name='dono_academia_assinatura'),

]
