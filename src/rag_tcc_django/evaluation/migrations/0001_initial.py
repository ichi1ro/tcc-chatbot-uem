# Gerado pelo Django 6.0.7 em 2026-08-01 14:24

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('rag', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='GoldQuestion',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('code', models.SlugField(max_length=100, unique=True)),
                ('question', models.TextField()),
                ('expected_answer', models.TextField(blank=True)),
                ('expected_source_ids', models.JSONField(blank=True, default=list)),
                ('category', models.CharField(blank=True, max_length=100)),
                ('is_active', models.BooleanField(default=True)),
            ],
            options={
                'verbose_name': 'pergunta do gold set',
                'verbose_name_plural': 'perguntas do gold set',
                'ordering': ('code',),
            },
        ),
        migrations.CreateModel(
            name='EvaluationRun',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('status', models.CharField(choices=[('pending', 'Pendente'), ('running', 'Executando'), ('completed', 'Concluída'), ('failed', 'Falhou')], default='pending', max_length=20)),
                ('configuration', models.JSONField(default=dict)),
                ('summary', models.JSONField(blank=True, default=dict)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('error_detail', models.CharField(blank=True, max_length=300)),
                ('triggered_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='evaluation_runs', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'execução de avaliação',
                'verbose_name_plural': 'execuções de avaliação',
                'ordering': ('-created_at',),
                'permissions': (('run_evaluation', 'Pode executar o gold set'),),
            },
        ),
        migrations.CreateModel(
            name='EvaluationResult',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('answer', models.TextField(blank=True)),
                ('answered', models.BooleanField(default=False)),
                ('grounded', models.BooleanField(default=False)),
                ('citation_match', models.BooleanField(default=False)),
                ('metrics', models.JSONField(blank=True, default=dict)),
                ('error_detail', models.CharField(blank=True, max_length=300)),
                ('query_run', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='evaluation_results', to='rag.queryrun')),
                ('run', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='results', to='evaluation.evaluationrun')),
                ('question', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='results', to='evaluation.goldquestion')),
            ],
            options={
                'verbose_name': 'resultado de avaliação',
                'verbose_name_plural': 'resultados de avaliação',
                'ordering': ('run', 'question__code'),
                'constraints': [models.UniqueConstraint(fields=('run', 'question'), name='evaluation_unique_question_per_run')],
            },
        ),
    ]
