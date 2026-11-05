# Gerado pelo Django 6.0.7 em 2026-08-09 18:41

import django.contrib.postgres.search
import django.db.models.deletion
import pgvector.django.vector
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0004_interface_labels_pt_br"),
        ("rag", "0003_childchunk_search_vector_and_more"),
        ("rag_channels", "0005_interface_labels_pt_br"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="childchunk",
            options={
                "ordering": ("index", "parent", "position"),
                "verbose_name": "fragmento filho",
                "verbose_name_plural": "fragmentos filho",
            },
        ),
        migrations.AlterModelOptions(
            name="parentchunk",
            options={
                "ordering": ("index", "document_version", "position"),
                "verbose_name": "fragmento pai",
                "verbose_name_plural": "fragmentos pai",
            },
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="embedding",
            field=pgvector.django.vector.VectorField(
                dimensions=2048, verbose_name="vetor semântico"
            ),
        ),
        migrations.AlterField(
            model_name="childchunk",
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
            model_name="childchunk",
            name="index",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="children",
                to="rag.embeddingindex",
                verbose_name="índice vetorial",
            ),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="overlap_tokens",
            field=models.PositiveIntegerField(default=0, verbose_name="tokens de sobreposição"),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="page_end",
            field=models.PositiveIntegerField(verbose_name="página final"),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="page_start",
            field=models.PositiveIntegerField(verbose_name="página inicial"),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="parent",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="children",
                to="rag.parentchunk",
                verbose_name="fragmento pai",
            ),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="position",
            field=models.PositiveIntegerField(verbose_name="posição"),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="search_vector",
            field=django.contrib.postgres.search.SearchVectorField(
                blank=True, editable=False, null=True, verbose_name="vetor de busca textual"
            ),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="source_id",
            field=models.CharField(max_length=220, verbose_name="identificador da fonte"),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="text",
            field=models.TextField(verbose_name="texto"),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="token_count",
            field=models.PositiveIntegerField(verbose_name="quantidade de tokens"),
        ),
        migrations.AlterField(
            model_name="childchunk",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="activated_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="ativado em"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="activation_requested",
            field=models.BooleanField(default=False, verbose_name="ativação solicitada"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="child_count",
            field=models.PositiveIntegerField(
                default=0, verbose_name="quantidade de fragmentos filho"
            ),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="config_fingerprint",
            field=models.CharField(max_length=64, verbose_name="impressão digital da configuração"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="dimension",
            field=models.PositiveIntegerField(default=2048, verbose_name="dimensão do vetor"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="document_count",
            field=models.PositiveIntegerField(default=0, verbose_name="quantidade de documentos"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="document_versions",
            field=models.ManyToManyField(
                related_name="embedding_indices",
                to="documents.documentversion",
                verbose_name="versões documentais",
            ),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="error_code",
            field=models.CharField(blank=True, max_length=80, verbose_name="código do erro"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="error_detail",
            field=models.CharField(blank=True, max_length=300, verbose_name="detalhe do erro"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="finished_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="finalizado em"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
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
            model_name="embeddingindex",
            name="is_active",
            field=models.BooleanField(default=False, verbose_name="índice ativo"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="lexical_count",
            field=models.PositiveIntegerField(
                default=0, verbose_name="quantidade de índices textuais"
            ),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="metric",
            field=models.CharField(default="cosine", max_length=20, verbose_name="métrica"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="model",
            field=models.CharField(max_length=200, verbose_name="modelo de embeddings"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="parent_count",
            field=models.PositiveIntegerField(
                default=0, verbose_name="quantidade de fragmentos pai"
            ),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="provider",
            field=models.CharField(max_length=40, verbose_name="provedor de embeddings"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="publication_target",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="publication_indices",
                to="documents.documentversion",
                verbose_name="versão documental alvo",
            ),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="requested_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="requested_embedding_indices",
                to=settings.AUTH_USER_MODEL,
                verbose_name="solicitado por",
            ),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="requested_by_label",
            field=models.CharField(
                blank=True, max_length=150, verbose_name="identificação do solicitante"
            ),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="started_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="iniciado em"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="status",
            field=models.CharField(
                choices=[
                    ("queued", "Na fila"),
                    ("building", "Construindo"),
                    ("ready", "Pronto"),
                    ("active", "Ativo"),
                    ("retired", "Desativado"),
                    ("failed", "Falhou"),
                ],
                default="queued",
                max_length=20,
                verbose_name="situação",
            ),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="vector_count",
            field=models.PositiveIntegerField(default=0, verbose_name="quantidade de vetores"),
        ),
        migrations.AlterField(
            model_name="embeddingindex",
            name="version",
            field=models.CharField(max_length=100, verbose_name="versão do índice"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="article_or_section",
            field=models.CharField(blank=True, max_length=300, verbose_name="artigo ou seção"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="course",
            field=models.CharField(blank=True, max_length=20, verbose_name="curso"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="document_type",
            field=models.CharField(blank=True, max_length=30, verbose_name="tipo de documento"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="document_version",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="parent_chunks",
                to="documents.documentversion",
                verbose_name="versão documental",
            ),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="effective_date",
            field=models.DateField(blank=True, null=True, verbose_name="início da vigência"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="effective_until",
            field=models.DateField(blank=True, null=True, verbose_name="fim da vigência"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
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
            model_name="parentchunk",
            name="index",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="parents",
                to="rag.embeddingindex",
                verbose_name="índice vetorial",
            ),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="page_end",
            field=models.PositiveIntegerField(verbose_name="página final"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="page_start",
            field=models.PositiveIntegerField(verbose_name="página inicial"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="position",
            field=models.PositiveIntegerField(verbose_name="posição"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="program",
            field=models.CharField(blank=True, max_length=20, verbose_name="programa"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="publication_date",
            field=models.DateField(blank=True, null=True, verbose_name="data de publicação"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="source_id",
            field=models.CharField(max_length=180, verbose_name="identificador da fonte"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="text",
            field=models.TextField(verbose_name="texto"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="token_count",
            field=models.PositiveIntegerField(verbose_name="quantidade de tokens"),
        ),
        migrations.AlterField(
            model_name="parentchunk",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="analysis",
            field=models.JSONField(blank=True, default=dict, verbose_name="análise"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="answer",
            field=models.TextField(blank=True, verbose_name="resposta"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="clarification_question",
            field=models.CharField(
                blank=True, max_length=500, verbose_name="pergunta de esclarecimento"
            ),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="conversation",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="query_runs",
                to="rag_channels.conversation",
                verbose_name="conversa",
            ),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="corrected_query",
            field=models.TextField(blank=True, verbose_name="pergunta corrigida"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="criado em"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="current_stage",
            field=models.CharField(
                choices=[
                    ("created", "Criada"),
                    ("intent_router", "Classificação da intenção"),
                    ("analysis", "Análise da pergunta"),
                    ("retrieval", "Recuperação de evidências"),
                    ("assessment", "Avaliação das evidências"),
                    ("corrective_retrieval", "Recuperação corretiva"),
                    ("corrective_assessment", "Avaliação corretiva"),
                    ("answer", "Geração da resposta"),
                    ("clarification", "Aguardando esclarecimento"),
                    ("handoff", "Encaminhamento humano"),
                    ("answered", "Respondida"),
                    ("pipeline_failed", "Falha no fluxo"),
                    ("intent_router_failed", "Falha na classificação da intenção"),
                    ("analysis_failed", "Falha na análise da pergunta"),
                    ("retrieval_failed", "Falha na recuperação de evidências"),
                    ("assessment_failed", "Falha na avaliação das evidências"),
                    ("corrective_retrieval_failed", "Falha na recuperação corretiva"),
                    ("corrective_assessment_failed", "Falha na avaliação corretiva"),
                    ("answer_failed", "Falha na geração da resposta"),
                ],
                default="created",
                max_length=40,
                verbose_name="etapa atual",
            ),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="duration_ms",
            field=models.PositiveIntegerField(
                blank=True, null=True, verbose_name="duração em milissegundos"
            ),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="error_code",
            field=models.CharField(blank=True, max_length=80, verbose_name="código do erro"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="error_detail",
            field=models.CharField(blank=True, max_length=300, verbose_name="detalhe do erro"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="finished_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="finalizado em"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="handoff",
            field=models.BooleanField(default=False, verbose_name="encaminhamento humano"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="handoff_reason",
            field=models.CharField(
                blank=True, max_length=200, verbose_name="motivo do encaminhamento"
            ),
        ),
        migrations.AlterField(
            model_name="queryrun",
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
            model_name="queryrun",
            name="model",
            field=models.CharField(blank=True, max_length=200, verbose_name="modelo de linguagem"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="needs_clarification",
            field=models.BooleanField(default=False, verbose_name="precisa de esclarecimento"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="question",
            field=models.TextField(verbose_name="pergunta"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="retrieval",
            field=models.JSONField(blank=True, default=list, verbose_name="evidências recuperadas"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="sources",
            field=models.JSONField(blank=True, default=list, verbose_name="fontes"),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="status",
            field=models.CharField(
                choices=[
                    ("running", "Executando"),
                    ("answered", "Respondido"),
                    ("handoff", "Encaminhado"),
                    ("clarification", "Aguardando esclarecimento"),
                    ("failed", "Falhou"),
                ],
                default="running",
                max_length=20,
                verbose_name="situação",
            ),
        ),
        migrations.AlterField(
            model_name="queryrun",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
    ]
