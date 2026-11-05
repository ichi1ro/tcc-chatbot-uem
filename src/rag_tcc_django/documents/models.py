"""Registros de extração e ciclo de vida de documentos controlados pelo Django."""

from __future__ import annotations

import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from rag_tcc_django.taxonomy import (
    CENTER_CHOICES,
    COURSE_CHOICES,
    INSTITUTIONAL_SCOPE_CENTER,
    INSTITUTIONAL_SCOPE_CHOICES,
    PROGRAM_CHOICES,
    resolve_institutional_scope,
)


def document_upload_path(instance: DocumentVersion, filename: str) -> str:
    suffix = Path(filename).suffix.lower() or ".pdf"
    return f"documents/{instance.document_id}/{instance.id}{suffix}"


class UUIDTimestampModel(models.Model):
    id = models.UUIDField(
        "identificador",
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    created_at = models.DateTimeField("criado em", auto_now_add=True)
    updated_at = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        abstract = True


class Document(UUIDTimestampModel):
    title = models.CharField("título", max_length=300)
    slug = models.SlugField("identificador de URL", max_length=180, unique=True)
    description = models.TextField("descrição", blank=True)
    authority = models.CharField("órgão responsável", max_length=200, default="CTC/UEM")
    official_url = models.URLField("URL oficial")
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
    program = models.CharField(
        "programa",
        max_length=20,
        choices=PROGRAM_CHOICES,
        blank=True,
    )
    course = models.CharField("curso", max_length=20, choices=COURSE_CHOICES, blank=True)
    publication_date = models.DateField("data de publicação oficial", blank=True, null=True)
    is_enabled = models.BooleanField("habilitado", default=True)

    class Meta:
        ordering = ("title",)
        verbose_name = "documento"
        verbose_name_plural = "documentos"
        permissions = (("publish_document", "Pode aprovar e publicar documentos"),)
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(institutional_scope="university", center="", program="")
                    | (Q(institutional_scope="center", program="") & ~Q(center=""))
                    | (Q(institutional_scope="program") & ~Q(center="") & ~Q(program=""))
                ),
                name="documents_valid_institutional_scope",
            )
        ]

    def __str__(self) -> str:
        return self.title

    def clean(self) -> None:
        super().clean()
        try:
            scope, center, program = resolve_institutional_scope(
                self.institutional_scope,
                self.center,
                self.program,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        self.institutional_scope = scope
        self.center = center
        self.program = program

    @property
    def active_version(self) -> DocumentVersion | None:
        return self.versions.filter(is_active=True).first()


class DocumentVersionStatus(models.TextChoices):
    PENDING = "pending", "Pendente"
    EXTRACTING = "extracting", "Extraindo"
    EXTRACTED = "extracted", "Extraído"
    APPROVED = "approved", "Aprovado"
    ACTIVE = "active", "Ativo"
    RETIRED = "retired", "Desativado"
    FAILED = "failed", "Falhou"


class PageDiagnostic(models.TextChoices):
    EMPTY_TEXT = "empty_text", "Sem texto"
    INCONSISTENT_TEXT = "inconsistent_text", "Texto inconsistente"
    USEFUL_TEXT = "useful_text", "Texto útil"
    INSUFFICIENT_TEXT = "insufficient_text", "Texto insuficiente"


class DocumentVersion(UUIDTimestampModel):
    document = models.ForeignKey(
        Document,
        verbose_name="documento",
        on_delete=models.PROTECT,
        related_name="versions",
    )
    version_number = models.PositiveIntegerField(
        "número da versão",
        validators=[MinValueValidator(1)],
    )
    original_file = models.FileField(
        "arquivo original",
        upload_to=document_upload_path,
        max_length=500,
    )
    original_filename = models.CharField("nome do arquivo original", max_length=255)
    checksum_sha256 = models.CharField(
        "hash SHA-256",
        max_length=64,
        validators=[RegexValidator(r"^[0-9a-f]{64}$", "Checksum SHA-256 inválido.")],
    )
    content_source = models.ForeignKey(
        "self",
        verbose_name="versão de origem do conteúdo",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        related_name="effective_period_revisions",
    )
    file_size = models.PositiveBigIntegerField("tamanho do arquivo em bytes")
    effective_date = models.DateField("início da vigência", blank=True, null=True)
    effective_until = models.DateField("fim da vigência", blank=True, null=True)
    status = models.CharField(
        "situação",
        max_length=20,
        choices=DocumentVersionStatus.choices,
        default=DocumentVersionStatus.PENDING,
    )
    is_active = models.BooleanField("versão ativa", default=False)
    page_count = models.PositiveIntegerField("total de páginas", default=0)
    useful_page_count = models.PositiveIntegerField("páginas úteis", default=0)
    extraction_error = models.CharField("erro da extração", max_length=300, blank=True)
    extraction_started_at = models.DateTimeField("início da extração", blank=True, null=True)
    extraction_finished_at = models.DateTimeField(
        "término da extração",
        blank=True,
        null=True,
    )
    approved_at = models.DateTimeField("aprovado em", blank=True, null=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="aprovado por",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        related_name="approved_document_versions",
    )
    activated_at = models.DateTimeField("ativado em", blank=True, null=True)

    class Meta:
        ordering = ("document__title", "-version_number")
        verbose_name = "versão documental"
        verbose_name_plural = "versões documentais"
        constraints = [
            models.UniqueConstraint(
                fields=("document", "version_number"),
                name="documents_unique_version_number",
            ),
            models.UniqueConstraint(
                fields=("checksum_sha256",),
                condition=Q(content_source__isnull=True),
                name="documents_unique_uploaded_checksum",
            ),
            models.UniqueConstraint(
                fields=("document",),
                condition=Q(is_active=True),
                name="documents_one_active_version",
            ),
            models.CheckConstraint(
                condition=Q(page_count__gte=0) & Q(useful_page_count__gte=0),
                name="documents_nonnegative_page_counts",
            ),
            models.CheckConstraint(
                condition=Q(useful_page_count__lte=models.F("page_count")),
                name="documents_useful_not_above_total",
            ),
            models.CheckConstraint(
                condition=(
                    Q(effective_date__isnull=True)
                    | Q(effective_until__isnull=True)
                    | Q(effective_until__gte=models.F("effective_date"))
                ),
                name="documents_valid_effective_period",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.document} — v{self.version_number}"

    @property
    def starts_in_future(self) -> bool:
        return bool(self.effective_date is not None and self.effective_date > timezone.localdate())

    @property
    def is_past_effective_period(self) -> bool:
        return bool(
            self.effective_until is not None and self.effective_until < timezone.localdate()
        )

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if (
            self.effective_date is not None
            and self.effective_until is not None
            and self.effective_until < self.effective_date
        ):
            errors["effective_until"] = "O fim da vigência não pode anteceder o início."
        if self.content_source_id is not None:
            source = self.content_source
            if self.pk is not None and source.pk == self.pk:
                errors["content_source"] = "Uma versão não pode reutilizar a si mesma."
            elif source.document_id != self.document_id:
                errors["content_source"] = "A revisão deve reutilizar conteúdo do mesmo documento."
            elif source.checksum_sha256 != self.checksum_sha256:
                errors["checksum_sha256"] = (
                    "A revisão de vigência deve preservar o checksum do conteúdo."
                )
        if errors:
            raise ValidationError(errors)


class DocumentPage(UUIDTimestampModel):
    version = models.ForeignKey(
        DocumentVersion,
        verbose_name="versão documental",
        on_delete=models.CASCADE,
        related_name="pages",
    )
    page_number = models.PositiveIntegerField(
        "número da página",
        validators=[MinValueValidator(1)],
    )
    text = models.TextField("texto extraído")
    character_count = models.PositiveIntegerField("quantidade de caracteres", default=0)
    word_count = models.PositiveIntegerField("quantidade de palavras", default=0)
    useful = models.BooleanField("conteúdo útil", default=False)
    diagnostic = models.CharField(
        "diagnóstico",
        max_length=40,
        choices=PageDiagnostic.choices,
    )

    class Meta:
        ordering = ("version", "page_number")
        constraints = [
            models.UniqueConstraint(
                fields=("version", "page_number"),
                name="documents_unique_page_number",
            )
        ]
        verbose_name = "página extraída"
        verbose_name_plural = "páginas extraídas"

    def __str__(self) -> str:
        return f"{self.version} — p. {self.page_number}"


class DocumentStatusEvent(models.Model):
    id = models.UUIDField(
        "identificador",
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    version = models.ForeignKey(
        DocumentVersion,
        verbose_name="versão documental",
        on_delete=models.PROTECT,
        related_name="status_events",
    )
    from_status = models.CharField(
        "situação anterior",
        max_length=20,
        choices=(("", "Novo"), *DocumentVersionStatus.choices),
        blank=True,
    )
    to_status = models.CharField(
        "nova situação",
        max_length=20,
        choices=DocumentVersionStatus.choices,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuário responsável",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        related_name="document_status_events",
    )
    actor_label = models.CharField("identificação do responsável", max_length=150)
    details = models.JSONField("detalhes", default=dict, blank=True)
    created_at = models.DateTimeField("registrado em", auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "evento documental"
        verbose_name_plural = "eventos documentais"

    def __str__(self) -> str:
        return f"{self.version}: {self.get_from_status_display()} → {self.get_to_status_display()}"
