# Gerado pelo Django 6.0.7 em 2026-08-01 14:24

import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="WebhookEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("idempotency_key", models.CharField(max_length=256, unique=True)),
                ("delivery_id", models.CharField(blank=True, max_length=256)),
                ("raw_checksum", models.CharField(max_length=64)),
                ("event_type", models.CharField(max_length=80)),
                ("external_event_id", models.CharField(blank=True, max_length=160)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pendente"),
                            ("processing", "Processando"),
                            ("completed", "Concluído"),
                            ("ignored", "Ignorado"),
                            ("failed", "Falhou"),
                        ],
                        default="pending",
                        max_length=20,
                    ),
                ),
                ("payload", models.JSONField(default=dict)),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("error_code", models.CharField(blank=True, max_length=80)),
                ("error_detail", models.CharField(blank=True, max_length=300)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "verbose_name": "evento de webhook",
                "verbose_name_plural": "eventos de webhook",
                "ordering": ("-created_at",),
            },
        ),
        migrations.CreateModel(
            name="Conversation",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("provider", models.CharField(default="chatwoot", max_length=30)),
                ("account_id", models.CharField(max_length=80)),
                ("inbox_id", models.CharField(max_length=80)),
                ("external_id", models.CharField(max_length=120)),
                ("contact_id", models.CharField(blank=True, max_length=120)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("bot", "Bot"),
                            ("handoff", "Aguardando humano"),
                            ("human", "Atendimento humano"),
                            ("closed", "Encerrado"),
                        ],
                        default="bot",
                        max_length=20,
                    ),
                ),
                ("program", models.CharField(blank=True, max_length=100)),
                ("context", models.JSONField(blank=True, default=dict)),
                ("handoff_reason", models.CharField(blank=True, max_length=200)),
                ("last_message_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "verbose_name": "conversa",
                "verbose_name_plural": "conversas",
                "ordering": ("-updated_at",),
                "permissions": (("manage_handoff", "Pode gerenciar encaminhamentos humanos"),),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("provider", "account_id", "external_id"),
                        name="channels_unique_external_conversation",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="Message",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "direction",
                    models.CharField(
                        choices=[
                            ("inbound", "Entrada"),
                            ("outbound", "Saída"),
                            ("system", "Sistema"),
                        ],
                        max_length=20,
                    ),
                ),
                ("external_id", models.CharField(blank=True, max_length=160)),
                ("content", models.TextField()),
                ("content_checksum", models.CharField(max_length=64)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "conversation",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="messages",
                        to="rag_channels.conversation",
                    ),
                ),
            ],
            options={
                "ordering": ("created_at",),
            },
        ),
        migrations.CreateModel(
            name="OutboundDelivery",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("idempotency_key", models.CharField(max_length=256, unique=True)),
                ("content", models.TextField()),
                ("private", models.BooleanField(default=False)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pendente"),
                            ("sending", "Enviando"),
                            ("retry", "Nova tentativa"),
                            ("sent", "Enviado"),
                            ("failed", "Falhou"),
                        ],
                        default="pending",
                        max_length=20,
                    ),
                ),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("external_message_id", models.CharField(blank=True, max_length=160)),
                ("last_error_code", models.CharField(blank=True, max_length=80)),
                ("last_error_detail", models.CharField(blank=True, max_length=300)),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                (
                    "conversation",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="deliveries",
                        to="rag_channels.conversation",
                    ),
                ),
                (
                    "message",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="delivery",
                        to="rag_channels.message",
                    ),
                ),
            ],
            options={
                "verbose_name": "entrega ao Chatwoot",
                "verbose_name_plural": "entregas ao Chatwoot",
                "ordering": ("-created_at",),
            },
        ),
        migrations.AddConstraint(
            model_name="message",
            constraint=models.UniqueConstraint(
                condition=models.Q(("external_id", ""), _negated=True),
                fields=("conversation", "external_id"),
                name="channels_unique_external_message",
            ),
        ),
    ]
