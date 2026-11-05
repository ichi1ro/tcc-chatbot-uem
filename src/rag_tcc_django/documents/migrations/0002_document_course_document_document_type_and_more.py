# Gerado pelo Django 6.0.7 em 2026-08-02 23:04

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('documents', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='document',
            name='course',
            field=models.CharField(blank=True, choices=[('', 'Mestrado e doutorado'), ('masters', 'Mestrado'), ('doctorate', 'Doutorado')], max_length=20),
        ),
        migrations.AddField(
            model_name='document',
            name='document_type',
            field=models.CharField(choices=[('regulation', 'Regulamento'), ('resolution', 'Resolução'), ('ordinance', 'Portaria'), ('notice', 'Edital'), ('manual', 'Manual ou orientação'), ('form', 'Formulário'), ('other', 'Outro')], default='other', max_length=30),
        ),
        migrations.AddField(
            model_name='document',
            name='program',
            field=models.CharField(blank=True, choices=[('', 'Todos os programas'), ('PPU', 'PPU'), ('PPB', 'PPB'), ('PCC', 'PCC'), ('PCV', 'PCV'), ('PGP', 'PGP'), ('PEM', 'PEM'), ('PEQ', 'PEQ'), ('PEU', 'PEU'), ('PEG', 'PEG'), ('PSU', 'PSU'), ('PDS', 'PDS')], max_length=20),
        ),
        migrations.AddField(
            model_name='document',
            name='publication_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='documentversion',
            name='effective_until',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name='documentversion',
            constraint=models.CheckConstraint(condition=models.Q(('effective_date__isnull', True), ('effective_until__isnull', True), ('effective_until__gte', models.F('effective_date')), _connector='OR'), name='documents_valid_effective_period'),
        ),
    ]
