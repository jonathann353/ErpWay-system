from django.urls import path, include

from aluno.dominios.core import lgpd_views

urlpatterns = [
    path('', include('aluno.urls')),
]

# Fase 6: paginas de erro na identidade, sem vazar detalhe.
handler403 = lgpd_views.erro_403
handler404 = lgpd_views.erro_404
handler500 = lgpd_views.erro_500
