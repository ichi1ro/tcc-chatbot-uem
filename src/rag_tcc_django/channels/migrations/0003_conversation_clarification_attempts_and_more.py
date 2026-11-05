# Gerado pelo Django 6.0.7 em 2026-08-02 23:04

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rag_channels", "0002_conversation_triage"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversation",
            name="clarification_attempts",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="conversation",
            name="pending_question",
            field=models.TextField(blank=True),
        ),
        migrations.AddConstraint(
            model_name="conversation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("clarification_attempts", 0), ("pending_question", "")),
                    models.Q(
                        models.Q(("pending_question", ""), _negated=True),
                        ("clarification_attempts", 1),
                    ),
                    _connector="OR",
                ),
                name="channels_one_pending_clarification",
            ),
        ),
    ]
