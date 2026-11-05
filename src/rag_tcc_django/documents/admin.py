"""Administração guiada do corpus com ações explícitas de mudança de estado."""

from __future__ import annotations

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import (
    FileResponse,
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseNotAllowed,
)
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from rag_tcc_django.admin_readonly import ReadOnlyChangeFormMixin
from rag_tcc_django.documents.forms import (
    DocumentSubmissionForm,
    DocumentVersionSubmissionForm,
    EffectivePeriodUpdateForm,
)
from rag_tcc_django.documents.models import (
    Document,
    DocumentPage,
    DocumentStatusEvent,
    DocumentVersion,
    DocumentVersionStatus,
)
from rag_tcc_django.documents.services import (
    DocumentStateError,
    activate_version,
    approve_version,
    reset_failed_extraction,
    revise_effective_period,
    submit_document_version,
    submit_new_document,
)
from rag_tcc_django.rag.corpus import get_corpus_dashboard, preview_corpus_snapshot
from rag_tcc_django.rag.indexing import (
    IndexStateError,
    queue_corpus_publication,
    reset_failed_index,
)
from rag_tcc_django.rag.models import EmbeddingIndex, IndexStatus


def _guided_document_sidebar(
    request: HttpRequest,
    *,
    current: str,
    document: Document | None = None,
    version: DocumentVersion | None = None,
) -> dict[str, object]:
    """Monta a navegação do documento atual sem exibir outras áreas administrativas."""
    links: list[dict[str, object]] = [
        {
            "label": "Corpus do assistente",
            "url": reverse("admin:index"),
            "current": current == "corpus",
        }
    ]
    if version is not None:
        document = version.document
        if request.user.has_perm("documents.view_documentversion"):
            links.append(
                {
                    "label": "Revisar documento",
                    "url": reverse(
                        "admin:documents_documentversion_review",
                        args=(version.pk,),
                    ),
                    "current": current == "review",
                }
            )
        if request.user.has_perm("documents.publish_document"):
            links.append(
                {
                    "label": "Alterar vigência",
                    "url": reverse(
                        "admin:documents_documentversion_effective_period",
                        args=(version.pk,),
                    ),
                    "current": current == "effective_period",
                }
            )
        if (
            request.user.has_perm("documents.publish_document")
            and version.status
            in {
                DocumentVersionStatus.EXTRACTED,
                DocumentVersionStatus.APPROVED,
                DocumentVersionStatus.ACTIVE,
            }
            and version.useful_page_count > 0
        ):
            links.append(
                {
                    "label": "Aprovar e publicar",
                    "url": reverse(
                        "admin:documents_documentversion_publish",
                        args=(version.pk,),
                    ),
                    "current": current == "publish",
                }
            )
        if request.user.has_perm("documents.view_documentversion"):
            links.append(
                {
                    "label": "Baixar conteúdo original",
                    "url": reverse(
                        "admin:documents_documentversion_download",
                        args=(version.pk,),
                    ),
                    "current": False,
                }
            )
    if document is not None and request.user.has_perms(
        ("documents.add_document", "documents.change_document")
    ):
        links.append(
            {
                "label": "Enviar nova versão",
                "url": reverse(
                    "admin:documents_document_upload_version",
                    args=(document.pk,),
                ),
                "current": current == "upload_version",
            }
        )
    elif document is None and request.user.has_perm("documents.add_document"):
        links.append(
            {
                "label": "Adicionar documento",
                "url": reverse("admin:documents_document_upload"),
                "current": current == "upload_document",
            }
        )
    return {
        "label": "Documento atual" if document is not None else "Corpus",
        "title": document.title if document is not None else "Gerenciar documentos",
        "links": links,
    }


