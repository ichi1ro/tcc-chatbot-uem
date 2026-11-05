# Gerado pelo Django 6.0.7 em 2026-08-08

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0002_document_course_document_document_type_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="documentversion",
            name="checksum_sha256",
            field=models.CharField(
                max_length=64,
                validators=[
                    django.core.validators.RegexValidator(
                        "^[0-9a-f]{64}$",
                        "Checksum SHA-256 inválido.",
                    )
                ],
            ),
        ),
        migrations.AddField(
            model_name="documentversion",
            name="content_source",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="effective_period_revisions",
                to="documents.documentversion",
            ),
        ),
        migrations.AddConstraint(
            model_name="documentversion",
            constraint=models.UniqueConstraint(
                condition=models.Q(("content_source__isnull", True)),
                fields=("checksum_sha256",),
                name="documents_unique_uploaded_checksum",
            ),
        ),
    ]
