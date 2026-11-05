from django.apps import AppConfig


class EvaluationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "rag_tcc_django.evaluation"
    verbose_name = "Avaliação"

    def ready(self) -> None:
        from django.db.models.signals import post_migrate

        from rag_tcc_django.access import ensure_role_groups

        post_migrate.connect(
            ensure_role_groups,
            sender=self,
            dispatch_uid="rag_tcc_django.ensure_role_groups",
        )
