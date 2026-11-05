"""Torna a URL oficial obrigatória nos formulários (sem alterar o banco)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0010_remove_documentversion_source_type"),
    ]

    operations = [
        migrations.AlterField(
            model_name="document",
            name="official_url",
            field=models.URLField(verbose_name="URL oficial"),
        ),
    ]
