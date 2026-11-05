"""Conjunto de referência e evidências de avaliação reproduzíveis para o TCC."""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from rag_tcc_django.documents.models import UUIDTimestampModel
from rag_tcc_django.taxonomy import (
    CENTER_CHOICES,
    COURSE_CHOICES,
    PROGRAM_CHOICES,
    center_for_program,
    normalize_center,
    normalize_program,
)


class GoldSplit(models.TextChoices):
    CALIBRATION = "calibration", "Calibração"
    TEST = "test", "Teste"


class EvaluationDatasetSplit(models.TextChoices):
    ALL = "all", "Todos"
    CALIBRATION = GoldSplit.CALIBRATION, "Calibração"
    TEST = GoldSplit.TEST, "Teste"


class ExpectedDecision(models.TextChoices):
    ANSWER = "answer", "Responder com fontes"
    CLARIFY = "clarify", "Pedir esclarecimento"
    HANDOFF = "handoff", "Encaminhar a um atendente"
    REJECT = "reject", "Recusar por estar fora do domínio"
    SMALLTALK = "smalltalk", "Responder sem afirmação institucional"


class GoldQuestion(UUIDTimestampModel):
    code = models.SlugField("código", max_length=100, unique=True)
    question = models.TextField("pergunta")
    expected_answer = models.TextField("resposta esperada", blank=True)
    expected_documents = models.ManyToManyField(
        "documents.Document",
        verbose_name="documentos esperados",
        blank=True,
        related_name="gold_questions",
    )
    expected_source_ids = models.JSONField(
        "identificadores das fontes esperadas",
        default=list,
        blank=True,
    )
    category = models.CharField("categoria", max_length=100, blank=True)
    split = models.CharField(
        "conjunto",
        max_length=20,
        choices=GoldSplit.choices,
        default=GoldSplit.CALIBRATION,
    )
    center = models.CharField(
        "centro de afiliação",
        max_length=20,
        choices=CENTER_CHOICES,
        blank=True,
    )
    program = models.CharField(
        "programa",
        max_length=20,
        choices=PROGRAM_CHOICES,
        blank=True,
    )
    course = models.CharField("curso", max_length=20, choices=COURSE_CHOICES, blank=True)
    respondable = models.BooleanField("passível de resposta", default=True)
    expected_decision = models.CharField(
        "decisão esperada",
        max_length=20,
        choices=ExpectedDecision.choices,
        blank=True,
        help_text=(
            "Vazio: responder quando houver documentos esperados; caso contrário, "
            "encaminhar a um atendente."
        ),
    )
    is_active = models.BooleanField("ativa", default=True)

    class Meta:
        ordering = ("code",)
        verbose_name = "pergunta do conjunto de referência"
        verbose_name_plural = "perguntas do conjunto de referência"

    def __str__(self) -> str:
        return self.code

    @property
    def decision(self) -> str:
        """Decisão esperada efetiva, com o padrão derivado de `respondable`."""
        if self.expected_decision:
            return self.expected_decision
        return ExpectedDecision.ANSWER if self.respondable else ExpectedDecision.HANDOFF

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        self.program = normalize_program(self.program)
        self.center = normalize_center(self.center)
        expected_center = center_for_program(self.program)
        if expected_center and self.center and self.center != expected_center:
            errors["center"] = f"O programa {self.program} pertence ao centro {expected_center}."
        elif expected_center:
            self.center = expected_center
        if not isinstance(self.expected_source_ids, list) or any(
            not isinstance(source_id, str) or not source_id.strip()
            for source_id in self.expected_source_ids
        ):
            errors["expected_source_ids"] = "As fontes devem ser uma lista de IDs válidos."
        elif len(self.expected_source_ids) != len(set(self.expected_source_ids)):
            errors["expected_source_ids"] = "Os IDs de fonte não podem se repetir."
        if self.is_active and self.respondable:
            if not self.expected_answer.strip():
                errors["expected_answer"] = "Uma pergunta respondível exige resposta esperada."
        if errors:
            raise ValidationError(errors)


class EvaluationRunStatus(models.TextChoices):
    PENDING = "pending", "Pendente"
    RUNNING = "running", "Executando"
    COMPLETED = "completed", "Concluída"
    FAILED = "failed", "Falhou"


class EvaluationRun(UUIDTimestampModel):
    status = models.CharField(
        "situação",
        max_length=20,
        choices=EvaluationRunStatus.choices,
        default=EvaluationRunStatus.PENDING,
    )
    dataset_split = models.CharField(
        "conjunto avaliado",
        max_length=20,
        choices=EvaluationDatasetSplit.choices,
        default=EvaluationDatasetSplit.ALL,
    )
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="iniciada por",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        related_name="evaluation_runs",
    )
    selected_question_ids = models.JSONField("perguntas selecionadas", default=list, blank=True)
    configuration = models.JSONField("configuração", default=dict)
    summary = models.JSONField("resumo", default=dict, blank=True)
    started_at = models.DateTimeField("iniciada em", blank=True, null=True)
    finished_at = models.DateTimeField("finalizada em", blank=True, null=True)
    error_detail = models.CharField("detalhe do erro", max_length=300, blank=True)

    class Meta:
        ordering = ("-created_at",)
        permissions = (("run_evaluation", "Pode executar o conjunto de referência"),)
        verbose_name = "execução de avaliação"
        verbose_name_plural = "execuções de avaliação"

    def __str__(self) -> str:
        return f"Avaliação {self.id}"


