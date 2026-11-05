from django.apps import AppConfig


class ChannelsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "rag_tcc_django.channels"
    label = "rag_channels"
    verbose_name = "Atendimento"
