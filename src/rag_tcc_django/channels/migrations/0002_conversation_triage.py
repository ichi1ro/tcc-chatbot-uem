# Gerado pelo Django 6.0.7 em 2026-08-02

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rag_channels", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversation",
            name="course",
            field=models.CharField(
                blank=True,
                choices=[("masters", "Mestrado"), ("doctorate", "Doutorado")],
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="conversation",
            name="entry_year",
            field=models.PositiveSmallIntegerField(
                blank=True,
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(1950),
                    django.core.validators.MaxValueValidator(2200),
                ],
            ),
        ),
        migrations.AddField(
            model_name="conversation",
            name="is_uem_student",
            field=models.BooleanField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="conversation",
            name="triage_completed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="conversation",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("entry_year__isnull", True))
                    | models.Q(("entry_year__gte", 1950), ("entry_year__lte", 2200))
                ),
                name="channels_valid_entry_year",
            ),
        ),
    ]
