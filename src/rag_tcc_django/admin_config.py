"""Configuração do Django Admin para o painel guiado do projeto."""

from django.contrib.admin.apps import AdminConfig


class RagTccAdminConfig(AdminConfig):
    default_site = "rag_tcc_django.admin_site.GuidedAdminSite"
