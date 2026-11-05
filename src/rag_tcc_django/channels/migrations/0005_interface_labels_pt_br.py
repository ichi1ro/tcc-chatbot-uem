# Gerado pelo Django 6.0.7 em 2026-08-09 18:41

import django.core.validators
import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rag_channels", "0004_conversation_investigating"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="message",
            options={
                "ordering": ("created_at",),
                "verbose_name": "mensagem",
                "verbose_name_plural": "mensagens",
            },
        ),
        migrations.AlterField(
            model_name="conversation",
            name="account_id",
            field=models.CharField(max_length=80, verbose_name="identificador da conta"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="clarification_attempts",
            field=models.PositiveSmallIntegerField(
                default=0, verbose_name="tentativas de esclarecimento"
            ),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="contact_id",
            field=models.CharField(
                blank=True, max_length=120, verbose_name="identificador do contato"
            ),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="context",
            field=models.JSONField(blank=True, default=dict, verbose_name="contexto"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="course",
            field=models.CharField(
                blank=True,
                choices=[("masters", "Mestrado"), ("doctorate", "Doutorado")],
                max_length=20,
                verbose_name="curso",
            ),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="entry_year",
            field=models.PositiveSmallIntegerField(
                blank=True,
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(1950),
                    django.core.validators.MaxValueValidator(2200),
                ],
                verbose_name="ano de ingresso",
            ),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="external_id",
            field=models.CharField(
                max_length=120, verbose_name="identificador externo da conversa"
            ),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="handoff_reason",
            field=models.CharField(
                blank=True, max_length=200, verbose_name="motivo do encaminhamento"
            ),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                primary_key=True,
                serialize=False,
                verbose_name="identificador",
            ),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="inbox_id",
            field=models.CharField(max_length=80, verbose_name="identificador da caixa de entrada"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="is_uem_student",
            field=models.BooleanField(blank=True, null=True, verbose_name="estudante da UEM"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="last_message_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="última mensagem em"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="pending_question",
            field=models.TextField(blank=True, verbose_name="pergunta pendente"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="program",
            field=models.CharField(blank=True, max_length=100, verbose_name="programa"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="provider",
            field=models.CharField(default="chatwoot", max_length=30, verbose_name="provedor"),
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
                    ("closed", "Encerrado"),
                ],
                default="bot",
                max_length=20,
                verbose_name="situação",
            ),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="triage_completed_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="triagem concluída em"),
        ),
        migrations.AlterField(
            model_name="conversation",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="message",
            name="content",
            field=models.TextField(verbose_name="conteúdo"),
        ),
        migrations.AlterField(
            model_name="message",
            name="content_checksum",
            field=models.CharField(max_length=64, verbose_name="hash do conteúdo"),
        ),
        migrations.AlterField(
            model_name="message",
            name="conversation",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="messages",
                to="rag_channels.conversation",
                verbose_name="conversa",
            ),
        ),
        migrations.AlterField(
            model_name="message",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="message",
            name="direction",
            field=models.CharField(
                choices=[("inbound", "Entrada"), ("outbound", "Saída"), ("system", "Sistema")],
                max_length=20,
                verbose_name="direção",
            ),
        ),
        migrations.AlterField(
            model_name="message",
            name="external_id",
            field=models.CharField(
                blank=True, max_length=160, verbose_name="identificador externo"
            ),
        ),
        migrations.AlterField(
            model_name="message",
            name="id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                primary_key=True,
                serialize=False,
                verbose_name="identificador",
            ),
        ),
        migrations.AlterField(
            model_name="message",
            name="metadata",
            field=models.JSONField(blank=True, default=dict, verbose_name="metadados"),
        ),
        migrations.AlterField(
            model_name="message",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="attempt_count",
            field=models.PositiveIntegerField(default=0, verbose_name="quantidade de tentativas"),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="content",
            field=models.TextField(verbose_name="conteúdo"),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="conversation",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="deliveries",
                to="rag_channels.conversation",
                verbose_name="conversa",
            ),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="external_message_id",
            field=models.CharField(
                blank=True, max_length=160, verbose_name="identificador externo da mensagem"
            ),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                primary_key=True,
                serialize=False,
                verbose_name="identificador",
            ),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="idempotency_key",
            field=models.CharField(
                max_length=256, unique=True, verbose_name="chave de idempotência"
            ),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="last_error_code",
            field=models.CharField(blank=True, max_length=80, verbose_name="último código de erro"),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="last_error_detail",
            field=models.CharField(
                blank=True, max_length=300, verbose_name="detalhe do último erro"
            ),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="message",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="delivery",
                to="rag_channels.message",
                verbose_name="mensagem",
            ),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="private",
            field=models.BooleanField(default=False, verbose_name="mensagem privada"),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="sent_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="enviado em"),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pendente"),
                    ("sending", "Enviando"),
                    ("retry", "Nova tentativa"),
                    ("sent", "Enviado"),
                    ("failed", "Falhou"),
                ],
                default="pending",
                max_length=20,
                verbose_name="situação",
            ),
        ),
        migrations.AlterField(
            model_name="outbounddelivery",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="attempt_count",
            field=models.PositiveIntegerField(default=0, verbose_name="quantidade de tentativas"),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="delivery_id",
            field=models.CharField(
                blank=True, max_length=256, verbose_name="identificador da entrega"
            ),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="error_code",
            field=models.CharField(blank=True, max_length=80, verbose_name="código do erro"),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="error_detail",
            field=models.CharField(blank=True, max_length=300, verbose_name="detalhe do erro"),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="event_type",
            field=models.CharField(max_length=80, verbose_name="tipo de evento"),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="external_event_id",
            field=models.CharField(
                blank=True, max_length=160, verbose_name="identificador externo do evento"
            ),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                primary_key=True,
                serialize=False,
                verbose_name="identificador",
            ),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="idempotency_key",
            field=models.CharField(
                max_length=256, unique=True, verbose_name="chave de idempotência"
            ),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="payload",
            field=models.JSONField(default=dict, verbose_name="dados recebidos"),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="processed_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="processado em"),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="raw_checksum",
            field=models.CharField(max_length=64, verbose_name="hash do conteúdo bruto"),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pendente"),
                    ("processing", "Processando"),
                    ("completed", "Concluído"),
                    ("ignored", "Ignorado"),
                    ("failed", "Falhou"),
                ],
                default="pending",
                max_length=20,
                verbose_name="situação",
            ),
        ),
        migrations.AlterField(
            model_name="webhookevent",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
    ]
