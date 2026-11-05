# Gerado pelo Django 6.0.7 em 2026-08-15 19:28

from django.db import migrations, models


def classify_legacy_documents(apps, schema_editor):
    del schema_editor
    Document = apps.get_model("documents", "Document")
    for document in Document.objects.all().iterator():
        identified_as_pcc = "PCC" in f"{document.title} {document.slug}".upper()
        if document.program or identified_as_pcc:
            document.institutional_scope = "program"
            document.center = "CTC"
            if identified_as_pcc and not document.program:
                document.program = "PCC"
        else:
            document.institutional_scope = "center"
            document.center = "CTC"
            document.program = ""
        document.save(
            update_fields=("institutional_scope", "center", "program", "updated_at")
        )


class Migration(migrations.Migration):

    dependencies = [
        ('documents', '0004_interface_labels_pt_br'),
    ]

    operations = [
        migrations.AddField(
            model_name='document',
            name='center',
            field=models.CharField(blank=True, choices=[('', 'Nenhum centro específico'), ('CCA', 'CCA — Centro de Ciências Agrárias'), ('CCB', 'CCB — Centro de Ciências Biológicas'), ('CCE', 'CCE — Centro de Ciências Exatas'), ('CCH', 'CCH — Centro de Ciências Humanas, Letras e Artes'), ('CCS', 'CCS — Centro de Ciências da Saúde'), ('CSA', 'CSA — Centro de Ciências Sociais Aplicadas'), ('CTC', 'CTC — Centro de Tecnologia')], default='CTC', max_length=20, verbose_name='centro de ensino'),
        ),
        migrations.AddField(
            model_name='document',
            name='institutional_scope',
            field=models.CharField(choices=[('university', 'Toda a UEM'), ('center', 'Um centro de ensino'), ('program', 'Um programa de pós-graduação')], default='center', max_length=20, verbose_name='aplicabilidade institucional'),
        ),
        migrations.AlterField(
            model_name='document',
            name='program',
            field=models.CharField(blank=True, choices=[('', 'Nenhum programa específico'), ('PPU', 'PPU'), ('PPB', 'PPB'), ('PCC', 'PCC'), ('PCV', 'PCV'), ('PGP', 'PGP'), ('PEM', 'PEM'), ('PEQ', 'PEQ'), ('PEU', 'PEU'), ('PEG', 'PEG'), ('PSU', 'PSU'), ('PDS', 'PDS')], max_length=20, verbose_name='programa'),
        ),
        migrations.RunPython(classify_legacy_documents, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='document',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('center', ''), ('institutional_scope', 'university'), ('program', '')), models.Q(('institutional_scope', 'center'), ('program', ''), models.Q(('center', ''), _negated=True)), models.Q(('institutional_scope', 'program'), models.Q(('center', ''), _negated=True), models.Q(('program', ''), _negated=True)), _connector='OR'), name='documents_valid_institutional_scope'),
        ),
    ]
