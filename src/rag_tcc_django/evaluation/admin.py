"""Curadoria do conjunto de referência e evidências de avaliação somente para leitura."""

from __future__ import annotations

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html

from rag_tcc_django.admin_layout import TechnicalDetailsMixin
from rag_tcc_django.admin_readonly import ReadOnlyChangeFormMixin
from rag_tcc_django.evaluation.forms import GoldQuestionForm
from rag_tcc_django.evaluation.models import (
    EvaluationDatasetSplit,
    EvaluationResult,
    EvaluationRun,
    GoldQuestion,
)
from rag_tcc_django.evaluation.services import IncompatibleEvaluation, prepare_evaluation
from rag_tcc_django.evaluation.tasks import execute_evaluation_run


@admin.register(GoldQuestion)
class GoldQuestionAdmin(admin.ModelAdmin):
    form = GoldQuestionForm
    autocomplete_fields = ("expected_documents",)
    exclude = ("category", "respondable", "expected_source_ids")
    list_display = (
        "code",
        "split",
        "expected_decision",
        "center",
        "program",
        "course",
        "is_active",
    )
    list_filter = (
        "is_active",
        "split",
        "expected_decision",
        "center",
        "program",
        "course",
    )
    search_fields = ("code", "question", "expected_answer")
    actions = ("evaluate_selected",)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        field = form.base_fields.get("expected_documents")
        if field is not None:
            field.widget.can_add_related = False
            if request.user.has_perm("documents.add_document"):
                field.help_text = format_html(
                    '{} <a href="{}" target="_blank" rel="noopener noreferrer">'
                    'Adicionar documento</a>.',
                    field.help_text,
                    reverse(f"{self.admin_site.name}:documents_document_upload"),
                )
        return form

    @admin.action(description="Avaliar somente as perguntas selecionadas")
    def evaluate_selected(self, request, queryset):  # type: ignore[no-untyped-def]
        if not request.user.has_perm("evaluation.run_evaluation"):
            raise PermissionDenied
        ids = [str(pk) for pk in queryset.filter(is_active=True).values_list("pk", flat=True)]
        if not ids:
            self.message_user(request, "Selecione ao menos uma pergunta ativa.", messages.ERROR)
            return
        run = EvaluationRun.objects.create(triggered_by=request.user, selected_question_ids=ids)
        prepare_evaluation(str(run.pk))
        self.log_addition(request, run, "Avaliação das perguntas selecionadas criada.")
        transaction.on_commit(lambda: execute_evaluation_run.delay(str(run.pk)))
        self.message_user(
            request, f"Avaliação criada com {len(ids)} pergunta(s).", messages.SUCCESS
        )


@admin.register(EvaluationRun)
class EvaluationRunAdmin(TechnicalDetailsMixin, ReadOnlyChangeFormMixin, admin.ModelAdmin):
    overview_fields = (
        "status",
        "dataset_split",
        "progress",
        "summary",
        "started_at",
        "finished_at",
        "error_detail",
    )

    change_list_template = "admin/evaluation/evaluationrun/change_list.html"
    list_display = (
        "id",
        "dataset_split",
        "status",
        "progress",
        "triggered_by",
        "created_at",
        "finished_at",
    )
    list_filter = ("status", "dataset_split")
    readonly_fields = ("progress", *tuple(field.name for field in EvaluationRun._meta.fields))
    actions = ("run_selected",)

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False

    @admin.display(description="Progresso")
    def progress(self, obj: EvaluationRun) -> str:
        summary = obj.summary
        total = summary.get("total_questions", summary.get("questions", 0))
        done = summary.get("questions", 0)
        failures = summary.get("execution_failures", 0)
        url = reverse("admin:evaluation_evaluationresult_changelist")
        return format_html(
            '<a href="{}?run__id__exact={}">{}/{} concluídas; {} falhas</a>',
            url,
            obj.pk,
            done,
            total,
            failures,
        )

    @admin.action(description="Retomar perguntas pendentes ou com falha")
    def run_selected(self, request, queryset):  # type: ignore[no-untyped-def]
        if not request.user.has_perm("evaluation.run_evaluation"):
            raise PermissionDenied
        for run in queryset:
            try:
                prepare_evaluation(str(run.pk))
            except IncompatibleEvaluation as exc:
                self.message_user(request, str(exc), messages.ERROR)
                continue
            transaction.on_commit(lambda pk=str(run.pk): execute_evaluation_run.delay(pk))
            self.log_change(
                request, run, "Retomada das perguntas pendentes ou com falha solicitada."
            )
        self.message_user(
            request, "As avaliações compatíveis foram encaminhadas para execução.", messages.INFO
        )

    def changelist_view(self, request, extra_context=None):  # type: ignore[no-untyped-def]
        if request.method == "POST" and "create_evaluation" in request.POST:
            if not request.user.has_perm("evaluation.run_evaluation"):
                raise PermissionDenied
            dataset_split = request.POST.get("dataset_split", EvaluationDatasetSplit.ALL)
            if dataset_split not in EvaluationDatasetSplit.values:
                dataset_split = EvaluationDatasetSplit.ALL
            run = EvaluationRun.objects.create(
                triggered_by=request.user,
                dataset_split=dataset_split,
            )
            prepare_evaluation(str(run.pk))
            self.log_addition(request, run, "Avaliação criada e colocada na fila.")
            transaction.on_commit(lambda: execute_evaluation_run.delay(str(run.pk)))
            self.message_user(request, "Avaliação criada e colocada na fila.", messages.SUCCESS)
            return redirect(request.path)
        extra_context = {
            **(extra_context or {}),
            "can_run_evaluation": request.user.has_perm("evaluation.run_evaluation"),
            "dataset_split_choices": EvaluationDatasetSplit.choices,
        }
        return super().changelist_view(request, extra_context=extra_context)


@admin.register(EvaluationResult)
class EvaluationResultAdmin(TechnicalDetailsMixin, ReadOnlyChangeFormMixin, admin.ModelAdmin):
    overview_fields = (
        "run",
        "question",
        "status",
        "answer",
        "answered",
        "handoff",
        "response_decision_match",
        "grounded",
        "citation_match",
        "metrics",
        "error_detail",
    )

    list_display = (
        "run",
        "question",
        "status",
        "error_detail",
        "answered",
        "handoff",
        "grounded",
        "citation_match",
    )
    list_filter = ("status", "answered", "handoff", "grounded", "citation_match")
    search_fields = ("question__code", "answer", "error_detail")
    readonly_fields = tuple(field.name for field in EvaluationResult._meta.fields)

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False
