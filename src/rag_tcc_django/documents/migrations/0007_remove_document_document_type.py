# Gerado pelo Django 6.0.7 em 2026-08-29

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0006_documentversion_source_type"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="document",
            name="document_type",
        ),
    ]