class EvaluationItemStatus(models.TextChoices):
    PENDING = "pending", "Pendente"
    QUEUED = "queued", "Na fila"
    RUNNING = "running", "Executando"
    COMPLETED = "completed", "Concluída"
    FAILED = "failed", "Falhou"


class EvaluationResult(UUIDTimestampModel):
    status = models.CharField(
        "situação",
        max_length=20,
        choices=EvaluationItemStatus.choices,
        default=EvaluationItemStatus.PENDING,
    )
    question_snapshot = models.JSONField("pergunta nesta execução", default=dict, blank=True)
    task_id = models.CharField("tarefa", max_length=100, blank=True)
    started_at = models.DateTimeField("iniciada em", null=True, blank=True)
    finished_at = models.DateTimeField("finalizada em", null=True, blank=True)
    deadline_at = models.DateTimeField("prazo de execução", null=True, blank=True)
    attempts = models.JSONField("tentativas anteriores", default=list, blank=True)

    run = models.ForeignKey(
        EvaluationRun,
        verbose_name="execução de avaliação",
        on_delete=models.CASCADE,
        related_name="results",
    )
    question = models.ForeignKey(
        GoldQuestion,
        verbose_name="pergunta",
        on_delete=models.PROTECT,
        related_name="results",
    )
    query_run = models.ForeignKey(
        "rag.QueryRun",
        verbose_name="execução RAG",
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="evaluation_results",
    )
    answer = models.TextField("resposta", blank=True)
    answered = models.BooleanField("respondida", default=False)
    handoff = models.BooleanField("encaminhamento humano", default=False)
    response_decision_match = models.BooleanField("decisão de resposta correta", default=False)
    grounded = models.BooleanField("fundamentada nas fontes", default=False)
    citation_match = models.BooleanField("citações corretas", default=False)
    metrics = models.JSONField("métricas", default=dict, blank=True)
    error_detail = models.CharField("detalhe do erro", max_length=300, blank=True)

    class Meta:
        ordering = ("run", "question__code")
        constraints = [
            models.UniqueConstraint(
                fields=("run", "question"),
                name="evaluation_unique_question_per_run",
            )
        ]
        verbose_name = "resultado de avaliação"
        verbose_name_plural = "resultados de avaliação"

    def __str__(self) -> str:
        return f"{self.run} — {self.question}"


class HumanEvaluation(UUIDTimestampModel):
    result = models.ForeignKey(
        EvaluationResult,
        verbose_name="resultado de avaliação",
        on_delete=models.CASCADE,
        related_name="human_evaluations",
    )
    evaluator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="avaliador",
        on_delete=models.PROTECT,
        related_name="human_rag_evaluations",
    )
    faithfulness = models.PositiveSmallIntegerField(
        "fidelidade às fontes", validators=(MinValueValidator(1), MaxValueValidator(5))
    )
    relevance = models.PositiveSmallIntegerField(
        "relevância", validators=(MinValueValidator(1), MaxValueValidator(5))
    )
    clarity = models.PositiveSmallIntegerField(
        "clareza", validators=(MinValueValidator(1), MaxValueValidator(5))
    )
    completeness = models.PositiveSmallIntegerField(
        "completude", validators=(MinValueValidator(1), MaxValueValidator(5))
    )
    utility = models.PositiveSmallIntegerField(
        "utilidade", validators=(MinValueValidator(1), MaxValueValidator(5))
    )
    trust = models.PositiveSmallIntegerField(
        "confiança", validators=(MinValueValidator(1), MaxValueValidator(5))
    )
    notes = models.TextField("observações", blank=True)

    class Meta:
        ordering = ("result", "evaluator__username")
        constraints = [
            models.UniqueConstraint(
                fields=("result", "evaluator"),
                name="evaluation_one_human_score_per_evaluator",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    faithfulness__gte=1,
                    faithfulness__lte=5,
                    relevance__gte=1,
                    relevance__lte=5,
                    clarity__gte=1,
                    clarity__lte=5,
                    completeness__gte=1,
                    completeness__lte=5,
                    utility__gte=1,
                    utility__lte=5,
                    trust__gte=1,
                    trust__lte=5,
                ),
                name="evaluation_human_scores_1_to_5",
            ),
        ]
        verbose_name = "avaliação humana"
        verbose_name_plural = "avaliações humanas"

    def __str__(self) -> str:
        return f"{self.result} — {self.evaluator}"
