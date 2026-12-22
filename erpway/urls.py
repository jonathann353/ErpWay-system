from django.urls import path, include

urlpatterns = [
    path('', include('aluno.urls')),
]
