from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("evaluation", "0007_goldquestion_expected_documents"),
    ]

    operations = [
        migrations.AddField(
            model_name="goldquestion",
            name="expected_decision",
            field=models.CharField(
                blank=True,
                choices=[
                    ("answer", "Responder com fontes"),
                    ("clarify", "Pedir esclarecimento"),
                    ("handoff", "Encaminhar a um atendente"),
                    ("reject", "Recusar por estar fora do domínio"),
                    ("smalltalk", "Responder sem afirmação institucional"),
                ],
                help_text=(
                    "Vazio: responder quando houver documentos esperados; caso contrário, "
                    "encaminhar a um atendente."
                ),
                max_length=20,
                verbose_name="decisão esperada",
            ),
        ),
    ]
