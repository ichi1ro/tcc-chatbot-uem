# Gerado pelo Django 6.0.7 em 2026-08-02 23:04

import django.contrib.postgres.indexes
import django.contrib.postgres.search
from django.db import migrations, models


def create_search_vector_gin(apps, schema_editor):
    schema_editor.execute(
        'CREATE INDEX "rag_child_search_vector_gin" '
        'ON "rag_childchunk" USING gin ("search_vector")'
    )


def drop_search_vector_gin(apps, schema_editor):
    schema_editor.execute('DROP INDEX IF EXISTS "rag_child_search_vector_gin"')


class Migration(migrations.Migration):

    dependencies = [
        ('rag', '0002_embeddingindex_publication'),
    ]

    operations = [
        migrations.AddField(
            model_name='childchunk',
            name='search_vector',
            field=django.contrib.postgres.search.SearchVectorField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='embeddingindex',
            name='lexical_count',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='parentchunk',
            name='course',
            field=models.CharField(blank=True, max_length=20),
        ),
        migrations.AddField(
            model_name='parentchunk',
            name='document_type',
            field=models.CharField(blank=True, max_length=30),
        ),
        migrations.AddField(
            model_name='parentchunk',
            name='effective_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='parentchunk',
            name='effective_until',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='parentchunk',
            name='program',
            field=models.CharField(blank=True, max_length=20),
        ),
        migrations.AddField(
            model_name='parentchunk',
            name='publication_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='queryrun',
            name='clarification_question',
            field=models.CharField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name='queryrun',
            name='needs_clarification',
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name='queryrun',
            name='status',
            field=models.CharField(choices=[('running', 'Executando'), ('answered', 'Respondido'), ('handoff', 'Encaminhado'), ('clarification', 'Aguardando esclarecimento'), ('failed', 'Falhou')], default='running', max_length=20),
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(create_search_vector_gin, drop_search_vector_gin),
            ],
            state_operations=[
                migrations.AddIndex(
                    model_name='childchunk',
                    index=django.contrib.postgres.indexes.GinIndex(fields=['search_vector'], name='rag_child_search_vector_gin'),
                ),
            ],
        ),
    ]
