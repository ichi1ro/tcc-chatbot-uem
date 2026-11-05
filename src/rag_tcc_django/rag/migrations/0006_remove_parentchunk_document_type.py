# Gerado pelo Django 6.0.7 em 2026-08-29

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0007_remove_document_document_type"),
        ("rag", "0005_parentchunk_center_parentchunk_institutional_scope"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="parentchunk",
            name="document_type",
        ),
    ]
