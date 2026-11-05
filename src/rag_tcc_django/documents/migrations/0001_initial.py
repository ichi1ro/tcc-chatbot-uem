# Gerado pelo Django 6.0.7 em 2026-08-01 14:24

import django.core.validators
import django.db.models.deletion
import rag_tcc_django.documents.models
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Document',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('title', models.CharField(max_length=300)),
                ('slug', models.SlugField(max_length=180, unique=True)),
                ('description', models.TextField(blank=True)),
                ('authority', models.CharField(default='CTC/UEM', max_length=200)),
                ('official_url', models.URLField(blank=True)),
                ('is_enabled', models.BooleanField(default=True)),
            ],
            options={
                'verbose_name': 'documento',
                'verbose_name_plural': 'documentos',
                'ordering': ('title',),
                'permissions': (('publish_document', 'Pode aprovar e publicar documentos'),),
            },
        ),
        migrations.CreateModel(
            name='DocumentVersion',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('version_number', models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ('original_file', models.FileField(max_length=500, upload_to=rag_tcc_django.documents.models.document_upload_path)),
                ('original_filename', models.CharField(max_length=255)),
                ('checksum_sha256', models.CharField(max_length=64, unique=True, validators=[django.core.validators.RegexValidator('^[0-9a-f]{64}$', 'Checksum SHA-256 inválido.')])),
                ('file_size', models.PositiveBigIntegerField()),
                ('effective_date', models.DateField(blank=True, null=True)),
                ('status', models.CharField(choices=[('pending', 'Pendente'), ('extracting', 'Extraindo'), ('extracted', 'Extraído'), ('approved', 'Aprovado'), ('active', 'Ativo'), ('retired', 'Desativado'), ('failed', 'Falhou')], default='pending', max_length=20)),
                ('is_active', models.BooleanField(default=False)),
                ('page_count', models.PositiveIntegerField(default=0)),
                ('useful_page_count', models.PositiveIntegerField(default=0)),
                ('extraction_error', models.CharField(blank=True, max_length=300)),
                ('extraction_started_at', models.DateTimeField(blank=True, null=True)),
                ('extraction_finished_at', models.DateTimeField(blank=True, null=True)),
                ('approved_at', models.DateTimeField(blank=True, null=True)),
                ('activated_at', models.DateTimeField(blank=True, null=True)),
                ('approved_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='approved_document_versions', to=settings.AUTH_USER_MODEL)),
                ('document', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='versions', to='documents.document')),
            ],
            options={
                'verbose_name': 'versão documental',
                'verbose_name_plural': 'versões documentais',
                'ordering': ('document__title', '-version_number'),
            },
        ),
        migrations.CreateModel(
            name='DocumentStatusEvent',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('from_status', models.CharField(blank=True, max_length=20)),
                ('to_status', models.CharField(max_length=20)),
                ('actor_label', models.CharField(max_length=150)),
                ('details', models.JSONField(blank=True, default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='document_status_events', to=settings.AUTH_USER_MODEL)),
                ('version', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='status_events', to='documents.documentversion')),
            ],
            options={
                'verbose_name': 'evento documental',
                'verbose_name_plural': 'eventos documentais',
                'ordering': ('-created_at',),
            },
        ),
        migrations.CreateModel(
            name='DocumentPage',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('page_number', models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ('text', models.TextField()),
                ('character_count', models.PositiveIntegerField(default=0)),
                ('word_count', models.PositiveIntegerField(default=0)),
                ('useful', models.BooleanField(default=False)),
                ('diagnostic', models.CharField(max_length=40)),
                ('version', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='pages', to='documents.documentversion')),
            ],
            options={
                'verbose_name': 'página extraída',
                'verbose_name_plural': 'páginas extraídas',
                'ordering': ('version', 'page_number'),
            },
        ),
        migrations.AddConstraint(
            model_name='documentversion',
            constraint=models.UniqueConstraint(fields=('document', 'version_number'), name='documents_unique_version_number'),
        ),
        migrations.AddConstraint(
            model_name='documentversion',
            constraint=models.UniqueConstraint(condition=models.Q(('is_active', True)), fields=('document',), name='documents_one_active_version'),
        ),
        migrations.AddConstraint(
            model_name='documentversion',
            constraint=models.CheckConstraint(condition=models.Q(('page_count__gte', 0), ('useful_page_count__gte', 0)), name='documents_nonnegative_page_counts'),
        ),
        migrations.AddConstraint(
            model_name='documentversion',
            constraint=models.CheckConstraint(condition=models.Q(('useful_page_count__lte', models.F('page_count'))), name='documents_useful_not_above_total'),
        ),
        migrations.AddConstraint(
            model_name='documentpage',
            constraint=models.UniqueConstraint(fields=('version', 'page_number'), name='documents_unique_page_number'),
        ),
    ]