class DocumentVersionInline(admin.TabularInline):
    model = DocumentVersion
    extra = 0
    can_delete = False
    fields = (
        "version_number",
        "status",
        "is_active",
        "page_count",
        "created_at",
    )
    readonly_fields = fields
    show_change_link = True

    def has_add_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    def get_search_results(self, request, queryset, search_term):
        queryset, duplicates = super().get_search_results(request, queryset, search_term)
        if (
            request.GET.get("app_label") == "evaluation"
            and request.GET.get("model_name") == "goldquestion"
            and request.GET.get("field_name") == "expected_documents"
        ):
            from rag_tcc_django.evaluation.documents import available_documents

            queryset = queryset.filter(pk__in=available_documents().values("pk"))
        return queryset, duplicates

    change_list_template = "admin/documents/document/change_list.html"
    change_form_template = "admin/documents/document/change_form.html"
    list_display = (
        "title",
        "institutional_scope",
        "center",
        "program",
        "active_version_label",
        "is_enabled",
        "updated_at",
    )
    list_filter = (
        "is_enabled",
        "institutional_scope",
        "center",
        "program",
        "course",
        "authority",
    )
    search_fields = ("title", "slug", "description")
    prepopulated_fields = {"slug": ("title",)}
    inlines = (DocumentVersionInline,)

    @admin.display(description="Versão ativa")
    def active_version_label(self, obj: Document) -> str:
        version = obj.active_version
        return f"v{version.version_number}" if version else "—"

    def get_urls(self):  # type: ignore[no-untyped-def]
        return [
            path(
                "upload/",
                self.admin_site.admin_view(self.upload_document_view),
                name="documents_document_upload",
            ),
            path(
                "<uuid:document_id>/upload-version/",
                self.admin_site.admin_view(self.upload_version_view),
                name="documents_document_upload_version",
            ),
            *super().get_urls(),
        ]

    def upload_document_view(self, request: HttpRequest) -> HttpResponse:
        if not self.has_add_permission(request):
            raise PermissionDenied
        form = DocumentSubmissionForm(request.POST or None, request.FILES or None)
        if request.method == "POST" and form.is_valid():
            try:
                version = submit_new_document(
                    title=form.cleaned_data["title"],
                    slug=form.cleaned_data["slug"],
                    description=form.cleaned_data["description"],
                    authority=form.cleaned_data["authority"],
                    official_url=form.cleaned_data["official_url"],
                    institutional_scope=form.cleaned_data["institutional_scope"],
                    center=form.cleaned_data["center"],
                    program=form.cleaned_data["program"],
                    course=form.cleaned_data["course"],
                    publication_date=form.cleaned_data["publication_date"],
                    effective_date=form.cleaned_data["effective_date"],
                    effective_until=form.cleaned_data["effective_until"],
                    uploaded_file=form.cleaned_data["uploaded_file"],
                    checksum_sha256=form.cleaned_data["checksum_sha256"],
                    actor=request.user,
                )
            except DocumentStateError as exc:
                form.add_error(None, str(exc))
            else:
                self.message_user(
                    request,
                    f"{version} recebido; o processamento foi colocado na fila.",
                    messages.SUCCESS,
                )
                return redirect(
                    reverse("admin:documents_documentversion_review", args=(version.pk,))
                )
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Adicionar documento ao corpus",
            "form": form,
            "guided_sidebar": _guided_document_sidebar(
                request,
                current="upload_document",
            ),
        }
        return TemplateResponse(request, "admin/documents/document/upload.html", context)

    def upload_version_view(self, request: HttpRequest, document_id) -> HttpResponse:
        document = self.get_object(request, document_id)
        if document is None:
            raise Http404
        if not self.has_change_permission(request, document) or not request.user.has_perm(
            "documents.add_document"
        ):
            raise PermissionDenied
        form = DocumentVersionSubmissionForm(request.POST or None, request.FILES or None)
        if request.method == "POST" and form.is_valid():
            version = submit_document_version(
                document_id=str(document.pk),
                effective_date=form.cleaned_data["effective_date"],
                effective_until=form.cleaned_data["effective_until"],
                uploaded_file=form.cleaned_data["uploaded_file"],
                checksum_sha256=form.cleaned_data["checksum_sha256"],
                actor=request.user,
            )
            self.message_user(
                request,
                f"A versão v{version.version_number} foi recebida e será processada.",
                messages.SUCCESS,
            )
            return redirect(reverse("admin:documents_documentversion_review", args=(version.pk,)))
        return TemplateResponse(
            request,
            "admin/documents/document/upload_version.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "title": f"Enviar nova versão — {document.title}",
                "document": document,
                "form": form,
                "guided_sidebar": _guided_document_sidebar(
                    request,
                    current="upload_version",
                    document=document,
                ),
            },
        )


