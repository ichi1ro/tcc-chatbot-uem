"""Configuração raiz de URLs com uma superfície pública intencionalmente pequena."""

from django.contrib import admin
from django.urls import path

from rag_tcc_django.api import api

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", api.urls),
]
