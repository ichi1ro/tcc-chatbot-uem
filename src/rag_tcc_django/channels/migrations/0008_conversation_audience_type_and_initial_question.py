# Gerado pelo Django 6.0.7 em 2026-08-16 14:30

from django.db import migrations, models
from django.db.models import Q


def classify_legacy_audiences(apps, schema_editor):
    del schema_editor
    Conversation = apps.get_model("rag_channels", "Conversation")
    for conversation in Conversation.objects.exclude(is_uem_student__isnull=True).iterator(
        chunk_size=500
    ):
        audience_type = "current_student" if conversation.is_uem_student else "external"
        context = dict(conversation.context or {})
        triage = context.get("triage")
        if isinstance(triage, dict):
            context["triage"] = {**triage, "audience_type": audience_type}
        conversation.audience_type = audience_type
        conversation.context = context
        conversation.save(update_fields=("audience_type", "context"))


def remove_audience_from_legacy_context(apps, schema_editor):
    del schema_editor
    Conversation = apps.get_model("rag_channels", "Conversation")
    for conversation in Conversation.objects.exclude(audience_type="").iterator(chunk_size=500):
        context = dict(conversation.context or {})
        triage = context.get("triage")
        if not isinstance(triage, dict) or "audience_type" not in triage:
            continue
        legacy_triage = dict(triage)
        legacy_triage.pop("audience_type", None)
        context["triage"] = legacy_triage
        conversation.context = context
        conversation.save(update_fields=("context",))


class Migration(migrations.Migration):
    dependencies = [
        ("rag_channels", "0007_conversation_center"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversation",
            name="audience_type",
            field=models.CharField(
                blank=True,
                choices=[
                    ("current_student", "Aluno atual"),
                    ("former_student", "Ex-aluno"),
                    ("prospective", "Interessado em ingressar"),
                    ("external", "Público externo"),
                ],
                max_length=20,
                verbose_name="público",
            ),
        ),
        migrations.AddField(
            model_name="conversation",
            name="triage_initial_question",
            field=models.TextField(blank=True, verbose_name="pergunta inicial preservada"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="is_uem_student",
            field=models.BooleanField(
                blank=True,
                null=True,
                verbose_name="estudante atual da UEM",
            ),
        ),
        migrations.RunPython(
            classify_legacy_audiences,
            remove_audience_from_legacy_context,
        ),
        migrations.AddConstraint(
            model_name="conversation",
            constraint=models.CheckConstraint(
                condition=Q(audience_type="")
                | Q(
                    audience_type__in=[
                        "current_student",
                        "former_student",
                        "prospective",
                        "external",
                    ]
                ),
                name="channels_valid_audience_type",
            ),
        ),
    ]
