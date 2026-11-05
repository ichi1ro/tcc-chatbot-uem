# Gerado pelo Django 6.0.7 em 2026-08-09 18:41

import django.core.validators
import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("evaluation", "0002_evaluationresult_handoff_and_more"),
        ("rag", "0004_interface_labels_pt_br"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="evaluationrun",
            options={
                "ordering": ("-created_at",),
                "permissions": (("run_evaluation", "Pode executar o conjunto de referência"),),
                "verbose_name": "execução de avaliação",
                "verbose_name_plural": "execuções de avaliação",
            },
        ),
        migrations.AlterModelOptions(
            name="goldquestion",
            options={
                "ordering": ("code",),
                "verbose_name": "pergunta do conjunto de referência",
                "verbose_name_plural": "perguntas do conjunto de referência",
            },
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="answer",
            field=models.TextField(blank=True, verbose_name="resposta"),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="answered",
            field=models.BooleanField(default=False, verbose_name="respondida"),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="citation_match",
            field=models.BooleanField(default=False, verbose_name="citações corretas"),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="error_detail",
            field=models.CharField(blank=True, max_length=300, verbose_name="detalhe do erro"),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="grounded",
            field=models.BooleanField(default=False, verbose_name="fundamentada nas fontes"),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="handoff",
            field=models.BooleanField(default=False, verbose_name="encaminhamento humano"),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                primary_key=True,
                serialize=False,
                verbose_name="identificador",
            ),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="metrics",
            field=models.JSONField(blank=True, default=dict, verbose_name="métricas"),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="query_run",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="evaluation_results",
                to="rag.queryrun",
                verbose_name="execução RAG",
            ),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="question",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="results",
                to="evaluation.goldquestion",
                verbose_name="pergunta",
            ),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="response_decision_match",
            field=models.BooleanField(default=False, verbose_name="decisão de resposta correta"),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="run",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="results",
                to="evaluation.evaluationrun",
                verbose_name="execução de avaliação",
            ),
        ),
        migrations.AlterField(
            model_name="evaluationresult",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="configuration",
            field=models.JSONField(default=dict, verbose_name="configuração"),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="dataset_split",
            field=models.CharField(
                choices=[("all", "Todos"), ("calibration", "Calibração"), ("test", "Teste")],
                default="all",
                max_length=20,
                verbose_name="conjunto avaliado",
            ),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="error_detail",
            field=models.CharField(blank=True, max_length=300, verbose_name="detalhe do erro"),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="finished_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="finalizada em"),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                primary_key=True,
                serialize=False,
                verbose_name="identificador",
            ),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="started_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="iniciada em"),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pendente"),
                    ("running", "Executando"),
                    ("completed", "Concluída"),
                    ("failed", "Falhou"),
                ],
                default="pending",
                max_length=20,
                verbose_name="situação",
            ),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="summary",
            field=models.JSONField(blank=True, default=dict, verbose_name="resumo"),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="triggered_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="evaluation_runs",
                to=settings.AUTH_USER_MODEL,
                verbose_name="iniciada por",
            ),
        ),
        migrations.AlterField(
            model_name="evaluationrun",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="category",
            field=models.CharField(blank=True, max_length=100, verbose_name="categoria"),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="code",
            field=models.SlugField(max_length=100, unique=True, verbose_name="código"),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="course",
            field=models.CharField(
                blank=True,
                choices=[
                    ("", "Mestrado e doutorado"),
                    ("masters", "Mestrado"),
                    ("doctorate", "Doutorado"),
                ],
                max_length=20,
                verbose_name="curso",
            ),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="expected_answer",
            field=models.TextField(blank=True, verbose_name="resposta esperada"),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="expected_source_ids",
            field=models.JSONField(
                blank=True, default=list, verbose_name="identificadores das fontes esperadas"
            ),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                primary_key=True,
                serialize=False,
                verbose_name="identificador",
            ),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="is_active",
            field=models.BooleanField(default=True, verbose_name="ativa"),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="program",
            field=models.CharField(
                blank=True,
                choices=[
                    ("", "Todos os programas"),
                    ("PPU", "PPU"),
                    ("PPB", "PPB"),
                    ("PCC", "PCC"),
                    ("PCV", "PCV"),
                    ("PGP", "PGP"),
                    ("PEM", "PEM"),
                    ("PEQ", "PEQ"),
                    ("PEU", "PEU"),
                    ("PEG", "PEG"),
                    ("PSU", "PSU"),
                    ("PDS", "PDS"),
                ],
                max_length=20,
                verbose_name="programa",
            ),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="question",
            field=models.TextField(verbose_name="pergunta"),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="respondable",
            field=models.BooleanField(default=True, verbose_name="passível de resposta"),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="split",
            field=models.CharField(
                choices=[("calibration", "Calibração"), ("test", "Teste")],
                default="calibration",
                max_length=20,
                verbose_name="conjunto",
            ),
        ),
        migrations.AlterField(
            model_name="goldquestion",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="clarity",
            field=models.PositiveSmallIntegerField(
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(5),
                ],
                verbose_name="clareza",
            ),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="completeness",
            field=models.PositiveSmallIntegerField(
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(5),
                ],
                verbose_name="completude",
            ),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="evaluator",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="human_rag_evaluations",
                to=settings.AUTH_USER_MODEL,
                verbose_name="avaliador",
            ),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="faithfulness",
            field=models.PositiveSmallIntegerField(
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(5),
                ],
                verbose_name="fidelidade às fontes",
            ),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="id",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                primary_key=True,
                serialize=False,
                verbose_name="identificador",
            ),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="notes",
            field=models.TextField(blank=True, verbose_name="observações"),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="relevance",
            field=models.PositiveSmallIntegerField(
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(5),
                ],
                verbose_name="relevância",
            ),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="result",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="human_evaluations",
                to="evaluation.evaluationresult",
                verbose_name="resultado de avaliação",
            ),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="trust",
            field=models.PositiveSmallIntegerField(
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(5),
                ],
                verbose_name="confiança",
            ),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="humanevaluation",
            name="utility",
            field=models.PositiveSmallIntegerField(
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(5),
                ],
                verbose_name="utilidade",
            ),
        ),
    ]
