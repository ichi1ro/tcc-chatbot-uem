# Gerado pelo Django 6.0.7 em 2026-08-15 19:28

from django.db import migrations, models


def classify_legacy_chunks(apps, schema_editor):
    del schema_editor
    ParentChunk = apps.get_model("rag", "ParentChunk")
    ParentChunk.objects.exclude(program="").update(
        institutional_scope="program",
        center="CTC",
    )


class Migration(migrations.Migration):

    dependencies = [
        ('rag', '0004_interface_labels_pt_br'),
    ]

    operations = [
        migrations.AddField(
            model_name='parentchunk',
            name='center',
            field=models.CharField(blank=True, choices=[('', 'Nenhum centro específico'), ('CCA', 'CCA — Centro de Ciências Agrárias'), ('CCB', 'CCB — Centro de Ciências Biológicas'), ('CCE', 'CCE — Centro de Ciências Exatas'), ('CCH', 'CCH — Centro de Ciências Humanas, Letras e Artes'), ('CCS', 'CCS — Centro de Ciências da Saúde'), ('CSA', 'CSA — Centro de Ciências Sociais Aplicadas'), ('CTC', 'CTC — Centro de Tecnologia')], default='CTC', max_length=20, verbose_name='centro de ensino'),
        ),
        migrations.AddField(
            model_name='parentchunk',
            name='institutional_scope',
            field=models.CharField(choices=[('university', 'Toda a UEM'), ('center', 'Um centro de ensino'), ('program', 'Um programa de pós-graduação')], default='center', max_length=20, verbose_name='aplicabilidade institucional'),
        ),
        migrations.RunPython(classify_legacy_chunks, migrations.RunPython.noop),
    ]
