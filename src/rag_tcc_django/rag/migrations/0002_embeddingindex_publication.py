# Gerado pelo Django 6.0.7 em 2026-08-02

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("rag", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="embeddingindex",
            name="activation_requested",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="embeddingindex",
            name="publication_target",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="publication_indices",
                to="documents.documentversion",
            ),
        ),
        migrations.AddField(
            model_name="embeddingindex",
            name="requested_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="requested_embedding_indices",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="embeddingindex",
            name="requested_by_label",
            field=models.CharField(blank=True, max_length=150),
        ),
        migrations.AddConstraint(
            model_name="embeddingindex",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("activation_requested", True),
                    ("status__in", ("queued", "building", "ready")),
                ),
                fields=("activation_requested",),
                name="rag_one_pending_publication",
            ),
        ),
    ]
