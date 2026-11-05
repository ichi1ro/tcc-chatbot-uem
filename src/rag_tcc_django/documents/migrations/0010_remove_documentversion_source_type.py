"""Remove o tipo de origem: o corpus passa a aceitar somente PDF."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0009_delete_plain_text_versions"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="documentversion",
            name="documents_valid_source_type",
        ),
        migrations.RemoveField(
            model_name="documentversion",
            name="source_type",
        ),
    ]
