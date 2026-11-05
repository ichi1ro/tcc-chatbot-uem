# Gerado pelo Django 6.0.7 em 2026-09-04 01:43

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('evaluation', '0004_goldquestion_center_alter_goldquestion_program'),
    ]

    operations = [
        migrations.AlterField(
            model_name='goldquestion',
            name='program',
            field=models.CharField(blank=True, choices=[('', 'Nenhum programa específico'), ('PGA', 'PGA'), ('PPC', 'PPC'), ('PAG', 'PAG'), ('PGM', 'PGM'), ('PPS', 'PPS'), ('PPZ', 'PPZ'), ('PROFAGROEC', 'PROFAGROEC'), ('PGB', 'PGB'), ('PBQ', 'PBQ'), ('PBA', 'PBA'), ('PBC', 'PBC'), ('PFS', 'PFS'), ('PEA', 'PEA'), ('PBE', 'PBE'), ('PCM', 'PCM'), ('PFI', 'PFI'), ('PMA', 'PMA'), ('PQU', 'PQU'), ('MNPEF', 'MNPEF'), ('PROFCIAMB', 'PROFCIAMB'), ('PROFMAT', 'PROFMAT'), ('PGC', 'PGC'), ('PPE', 'PPE'), ('PGF', 'PGF'), ('PGE', 'PGE'), ('PPH', 'PPH'), ('PLE', 'PLE'), ('PMU', 'PMU'), ('PPI', 'PPI'), ('PROFEI', 'PROFEI'), ('PROFHISTORIA', 'PROFHISTÓRIA'), ('PROFLETRAS', 'PROFLETRAS'), ('PPP', 'PPP'), ('PROFEDUCATEC', 'PROFEDUCATEC'), ('PBF', 'PBF'), ('PCS', 'PCS'), ('PCF', 'PCF'), ('PEF', 'PEF'), ('PSE', 'PSE'), ('PGO', 'PGO'), ('PROFAR', 'PROFAR'), ('PROEF', 'PROEF'), ('PROFURG', 'PROFURG'), ('PPA', 'PPA'), ('PCO', 'PCO'), ('PCE', 'PCE'), ('PROFNIT', 'PROFNIT'), ('PPU', 'PPU'), ('PPB', 'PPB'), ('PCC', 'PCC'), ('PDS', 'PDS'), ('PCV', 'PCV'), ('PEG', 'PEG'), ('PGP', 'PGP'), ('PEM', 'PEM'), ('PEQ', 'PEQ'), ('PEU', 'PEU'), ('PSU', 'PSU')], max_length=20, verbose_name='programa'),
        ),
    ]
