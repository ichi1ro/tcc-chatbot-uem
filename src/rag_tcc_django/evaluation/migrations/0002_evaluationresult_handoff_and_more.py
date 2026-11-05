# Gerado pelo Django 6.0.7 em 2026-08-02 23:04

import django.core.validators
import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('evaluation', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='evaluationresult',
            name='handoff',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='evaluationresult',
            name='response_decision_match',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='evaluationrun',
            name='dataset_split',
            field=models.CharField(choices=[('all', 'Todos'), ('calibration', 'Calibração'), ('test', 'Teste')], default='all', max_length=20),
        ),
        migrations.AddField(
            model_name='goldquestion',
            name='course',
            field=models.CharField(blank=True, choices=[('', 'Mestrado e doutorado'), ('masters', 'Mestrado'), ('doctorate', 'Doutorado')], max_length=20),
        ),
        migrations.AddField(
            model_name='goldquestion',
            name='program',
            field=models.CharField(blank=True, choices=[('', 'Todos os programas'), ('PPU', 'PPU'), ('PPB', 'PPB'), ('PCC', 'PCC'), ('PCV', 'PCV'), ('PGP', 'PGP'), ('PEM', 'PEM'), ('PEQ', 'PEQ'), ('PEU', 'PEU'), ('PEG', 'PEG'), ('PSU', 'PSU'), ('PDS', 'PDS')], max_length=20),
        ),
        migrations.AddField(
            model_name='goldquestion',
            name='respondable',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='goldquestion',
            name='split',
            field=models.CharField(choices=[('calibration', 'Calibração'), ('test', 'Teste')], default='calibration', max_length=20),
        ),
        migrations.CreateModel(
            name='HumanEvaluation',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('faithfulness', models.PositiveSmallIntegerField(validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(5)])),
                ('relevance', models.PositiveSmallIntegerField(validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(5)])),
                ('clarity', models.PositiveSmallIntegerField(validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(5)])),
                ('completeness', models.PositiveSmallIntegerField(validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(5)])),
                ('utility', models.PositiveSmallIntegerField(validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(5)])),
                ('trust', models.PositiveSmallIntegerField(validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(5)])),
                ('notes', models.TextField(blank=True)),
                ('evaluator', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='human_rag_evaluations', to=settings.AUTH_USER_MODEL)),
                ('result', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='human_evaluations', to='evaluation.evaluationresult')),
            ],
            options={
                'verbose_name': 'avaliação humana',
                'verbose_name_plural': 'avaliações humanas',
                'ordering': ('result', 'evaluator__username'),
                'constraints': [models.UniqueConstraint(fields=('result', 'evaluator'), name='evaluation_one_human_score_per_evaluator'), models.CheckConstraint(condition=models.Q(('clarity__gte', 1), ('clarity__lte', 5), ('completeness__gte', 1), ('completeness__lte', 5), ('faithfulness__gte', 1), ('faithfulness__lte', 5), ('relevance__gte', 1), ('relevance__lte', 5), ('trust__gte', 1), ('trust__lte', 5), ('utility__gte', 1), ('utility__lte', 5)), name='evaluation_human_scores_1_to_5')],
            },
        ),
    ]
