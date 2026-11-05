# Gerado pelo Django 6.0.7 em 2026-08-09 18:41

import django.core.validators
import django.db.models.deletion
import rag_tcc_django.documents.models
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0003_documentversion_content_source"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="document",
            name="authority",
            field=models.CharField(
                default="CTC/UEM", max_length=200, verbose_name="órgão responsável"
            ),
        ),
        migrations.AlterField(
            model_name="document",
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
            model_name="document",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="document",
            name="description",
            field=models.TextField(blank=True, verbose_name="descrição"),
        ),
        migrations.AlterField(
            model_name="document",
            name="document_type",
            field=models.CharField(
                choices=[
                    ("regulation", "Regulamento"),
                    ("resolution", "Resolução"),
                    ("ordinance", "Portaria"),
                    ("notice", "Edital"),
                    ("manual", "Manual ou orientação"),
                    ("form", "Formulário"),
                    ("other", "Outro"),
                ],
                default="other",
                max_length=30,
                verbose_name="tipo de documento",
            ),
        ),
        migrations.AlterField(
            model_name="document",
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
            model_name="document",
            name="is_enabled",
            field=models.BooleanField(default=True, verbose_name="habilitado"),
        ),
        migrations.AlterField(
            model_name="document",
            name="official_url",
            field=models.URLField(blank=True, verbose_name="URL oficial"),
        ),
        migrations.AlterField(
            model_name="document",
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
            model_name="document",
            name="publication_date",
            field=models.DateField(
                blank=True, null=True, verbose_name="data de publicação oficial"
            ),
        ),
        migrations.AlterField(
            model_name="document",
            name="slug",
            field=models.SlugField(
                max_length=180, unique=True, verbose_name="identificador de URL"
            ),
        ),
        migrations.AlterField(
            model_name="document",
            name="title",
            field=models.CharField(max_length=300, verbose_name="título"),
        ),
        migrations.AlterField(
            model_name="document",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="documentpage",
            name="character_count",
            field=models.PositiveIntegerField(default=0, verbose_name="quantidade de caracteres"),
        ),
        migrations.AlterField(
            model_name="documentpage",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="documentpage",
            name="diagnostic",
            field=models.CharField(
                choices=[
                    ("empty_text", "Sem texto"),
                    ("inconsistent_text", "Texto inconsistente"),
                    ("useful_text", "Texto útil"),
                    ("insufficient_text", "Texto insuficiente"),
                ],
                max_length=40,
                verbose_name="diagnóstico",
            ),
        ),
        migrations.AlterField(
            model_name="documentpage",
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
            model_name="documentpage",
            name="page_number",
            field=models.PositiveIntegerField(
                validators=[django.core.validators.MinValueValidator(1)],
                verbose_name="número da página",
            ),
        ),
        migrations.AlterField(
            model_name="documentpage",
            name="text",
            field=models.TextField(verbose_name="texto extraído"),
        ),
        migrations.AlterField(
            model_name="documentpage",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="documentpage",
            name="useful",
            field=models.BooleanField(default=False, verbose_name="conteúdo útil"),
        ),
        migrations.AlterField(
            model_name="documentpage",
            name="version",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="pages",
                to="documents.documentversion",
                verbose_name="versão documental",
            ),
        ),
        migrations.AlterField(
            model_name="documentpage",
            name="word_count",
            field=models.PositiveIntegerField(default=0, verbose_name="quantidade de palavras"),
        ),
        migrations.AlterField(
            model_name="documentstatusevent",
            name="actor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="document_status_events",
                to=settings.AUTH_USER_MODEL,
                verbose_name="usuário responsável",
            ),
        ),
        migrations.AlterField(
            model_name="documentstatusevent",
            name="actor_label",
            field=models.CharField(max_length=150, verbose_name="identificação do responsável"),
        ),
        migrations.AlterField(
            model_name="documentstatusevent",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="registrado em"),
        ),
        migrations.AlterField(
            model_name="documentstatusevent",
            name="details",
            field=models.JSONField(blank=True, default=dict, verbose_name="detalhes"),
        ),
        migrations.AlterField(
            model_name="documentstatusevent",
            name="from_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("", "Novo"),
                    ("pending", "Pendente"),
                    ("extracting", "Extraindo"),
                    ("extracted", "Extraído"),
                    ("approved", "Aprovado"),
                    ("active", "Ativo"),
                    ("retired", "Desativado"),
                    ("failed", "Falhou"),
                ],
                max_length=20,
                verbose_name="situação anterior",
            ),
        ),
        migrations.AlterField(
            model_name="documentstatusevent",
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
            model_name="documentstatusevent",
            name="to_status",
            field=models.CharField(
                choices=[
                    ("pending", "Pendente"),
                    ("extracting", "Extraindo"),
                    ("extracted", "Extraído"),
                    ("approved", "Aprovado"),
                    ("active", "Ativo"),
                    ("retired", "Desativado"),
                    ("failed", "Falhou"),
                ],
                max_length=20,
                verbose_name="nova situação",
            ),
        ),
        migrations.AlterField(
            model_name="documentstatusevent",
            name="version",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="status_events",
                to="documents.documentversion",
                verbose_name="versão documental",
            ),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="activated_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="ativado em"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="approved_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="aprovado em"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="approved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="approved_document_versions",
                to=settings.AUTH_USER_MODEL,
                verbose_name="aprovado por",
            ),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="checksum_sha256",
            field=models.CharField(
                max_length=64,
                validators=[
                    django.core.validators.RegexValidator(
                        "^[0-9a-f]{64}$", "Checksum SHA-256 inválido."
                    )
                ],
                verbose_name="hash SHA-256",
            ),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="content_source",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="effective_period_revisions",
                to="documents.documentversion",
                verbose_name="versão de origem do conteúdo",
            ),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="document",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="versions",
                to="documents.document",
                verbose_name="documento",
            ),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="effective_date",
            field=models.DateField(blank=True, null=True, verbose_name="início da vigência"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="effective_until",
            field=models.DateField(blank=True, null=True, verbose_name="fim da vigência"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="extraction_error",
            field=models.CharField(blank=True, max_length=300, verbose_name="erro da extração"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="extraction_finished_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="término da extração"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="extraction_started_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="início da extração"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="file_size",
            field=models.PositiveBigIntegerField(verbose_name="tamanho do arquivo em bytes"),
        ),
        migrations.AlterField(
            model_name="documentversion",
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
            model_name="documentversion",
            name="is_active",
            field=models.BooleanField(default=False, verbose_name="versão ativa"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="original_file",
            field=models.FileField(
                max_length=500,
                upload_to=rag_tcc_django.documents.models.document_upload_path,
                verbose_name="arquivo PDF original",
            ),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="original_filename",
            field=models.CharField(max_length=255, verbose_name="nome do arquivo original"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="page_count",
            field=models.PositiveIntegerField(default=0, verbose_name="total de páginas"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pendente"),
                    ("extracting", "Extraindo"),
                    ("extracted", "Extraído"),
                    ("approved", "Aprovado"),
                    ("active", "Ativo"),
                    ("retired", "Desativado"),
                    ("failed", "Falhou"),
                ],
                default="pending",
                max_length=20,
                verbose_name="situação",
            ),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="useful_page_count",
            field=models.PositiveIntegerField(default=0, verbose_name="páginas úteis"),
        ),
        migrations.AlterField(
            model_name="documentversion",
            name="version_number",
            field=models.PositiveIntegerField(
                validators=[django.core.validators.MinValueValidator(1)],
                verbose_name="número da versão",
            ),
        ),
    ]
