"""Persistência Django para índices vetoriais e execuções de consulta explicáveis."""

from __future__ import annotations

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.contrib.postgres.search import SearchVectorField
from django.db import models
from django.db.models import Q
from django.db.models.functions import Cast
from pgvector.django import HalfVectorField, HnswIndex, VectorField

from rag_tcc_django.documents.models import DocumentVersion, UUIDTimestampModel
from rag_tcc_django.taxonomy import (
    CENTER_CHOICES,
    INSTITUTIONAL_SCOPE_CENTER,
    INSTITUTIONAL_SCOPE_CHOICES,
)


class IndexStatus(models.TextChoices):
    QUEUED = "queued", "Na fila"
    BUILDING = "building", "Construindo"
    READY = "ready", "Pronto"
    ACTIVE = "active", "Ativo"
    RETIRED = "retired", "Desativado"
    FAILED = "failed", "Falhou"


class EmbeddingIndex(UUIDTimestampModel):
    version = models.CharField("versão do índice", max_length=100)
    provider = models.CharField("provedor de embeddings", max_length=40)
    model = models.CharField("modelo de embeddings", max_length=200)
    dimension = models.PositiveIntegerField("dimensão do vetor", default=2048)
    metric = models.CharField("métrica", max_length=20, default="cosine")
    config_fingerprint = models.CharField(
        "impressão digital da configuração",
        max_length=64,
    )
    status = models.CharField(
        "situação",
        max_length=20,
        choices=IndexStatus.choices,
        default=IndexStatus.QUEUED,
    )
    is_active = models.BooleanField("índice ativo", default=False)
    activation_requested = models.BooleanField("ativação solicitada", default=False)
    publication_target = models.ForeignKey(
        DocumentVersion,
        verbose_name="versão documental alvo",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        related_name="publication_indices",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="solicitado por",
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="requested_embedding_indices",
    )
    requested_by_label = models.CharField(
        "identificação do solicitante",
        max_length=150,
        blank=True,
    )
    document_versions = models.ManyToManyField(
        DocumentVersion,
        verbose_name="versões documentais",
        related_name="embedding_indices",
    )
    document_count = models.PositiveIntegerField("quantidade de documentos", default=0)
    parent_count = models.PositiveIntegerField("quantidade de fragmentos pai", default=0)
    child_count = models.PositiveIntegerField("quantidade de fragmentos filho", default=0)
    vector_count = models.PositiveIntegerField("quantidade de vetores", default=0)
    lexical_count = models.PositiveIntegerField("quantidade de índices textuais", default=0)
    error_code = models.CharField("código do erro", max_length=80, blank=True)
    error_detail = models.CharField("detalhe do erro", max_length=300, blank=True)
    started_at = models.DateTimeField("iniciado em", blank=True, null=True)
    finished_at = models.DateTimeField("finalizado em", blank=True, null=True)
    activated_at = models.DateTimeField("ativado em", blank=True, null=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "índice vetorial"
        verbose_name_plural = "índices vetoriais"
        permissions = (("activate_index", "Pode ativar e reverter índices"),)
        constraints = [
            models.UniqueConstraint(
                fields=("is_active",),
                condition=Q(is_active=True),
                name="rag_one_active_index",
            ),
            models.CheckConstraint(condition=Q(dimension=2048), name="rag_dimension_2048"),
            models.CheckConstraint(condition=Q(metric="cosine"), name="rag_metric_cosine"),
            models.UniqueConstraint(
                fields=("activation_requested",),
                condition=Q(
                    activation_requested=True,
                    status__in=(IndexStatus.QUEUED, IndexStatus.BUILDING, IndexStatus.READY),
                ),
                name="rag_one_pending_publication",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.version} — {self.get_status_display()}"


class ParentChunk(UUIDTimestampModel):
    index = models.ForeignKey(
        EmbeddingIndex,
        verbose_name="índice vetorial",
        on_delete=models.CASCADE,
        related_name="parents",
    )
    document_version = models.ForeignKey(
        DocumentVersion,
        verbose_name="versão documental",
        on_delete=models.PROTECT,
        related_name="parent_chunks",
    )
    position = models.PositiveIntegerField("posição")
    text = models.TextField("texto")
    token_count = models.PositiveIntegerField("quantidade de tokens")
    article_or_section = models.CharField("artigo ou seção", max_length=300, blank=True)
    page_start = models.PositiveIntegerField("página inicial")
    page_end = models.PositiveIntegerField("página final")
    source_id = models.CharField("identificador da fonte", max_length=180)
    institutional_scope = models.CharField(
        "aplicabilidade institucional",
        max_length=20,
        choices=INSTITUTIONAL_SCOPE_CHOICES,
        default=INSTITUTIONAL_SCOPE_CENTER,
    )
    center = models.CharField(
        "centro de ensino",
        max_length=20,
        choices=CENTER_CHOICES,
        default="CTC",
        blank=True,
    )
    program = models.CharField("programa", max_length=20, blank=True)
    course = models.CharField("curso", max_length=20, blank=True)
    publication_date = models.DateField("data de publicação", blank=True, null=True)
    effective_date = models.DateField("início da vigência", blank=True, null=True)
    effective_until = models.DateField("fim da vigência", blank=True, null=True)

    class Meta:
        ordering = ("index", "document_version", "position")
        verbose_name = "fragmento pai"
        verbose_name_plural = "fragmentos pai"
        constraints = [
            models.UniqueConstraint(
                fields=("index", "document_version", "position"),
                name="rag_unique_parent_position",
            ),
            models.CheckConstraint(
                condition=Q(page_end__gte=models.F("page_start")),
                name="rag_parent_page_order",
            ),
        ]

    def __str__(self) -> str:
        return self.source_id


class ChildChunk(UUIDTimestampModel):
    index = models.ForeignKey(
        EmbeddingIndex,
        verbose_name="índice vetorial",
        on_delete=models.CASCADE,
        related_name="children",
    )
    parent = models.ForeignKey(
        ParentChunk,
        verbose_name="fragmento pai",
        on_delete=models.CASCADE,
        related_name="children",
    )
    position = models.PositiveIntegerField("posição")
    text = models.TextField("texto")
    token_count = models.PositiveIntegerField("quantidade de tokens")
    overlap_tokens = models.PositiveIntegerField("tokens de sobreposição", default=0)
    page_start = models.PositiveIntegerField("página inicial")
    page_end = models.PositiveIntegerField("página final")
    source_id = models.CharField("identificador da fonte", max_length=220)
    embedding = VectorField("vetor semântico", dimensions=2048)
    search_vector = SearchVectorField(
        "vetor de busca textual",
        blank=True,
        null=True,
        editable=False,
    )

    class Meta:
        ordering = ("index", "parent", "position")
        verbose_name = "fragmento filho"
        verbose_name_plural = "fragmentos filho"
        constraints = [
            models.UniqueConstraint(
                fields=("index", "source_id"),
                name="rag_unique_child_source_per_index",
            ),
            models.UniqueConstraint(
                fields=("parent", "position"),
                name="rag_unique_child_position",
            ),
            models.CheckConstraint(
                condition=Q(page_end__gte=models.F("page_start")),
                name="rag_child_page_order",
            ),
        ]
        indexes = [
            HnswIndex(
                OpClass(
                    Cast("embedding", HalfVectorField(dimensions=2048)),
                    name="halfvec_cosine_ops",
                ),
                name="rag_child_embedding_hnsw",
                m=16,
                ef_construction=64,
            ),
            GinIndex(fields=("search_vector",), name="rag_child_search_vector_gin"),
        ]

    def __str__(self) -> str:
        return self.source_id


class QueryRunStatus(models.TextChoices):
    RUNNING = "running", "Executando"
    ANSWERED = "answered", "Respondido"
    HANDOFF = "handoff", "Encaminhado"
    CLARIFICATION = "clarification", "Aguardando esclarecimento"
    FAILED = "failed", "Falhou"


class QueryRunStage(models.TextChoices):
    CREATED = "created", "Criada"
    INTENT_ROUTER = "intent_router", "Classificação da intenção"
    ANALYSIS = "analysis", "Análise da pergunta"
    RETRIEVAL = "retrieval", "Recuperação de evidências"
    ASSESSMENT = "assessment", "Avaliação das evidências"
    CORRECTIVE_RETRIEVAL = "corrective_retrieval", "Recuperação corretiva"
    CORRECTIVE_ASSESSMENT = "corrective_assessment", "Avaliação corretiva"
    ANSWER = "answer", "Geração da resposta"
    CLARIFICATION = "clarification", "Aguardando esclarecimento"
    HANDOFF = "handoff", "Encaminhamento humano"
    ANSWERED = "answered", "Respondida"
    PIPELINE_FAILED = "pipeline_failed", "Falha no fluxo"
    INTENT_ROUTER_FAILED = "intent_router_failed", "Falha na classificação da intenção"
    ANALYSIS_FAILED = "analysis_failed", "Falha na análise da pergunta"
    RETRIEVAL_FAILED = "retrieval_failed", "Falha na recuperação de evidências"
    ASSESSMENT_FAILED = "assessment_failed", "Falha na avaliação das evidências"
    CORRECTIVE_RETRIEVAL_FAILED = (
        "corrective_retrieval_failed",
        "Falha na recuperação corretiva",
    )
    CORRECTIVE_ASSESSMENT_FAILED = (
        "corrective_assessment_failed",
        "Falha na avaliação corretiva",
    )
    ANSWER_FAILED = "answer_failed", "Falha na geração da resposta"


class QueryRun(UUIDTimestampModel):
    conversation = models.ForeignKey(
        "rag_channels.Conversation",
        verbose_name="conversa",
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="query_runs",
    )
    question = models.TextField("pergunta")
    status = models.CharField(
        "situação",
        max_length=20,
        choices=QueryRunStatus.choices,
        default=QueryRunStatus.RUNNING,
    )
    current_stage = models.CharField(
        "etapa atual",
        max_length=40,
        choices=QueryRunStage.choices,
        default=QueryRunStage.CREATED,
    )
    model = models.CharField("modelo de linguagem", max_length=200, blank=True)
    analysis = models.JSONField("análise", default=dict, blank=True)
    retrieval = models.JSONField("evidências recuperadas", default=list, blank=True)
    sources = models.JSONField("fontes", default=list, blank=True)
    related_sources = models.JSONField("documentos relacionados", default=list, blank=True)
    corrected_query = models.TextField("pergunta corrigida", blank=True)
    needs_clarification = models.BooleanField("precisa de esclarecimento", default=False)
    clarification_question = models.CharField(
        "pergunta de esclarecimento",
        max_length=500,
        blank=True,
    )
    answer = models.TextField("resposta", blank=True)
    handoff = models.BooleanField("encaminhamento humano", default=False)
    handoff_reason = models.CharField("motivo do encaminhamento", max_length=200, blank=True)
    error_code = models.CharField("código do erro", max_length=80, blank=True)
    error_detail = models.CharField("detalhe do erro", max_length=300, blank=True)
    duration_ms = models.PositiveIntegerField("duração em milissegundos", blank=True, null=True)
    finished_at = models.DateTimeField("finalizado em", blank=True, null=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "execução RAG"
        verbose_name_plural = "execuções RAG"
        permissions = (("test_rag", "Pode testar perguntas no RAG"),)

    def __str__(self) -> str:
        return f"{self.id} — {self.get_status_display()}"
