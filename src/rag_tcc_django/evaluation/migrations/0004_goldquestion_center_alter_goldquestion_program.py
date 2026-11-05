# Gerado pelo Django 6.0.7 em 2026-08-15 19:28

from django.db import migrations, models


def infer_question_centers(apps, schema_editor):
    del schema_editor
    GoldQuestion = apps.get_model("evaluation", "GoldQuestion")
    GoldQuestion.objects.exclude(program="").update(center="CTC")


class Migration(migrations.Migration):

    dependencies = [
        ('evaluation', '0003_interface_labels_pt_br'),
    ]

    operations = [
        migrations.AddField(
            model_name='goldquestion',
            name='center',
            field=models.CharField(blank=True, choices=[('', 'Nenhum centro específico'), ('CCA', 'CCA — Centro de Ciências Agrárias'), ('CCB', 'CCB — Centro de Ciências Biológicas'), ('CCE', 'CCE — Centro de Ciências Exatas'), ('CCH', 'CCH — Centro de Ciências Humanas, Letras e Artes'), ('CCS', 'CCS — Centro de Ciências da Saúde'), ('CSA', 'CSA — Centro de Ciências Sociais Aplicadas'), ('CTC', 'CTC — Centro de Tecnologia')], max_length=20, verbose_name='centro de afiliação'),
        ),
        migrations.AlterField(
            model_name='goldquestion',
            name='program',
            field=models.CharField(blank=True, choices=[('', 'Nenhum programa específico'), ('PPU', 'PPU'), ('PPB', 'PPB'), ('PCC', 'PCC'), ('PCV', 'PCV'), ('PGP', 'PGP'), ('PEM', 'PEM'), ('PEQ', 'PEQ'), ('PEU', 'PEU'), ('PEG', 'PEG'), ('PSU', 'PSU'), ('PDS', 'PDS')], max_length=20, verbose_name='programa'),
        ),
        migrations.RunPython(infer_question_centers, migrations.RunPython.noop),
    ]