@admin.register(DocumentVersion)
class DocumentVersionAdmin(ReadOnlyChangeFormMixin, admin.ModelAdmin):
    change_form_template = "admin/documents/documentversion/change_form.html"
    list_display = (
        "document",
        "version_number",
        "status",
        "is_active",
        "page_count",
        "useful_page_count",
        "created_at",
    )
    list_filter = ("status", "is_active", "document")
    search_fields = ("document__title", "original_filename", "checksum_sha256")
    actions = ("approve_selected", "activate_selected", "retry_selected")
    exclude = ("original_file",)
    readonly_fields = (
        "document",
        "version_number",
        "download_link",
        "original_filename",
        "checksum_sha256",
        "content_source",
        "file_size",
        "effective_date",
        "effective_until",
        "status",
        "is_active",
        "page_count",
        "useful_page_count",
        "extraction_error",
        "extraction_started_at",
        "extraction_finished_at",
        "approved_at",
        "approved_by",
        "activated_at",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False

    def get_urls(self):  # type: ignore[no-untyped-def]
        return [
            path(
                "<uuid:object_id>/review/",
                self.admin_site.admin_view(self.review_view),
                name="documents_documentversion_review",
            ),
            path(
                "<uuid:object_id>/publish/",
                self.admin_site.admin_view(self.publish_view),
                name="documents_documentversion_publish",
            ),
            path(
                "<uuid:object_id>/effective-period/",
                self.admin_site.admin_view(self.effective_period_view),
                name="documents_documentversion_effective_period",
            ),
            path(
                "<uuid:object_id>/retry-extraction/",
                self.admin_site.admin_view(self.retry_extraction_view),
                name="documents_documentversion_retry_extraction",
            ),
            path(
                "<uuid:object_id>/retry-publication/",
                self.admin_site.admin_view(self.retry_publication_view),
                name="documents_documentversion_retry_publication",
            ),
            path(
                "<uuid:object_id>/download/",
                self.admin_site.admin_view(self.download_view),
                name="documents_documentversion_download",
            ),
            *super().get_urls(),
        ]

    @admin.display(description="Conteúdo original")
    def download_link(self, obj: DocumentVersion | None) -> str:
        if obj is None or not obj.pk:
            return "—"
        url = reverse("admin:documents_documentversion_download", args=(obj.pk,))
        return format_html('<a href="{}">Baixar {}</a>', url, obj.original_filename)

    def download_view(self, request: HttpRequest, object_id) -> FileResponse:
        version = self.get_object(request, object_id)
        if version is None:
            raise Http404
        if not self.has_view_or_change_permission(request, version):
            raise PermissionDenied
        source = version.original_file.storage.open(version.original_file.name, "rb")
        return FileResponse(source, as_attachment=True, filename=version.original_filename)

    def review_view(self, request: HttpRequest, object_id) -> HttpResponse:
        version = self.get_object(request, object_id)
        if version is None:
            raise Http404
        if not self.has_view_or_change_permission(request, version):
            raise PermissionDenied
        dashboard = get_corpus_dashboard()
        corpus_state = next(
            (item for item in dashboard.documents if item.document.pk == version.document_id),
            None,
        )
        latest_publication = (
            version.publication_indices.filter(activation_requested=True)
            .order_by("-created_at")
            .first()
        )
        pages = Paginator(version.pages.all(), 5).get_page(request.GET.get("page"))
        return TemplateResponse(
            request,
            "admin/documents/documentversion/review.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "title": f"Revisar {version.document.title} — v{version.version_number}",
                "version": version,
                "pages": pages,
                "corpus_state": corpus_state,
                "publication": latest_publication,
                "can_publish": (
                    request.user.has_perm("documents.publish_document")
                    and version.status
                    in {
                        DocumentVersionStatus.EXTRACTED,
                        DocumentVersionStatus.APPROVED,
                        DocumentVersionStatus.ACTIVE,
                    }
                    and version.useful_page_count > 0
                ),
                "can_change_effective_period": request.user.has_perm("documents.publish_document"),
                "can_retry_extraction": (
                    self.has_change_permission(request, version)
                    and version.status == DocumentVersionStatus.FAILED
                ),
                "can_retry_publication": (
                    request.user.has_perm("documents.publish_document")
                    and latest_publication is not None
                    and latest_publication.status == IndexStatus.FAILED
                ),
                "guided_sidebar": _guided_document_sidebar(
                    request,
                    current="review",
                    version=version,
                ),
            },
        )

    def effective_period_view(self, request: HttpRequest, object_id) -> HttpResponse:
        if not request.user.has_perm("documents.publish_document"):
            raise PermissionDenied
        version = self.get_object(request, object_id)
        if version is None:
            raise Http404
        if not self.has_view_or_change_permission(request, version):
            raise PermissionDenied

        initial = {
            "effective_date": version.effective_date,
            "effective_until": version.effective_until,
        }
        form = EffectivePeriodUpdateForm(request.POST or None, initial=initial)
        is_published = EmbeddingIndex.objects.filter(
            status=IndexStatus.ACTIVE,
            is_active=True,
            document_versions=version,
        ).exists()
        requires_republication = version.embedding_indices.exists()
        if request.method == "POST" and form.is_valid():
            changed = (
                form.cleaned_data["effective_date"] != version.effective_date
                or form.cleaned_data["effective_until"] != version.effective_until
            )
            try:
                with transaction.atomic():
                    revised = revise_effective_period(
                        str(version.pk),
                        effective_date=form.cleaned_data["effective_date"],
                        effective_until=form.cleaned_data["effective_until"],
                        actor=request.user,
                    )
                    publication = None
                    if revised.pk != version.pk:
                        publication = queue_corpus_publication(
                            str(revised.pk),
                            actor=request.user,
                        )
            except (DocumentStateError, IndexStateError) as exc:
                form.add_error(None, str(exc))
            else:
                if not changed:
                    self.message_user(
                        request,
                        "A vigência informada já estava salva.",
                        messages.INFO,
                    )
                elif publication is not None:
                    self.message_user(
                        request,
                        "Vigência salva sem novo upload. A republicação foi colocada "
                        "na fila; a versão atual continua respondendo até a conclusão.",
                        messages.SUCCESS,
                    )
                else:
                    self.message_user(
                        request,
                        "Vigência atualizada sem novo upload. Publique a versão quando "
                        "ela estiver pronta para entrar no assistente.",
                        messages.SUCCESS,
                    )
                return redirect(
                    reverse(
                        "admin:documents_documentversion_review",
                        args=(revised.pk,),
                    )
                )

        return TemplateResponse(
            request,
            "admin/documents/documentversion/effective_period.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "title": f"Alterar vigência — {version.document.title}",
                "version": version,
                "form": form,
                "is_published": is_published,
                "requires_republication": requires_republication,
                "guided_sidebar": _guided_document_sidebar(
                    request,
                    current="effective_period",
                    version=version,
                ),
            },
        )

    def publish_view(self, request: HttpRequest, object_id) -> HttpResponse:
        if not request.user.has_perm("documents.publish_document"):
            raise PermissionDenied
        version = self.get_object(request, object_id)
        if version is None:
            raise Http404
        try:
            preview = preview_corpus_snapshot(version)
            if request.method == "POST":
                if request.POST.get("fingerprint") != preview.fingerprint:
                    self.message_user(
                        request,
                        "O corpus mudou desde a confirmação. Revise o instantâneo novamente.",
                        messages.ERROR,
                    )
                else:
                    index = queue_corpus_publication(str(version.pk), actor=request.user)
                    self.message_user(
                        request,
                        f"Publicação {index.pk} colocada na fila. O índice atual permanece ativo.",
                        messages.SUCCESS,
                    )
                    return redirect(
                        reverse(
                            "admin:documents_documentversion_review",
                            args=(version.pk,),
                        )
                    )
        except IndexStateError as exc:
            self.message_user(request, str(exc), messages.ERROR)
            return redirect(reverse("admin:documents_documentversion_review", args=(version.pk,)))
        return TemplateResponse(
            request,
            "admin/documents/documentversion/publish.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "title": "Confirmar publicação no assistente",
                "version": version,
                "preview": preview,
                "guided_sidebar": _guided_document_sidebar(
                    request,
                    current="publish",
                    version=version,
                ),
            },
        )

    def retry_extraction_view(self, request: HttpRequest, object_id) -> HttpResponse:
        if request.method != "POST":
            return HttpResponseNotAllowed(("POST",))
        version = self.get_object(request, object_id)
        if version is None:
            raise Http404
        if not self.has_change_permission(request, version):
            raise PermissionDenied
        try:
            reset_failed_extraction(str(version.pk), actor=request.user)
        except DocumentStateError as exc:
            self.message_user(request, str(exc), messages.ERROR)
        else:
            self.message_user(request, "Nova extração colocada na fila.", messages.SUCCESS)
        return redirect(reverse("admin:documents_documentversion_review", args=(version.pk,)))

    def retry_publication_view(self, request: HttpRequest, object_id) -> HttpResponse:
        if request.method != "POST":
            return HttpResponseNotAllowed(("POST",))
        if not request.user.has_perm("documents.publish_document"):
            raise PermissionDenied
        version = self.get_object(request, object_id)
        if version is None:
            raise Http404
        publication = (
            version.publication_indices.filter(
                activation_requested=True,
                status=IndexStatus.FAILED,
            )
            .order_by("-created_at")
            .first()
        )
        if publication is None:
            self.message_user(request, "Não há publicação com falha para repetir.", messages.ERROR)
        else:
            try:
                reset_failed_index(str(publication.pk), actor=request.user)
            except IndexStateError as exc:
                self.message_user(request, str(exc), messages.ERROR)
            else:
                self.message_user(request, "Publicação recolocada na fila.", messages.SUCCESS)
        return redirect(reverse("admin:documents_documentversion_review", args=(version.pk,)))

    @admin.action(description="Aprovar versões extraídas")
    def approve_selected(self, request: HttpRequest, queryset):  # type: ignore[no-untyped-def]
        if not request.user.has_perm("documents.publish_document"):
            raise PermissionDenied
        self._apply(request, queryset, approve_version, DocumentVersionStatus.EXTRACTED)

    @admin.action(description="Ativar versões aprovadas")
    def activate_selected(self, request: HttpRequest, queryset):  # type: ignore[no-untyped-def]
        if not request.user.has_perm("documents.publish_document"):
            raise PermissionDenied
        self._apply(request, queryset, activate_version, DocumentVersionStatus.APPROVED)

    @admin.action(description="Tentar novamente extrações com falha")
    def retry_selected(self, request: HttpRequest, queryset):  # type: ignore[no-untyped-def]
        self._apply(request, queryset, reset_failed_extraction, DocumentVersionStatus.FAILED)

    def _apply(self, request, queryset, operation, expected):  # type: ignore[no-untyped-def]
        selected = list(queryset.filter(status=expected).values_list("pk", flat=True))
        skipped = queryset.exclude(status=expected).count()
        completed = 0
        for version_id in selected:
            try:
                operation(str(version_id), actor=request.user)
                completed += 1
            except DocumentStateError as exc:
                self.message_user(request, str(exc), messages.ERROR)
        if completed:
            self.message_user(request, f"{completed} operação(ões) concluída(s).", messages.SUCCESS)
        if skipped:
            self.message_user(
                request,
                f"{skipped} item(ns) ignorado(s) pelo estado atual.",
                messages.WARNING,
            )


@admin.register(DocumentPage)
class DocumentPageAdmin(ReadOnlyChangeFormMixin, admin.ModelAdmin):
    list_display = ("version", "page_number", "useful", "diagnostic", "character_count")
    list_filter = ("useful", "diagnostic")
    search_fields = ("version__document__title", "text")
    readonly_fields = tuple(field.name for field in DocumentPage._meta.fields)

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False


@admin.register(DocumentStatusEvent)
class DocumentStatusEventAdmin(ReadOnlyChangeFormMixin, admin.ModelAdmin):
    list_display = ("version", "from_status", "to_status", "actor_label", "created_at")
    list_filter = ("to_status", "actor_label")
    search_fields = ("version__document__title", "actor_label")
    readonly_fields = tuple(field.name for field in DocumentStatusEvent._meta.fields)

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_change_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return request.user.has_perm("documents.view_documentstatusevent")

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False
