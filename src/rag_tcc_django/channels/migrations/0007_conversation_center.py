# Gerado pelo Django 6.0.7 em 2026-08-15 19:28

from django.db import migrations, models


def infer_legacy_centers(apps, schema_editor):
    del schema_editor
    Conversation = apps.get_model("rag_channels", "Conversation")
    Conversation.objects.exclude(program="").update(center="CTC")


class Migration(migrations.Migration):
    dependencies = [
        ("rag_channels", "0006_conversation_chatwoot_sync"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversation",
            name="center",
            field=models.CharField(
                blank=True,
                choices=[
                    ("", "Nenhum centro específico"),
                    ("CCA", "CCA — Centro de Ciências Agrárias"),
                    ("CCB", "CCB — Centro de Ciências Biológicas"),
                    ("CCE", "CCE — Centro de Ciências Exatas"),
                    ("CCH", "CCH — Centro de Ciências Humanas, Letras e Artes"),
                    ("CCS", "CCS — Centro de Ciências da Saúde"),
                    ("CSA", "CSA — Centro de Ciências Sociais Aplicadas"),
                    ("CTC", "CTC — Centro de Tecnologia"),
                ],
                max_length=20,
                verbose_name="centro de ensino",
            ),
        ),
        migrations.RunPython(infer_legacy_centers, migrations.RunPython.noop),
    ]
