"""Visibilidade administrativa e ações controladas para índices e consultas."""

from __future__ import annotations

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse

from rag_tcc_django.admin_layout import TechnicalDetailsMixin
from rag_tcc_django.admin_readonly import ReadOnlyChangeFormMixin
from rag_tcc_django.rag.admin_evidence import render_retrieved_evidence
from rag_tcc_django.rag.corpus import preview_corpus_snapshot
from rag_tcc_django.rag.indexing import (
    IndexStateError,
    activate_index,
    queue_index_build,
    reset_failed_index,
)
from rag_tcc_django.rag.models import (
    ChildChunk,
    EmbeddingIndex,
    IndexStatus,
    ParentChunk,
    QueryRun,
)


@admin.register(EmbeddingIndex)
class EmbeddingIndexAdmin(ReadOnlyChangeFormMixin, admin.ModelAdmin):
    change_list_template = "admin/rag/embeddingindex/change_list.html"
    list_display = (
        "version",
        "model",
        "status",
        "is_active",
        "document_count",
        "parent_count",
        "child_count",
        "lexical_count",
        "created_at",
    )
    list_filter = ("status", "is_active", "provider", "model")
    search_fields = ("version", "model", "config_fingerprint", "error_code")
    filter_horizontal = ("document_versions",)
    actions = ("activate_selected", "retry_selected")
    readonly_fields = (
        *(field.name for field in EmbeddingIndex._meta.fields),
        "document_versions",
    )

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False

    def get_urls(self):  # type: ignore[no-untyped-def]
        return [
            path(
                "build/",
                self.admin_site.admin_view(self.build_view),
                name="rag_embeddingindex_build",
            ),
            *super().get_urls(),
        ]

    def build_view(self, request: HttpRequest) -> HttpResponse:
        if not request.user.has_perm("rag.add_embeddingindex"):
            raise PermissionDenied
        preview = preview_corpus_snapshot()
        if request.method == "POST":
            if request.POST.get("fingerprint") != preview.fingerprint:
                self.message_user(
                    request,
                    "As versões ativas mudaram. Revise o instantâneo novamente.",
                    messages.ERROR,
                )
                return redirect(reverse("admin:rag_embeddingindex_build"))
            try:
                index = queue_index_build()
            except IndexStateError as exc:
                self.message_user(request, str(exc), messages.ERROR)
            else:
                self.log_addition(request, index, "Construção do índice colocada na fila.")
                self.message_user(
                    request,
                    f"Construção de {index} colocada na fila.",
                    messages.SUCCESS,
                )
                return redirect(reverse("admin:rag_embeddingindex_change", args=(index.pk,)))
        return TemplateResponse(
            request,
            "admin/rag/embeddingindex/build.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "title": "Construir índice das versões ativas",
                "preview": preview,
            },
        )

    @admin.action(description="Ativar/reverter para o índice selecionado")
    def activate_selected(self, request: HttpRequest, queryset):  # type: ignore[no-untyped-def]
        if not request.user.has_perm("rag.activate_index"):
            raise PermissionDenied
        if queryset.count() != 1:
            self.message_user(request, "Selecione exatamente um índice.", messages.ERROR)
            return
        try:
            index = activate_index(str(queryset.first().pk))
        except IndexStateError as exc:
            self.message_user(request, str(exc), messages.ERROR)
        else:
            self.log_change(request, index, "Índice ativado.")
            self.message_user(request, "Índice ativado atomicamente.", messages.SUCCESS)

    @admin.action(description="Tentar novamente índices com falha")
    def retry_selected(self, request: HttpRequest, queryset):  # type: ignore[no-untyped-def]
        completed = 0
        for index_id in queryset.filter(status=IndexStatus.FAILED).values_list("pk", flat=True):
            try:
                reset_failed_index(str(index_id), actor=request.user)
            except IndexStateError as exc:
                self.message_user(request, str(exc), messages.ERROR)
            else:
                self.log_change(
                    request, EmbeddingIndex.objects.get(pk=index_id), "Índice recolocado na fila."
                )
                completed += 1
        self.message_user(
            request,
            f"{completed} índice(s) recolocado(s) na fila.",
            messages.SUCCESS,
        )


class ReadOnlyChunkAdmin(ReadOnlyChangeFormMixin, admin.ModelAdmin):
    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False


@admin.register(ParentChunk)
class ParentChunkAdmin(ReadOnlyChunkAdmin):
    list_display = (
        "source_id",
        "document_version",
        "institutional_scope",
        "center",
        "program",
        "course",
        "position",
        "page_start",
        "page_end",
    )
    list_filter = (
        "index",
        "institutional_scope",
        "center",
        "program",
        "course",
        "document_version__document",
    )
    search_fields = ("source_id", "text")
    readonly_fields = tuple(field.name for field in ParentChunk._meta.fields)


@admin.register(ChildChunk)
class ChildChunkAdmin(ReadOnlyChunkAdmin):
    list_display = ("source_id", "index", "parent", "position", "token_count")
    list_filter = ("index",)
    search_fields = ("source_id", "text")
    exclude = ("embedding",)
    readonly_fields = tuple(
        field.name for field in ChildChunk._meta.fields if field.name != "embedding"
    )


@admin.register(QueryRun)
class QueryRunAdmin(TechnicalDetailsMixin, ReadOnlyChunkAdmin):
    overview_fields = (
        "question",
        "status",
        "answer",
        "needs_clarification",
        "clarification_question",
        "handoff",
        "handoff_reason",
        "sources",
        "duration_ms",
        "error_detail",
    )

    change_form_template = "admin/rag/queryrun/change_form.html"
    list_display = (
        "id",
        "status",
        "current_stage",
        "needs_clarification",
        "handoff",
        "duration_ms",
        "created_at",
    )
    list_filter = ("status", "current_stage", "needs_clarification", "handoff", "model")
    search_fields = ("id", "question", "answer", "error_code")
    exclude = ("retrieval",)
    readonly_fields = tuple(
        "retrieval_display" if field.name == "retrieval" else field.name
        for field in QueryRun._meta.fields
    )

    @admin.display(description="Evidências recuperadas")
    def retrieval_display(self, obj: QueryRun) -> str:
        return render_retrieved_evidence(obj.retrieval)
