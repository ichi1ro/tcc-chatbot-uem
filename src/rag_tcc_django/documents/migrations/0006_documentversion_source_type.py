# Gerado pelo Django 6.0.7 em 2026-08-16

from django.db import migrations, models
import rag_tcc_django.documents.models


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0005_document_center_document_institutional_scope_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentversion",
            name="source_type",
            field=models.CharField(
                choices=[("pdf", "Arquivo PDF"), ("plain_text", "Texto simples")],
                default="pdf",
                max_length=20,
                verbose_name="tipo de origem",
            ),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="original_file",
            field=models.FileField(
                max_length=500,
                upload_to=rag_tcc_django.documents.models.document_upload_path,
                verbose_name="arquivo original",
            ),
        ),
        migrations.AddConstraint(
            model_name="documentversion",
            constraint=models.CheckConstraint(
                condition=models.Q(source_type__in=["pdf", "plain_text"]),
                name="documents_valid_source_type",
            ),
        ),
    ]
