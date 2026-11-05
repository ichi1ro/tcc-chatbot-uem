from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rag_channels", "0003_conversation_clarification_attempts_and_more"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="conversation",
            name="channels_one_pending_clarification",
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
            ),
        ),
        migrations.AddConstraint(
            model_name="conversation",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(pending_question="", clarification_attempts=0)
                    | (
                        ~models.Q(pending_question="")
                        & models.Q(clarification_attempts__gte=1)
                        & models.Q(clarification_attempts__lte=2)
                    )
                ),
                name="channels_bounded_pending_clarification",
            ),
        ),
    ]
