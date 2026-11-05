# Gerado pelo Django 6.0.7 em 2026-08-15

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rag_channels", "0005_interface_labels_pt_br"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversation",
            name="chatwoot_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("open", "Aberta"),
                    ("pending", "Pendente"),
                    ("snoozed", "Suspensa"),
                    ("resolved", "Resolvida"),
                ],
                max_length=20,
                verbose_name="último estado no Chatwoot",
            ),
        ),
        migrations.AddField(
            model_name="conversation",
            name="chatwoot_sync_attempts",
            field=models.PositiveIntegerField(
                default=0,
                verbose_name="tentativas de sincronização com o Chatwoot",
            ),
        ),
        migrations.AddField(
            model_name="conversation",
            name="chatwoot_sync_error",
            field=models.CharField(
                blank=True,
                max_length=300,
                verbose_name="erro da sincronização com o Chatwoot",
            ),
        ),
        migrations.AddField(
            model_name="conversation",
            name="chatwoot_synced_at",
            field=models.DateTimeField(
                blank=True,
                null=True,
                verbose_name="sincronizado com o Chatwoot em",
            ),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="status",
            field=models.CharField(
                choices=[
                    ("bot", "Bot"),
                    ("investigating", "Investigando"),
                    ("handoff", "Aguardando humano"),
                    ("human", "Atendimento humano"),
                    ("snoozed", "Aguardando retorno"),
                    ("closed", "Encerrado"),
                ],
                default="bot",
                max_length=20,
                verbose_name="situação",
            ),
        ),
    ]
