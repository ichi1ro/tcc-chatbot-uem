# Gerado pelo Django 6.0.7 em 2026-08-01 14:24

import django.db.models.deletion
import django.db.models.functions.comparison
import pgvector.django.indexes
import pgvector.django.halfvec
import pgvector.django.vector
import uuid
from django.contrib.postgres.indexes import OpClass
from django.db import migrations, models


def ensure_vector_extension(apps, schema_editor):
    schema_editor.execute('CREATE EXTENSION IF NOT EXISTS vector')


def keep_vector_extension(apps, schema_editor):
    # A reversão das tabelas não remove uma capacidade instalada no banco.
    return


def create_hnsw_index(apps, schema_editor):
    schema_editor.execute(
        'CREATE INDEX "rag_child_embedding_hnsw" '
        'ON "rag_childchunk" USING hnsw '
        '(("embedding"::halfvec(2048)) halfvec_cosine_ops) '
        'WITH (m = 16, ef_construction = 64)'
    )


def drop_hnsw_index(apps, schema_editor):
    schema_editor.execute('DROP INDEX IF EXISTS "rag_child_embedding_hnsw"')


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('documents', '0001_initial'),
        ('rag_channels', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(ensure_vector_extension, keep_vector_extension),
        migrations.CreateModel(
            name='EmbeddingIndex',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('version', models.CharField(max_length=100)),
                ('provider', models.CharField(max_length=40)),
                ('model', models.CharField(max_length=200)),
                ('dimension', models.PositiveIntegerField(default=2048)),
                ('metric', models.CharField(default='cosine', max_length=20)),
                ('config_fingerprint', models.CharField(max_length=64)),
                ('status', models.CharField(choices=[('queued', 'Na fila'), ('building', 'Construindo'), ('ready', 'Pronto'), ('active', 'Ativo'), ('retired', 'Desativado'), ('failed', 'Falhou')], default='queued', max_length=20)),
                ('is_active', models.BooleanField(default=False)),
                ('document_count', models.PositiveIntegerField(default=0)),
                ('parent_count', models.PositiveIntegerField(default=0)),
                ('child_count', models.PositiveIntegerField(default=0)),
                ('vector_count', models.PositiveIntegerField(default=0)),
                ('error_code', models.CharField(blank=True, max_length=80)),
                ('error_detail', models.CharField(blank=True, max_length=300)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('activated_at', models.DateTimeField(blank=True, null=True)),
                ('document_versions', models.ManyToManyField(related_name='embedding_indices', to='documents.documentversion')),
            ],
            options={
                'verbose_name': 'índice vetorial',
                'verbose_name_plural': 'índices vetoriais',
                'ordering': ('-created_at',),
                'permissions': (('activate_index', 'Pode ativar e reverter índices'),),
            },
        ),
        migrations.CreateModel(
            name='ParentChunk',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('position', models.PositiveIntegerField()),
                ('text', models.TextField()),
                ('token_count', models.PositiveIntegerField()),
                ('article_or_section', models.CharField(blank=True, max_length=300)),
                ('page_start', models.PositiveIntegerField()),
                ('page_end', models.PositiveIntegerField()),
                ('source_id', models.CharField(max_length=180)),
                ('document_version', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='parent_chunks', to='documents.documentversion')),
                ('index', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='parents', to='rag.embeddingindex')),
            ],
            options={
                'ordering': ('index', 'document_version', 'position'),
            },
        ),
        migrations.CreateModel(
            name='ChildChunk',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('position', models.PositiveIntegerField()),
                ('text', models.TextField()),
                ('token_count', models.PositiveIntegerField()),
                ('overlap_tokens', models.PositiveIntegerField(default=0)),
                ('page_start', models.PositiveIntegerField()),
                ('page_end', models.PositiveIntegerField()),
                ('source_id', models.CharField(max_length=220)),
                ('embedding', pgvector.django.vector.VectorField(dimensions=2048)),
                ('index', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='children', to='rag.embeddingindex')),
                ('parent', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='children', to='rag.parentchunk')),
            ],
            options={
                'ordering': ('index', 'parent', 'position'),
            },
        ),
        migrations.CreateModel(
            name='QueryRun',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('question', models.TextField()),
                ('status', models.CharField(choices=[('running', 'Executando'), ('answered', 'Respondido'), ('handoff', 'Encaminhado'), ('failed', 'Falhou')], default='running', max_length=20)),
                ('current_stage', models.CharField(default='created', max_length=40)),
                ('model', models.CharField(blank=True, max_length=200)),
                ('analysis', models.JSONField(blank=True, default=dict)),
                ('retrieval', models.JSONField(blank=True, default=list)),
                ('sources', models.JSONField(blank=True, default=list)),
                ('corrected_query', models.TextField(blank=True)),
                ('answer', models.TextField(blank=True)),
                ('handoff', models.BooleanField(default=False)),
                ('handoff_reason', models.CharField(blank=True, max_length=200)),
                ('error_code', models.CharField(blank=True, max_length=80)),
                ('error_detail', models.CharField(blank=True, max_length=300)),
                ('duration_ms', models.PositiveIntegerField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('conversation', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='query_runs', to='rag_channels.conversation')),
            ],
            options={
                'verbose_name': 'execução RAG',
                'verbose_name_plural': 'execuções RAG',
                'ordering': ('-created_at',),
                'permissions': (('test_rag', 'Pode testar perguntas no RAG'),),
            },
        ),
        migrations.AddConstraint(
            model_name='embeddingindex',
            constraint=models.UniqueConstraint(condition=models.Q(('is_active', True)), fields=('is_active',), name='rag_one_active_index'),
        ),
        migrations.AddConstraint(
            model_name='embeddingindex',
            constraint=models.CheckConstraint(condition=models.Q(('dimension', 2048)), name='rag_dimension_2048'),
        ),
        migrations.AddConstraint(
            model_name='embeddingindex',
            constraint=models.CheckConstraint(condition=models.Q(('metric', 'cosine')), name='rag_metric_cosine'),
        ),
        migrations.AddConstraint(
            model_name='parentchunk',
            constraint=models.UniqueConstraint(fields=('index', 'document_version', 'position'), name='rag_unique_parent_position'),
        ),
        migrations.AddConstraint(
            model_name='parentchunk',
            constraint=models.CheckConstraint(condition=models.Q(('page_end__gte', models.F('page_start'))), name='rag_parent_page_order'),
        ),
        migrations.AddConstraint(
            model_name='childchunk',
            constraint=models.UniqueConstraint(fields=('index', 'source_id'), name='rag_unique_child_source_per_index'),
        ),
        migrations.AddConstraint(
            model_name='childchunk',
            constraint=models.UniqueConstraint(fields=('parent', 'position'), name='rag_unique_child_position'),
        ),
        migrations.AddConstraint(
            model_name='childchunk',
            constraint=models.CheckConstraint(condition=models.Q(('page_end__gte', models.F('page_start'))), name='rag_child_page_order'),
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(create_hnsw_index, drop_hnsw_index),
            ],
            state_operations=[
                migrations.AddIndex(
                    model_name='childchunk',
                    index=pgvector.django.indexes.HnswIndex(OpClass(django.db.models.functions.comparison.Cast('embedding', pgvector.django.halfvec.HalfVectorField(dimensions=2048)), name='halfvec_cosine_ops'), ef_construction=64, m=16, name='rag_child_embedding_hnsw'),
                ),
            ],
        ),
    ]
