"""Formulários específicos para a administração guiada do corpus."""

from __future__ import annotations

import hashlib
from pathlib import Path

from django import forms
from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.utils.text import slugify

from rag_tcc_django.documents.models import Document, DocumentVersion
from rag_tcc_django.documents.pdf import PdfValidationError, inspect_pdf
from rag_tcc_django.taxonomy import (
    CENTER_CHOICES,
    COURSE_CHOICES,
    INSTITUTIONAL_SCOPE_CHOICES,
    INSTITUTIONAL_SCOPE_PROGRAM,
    PROGRAM_CHOICES,
    resolve_institutional_scope,
)


class DocumentSourceSubmissionMixin:
    cleaned_data: dict[str, object]

    def clean_pdf(self) -> UploadedFile | None:
        uploaded = self.cleaned_data.get("pdf")
        if uploaded is None:
            return None
        assert isinstance(uploaded, UploadedFile)
        filename = Path(uploaded.name).name
        if Path(filename).suffix.lower() != ".pdf":
            raise forms.ValidationError("Envie um arquivo com extensão .pdf.")
        max_bytes = settings.MAX_PDF_MEGABYTES * 1024 * 1024
        if uploaded.size < 1:
            raise forms.ValidationError("O arquivo está vazio.")
        if uploaded.size > max_bytes:
            raise forms.ValidationError(
                f"O PDF excede o limite de {settings.MAX_PDF_MEGABYTES} MB."
            )
        content = uploaded.read()
        uploaded.seek(0)
        try:
            inspect_pdf(content, max_pages=settings.MAX_PDF_PAGES)
        except PdfValidationError as exc:
            raise forms.ValidationError(str(exc)) from exc
        self.cleaned_data["source_checksum_sha256"] = hashlib.sha256(content).hexdigest()
        return uploaded

    def clean(self) -> dict[str, object]:
        cleaned = super().clean()  # type: ignore[misc]
        uploaded = cleaned.get("pdf")
        if uploaded is None and "pdf" not in self.errors:
            self.add_error("pdf", "Selecione o arquivo PDF que deseja enviar.")
        if uploaded is not None and "pdf" not in self.errors:
            cleaned["uploaded_file"] = uploaded

        checksum = cleaned.pop("source_checksum_sha256", None)
        if checksum and "pdf" not in self.errors:
            if DocumentVersion.objects.filter(checksum_sha256=checksum).exists():
                self.add_error("pdf", "Este conteúdo já foi enviado ao corpus.")
                cleaned.pop("uploaded_file", None)
            else:
                cleaned["checksum_sha256"] = checksum
        return cleaned


class DocumentSubmissionForm(DocumentSourceSubmissionMixin, forms.Form):
    title = forms.CharField(label="Título", max_length=300)
    institutional_scope = forms.ChoiceField(
        label="Aplicabilidade institucional",
        choices=INSTITUTIONAL_SCOPE_CHOICES,
        initial=INSTITUTIONAL_SCOPE_PROGRAM,
        help_text="Informe se a regra vale para toda a UEM, para um centro ou para um programa.",
    )
    center = forms.ChoiceField(
        label="Centro de ensino",
        choices=CENTER_CHOICES,
        initial="CTC",
        required=False,
    )
    program = forms.ChoiceField(label="Programa", choices=PROGRAM_CHOICES, required=False)
    course = forms.ChoiceField(
        label="Curso aplicável",
        choices=COURSE_CHOICES,
        required=False,
    )
    official_url = forms.URLField(
        label="URL oficial",
        help_text=(
            "Endereço público do documento no site da UEM. Ele aparece como link nas "
            "respostas do assistente para que o discente confira a fonte."
        ),
    )

    def clean_official_url(self) -> str:
        url = str(self.cleaned_data.get("official_url") or "").strip()
        if url and not url.lower().startswith(("http://", "https://")):
            raise forms.ValidationError("Informe um endereço começando com http:// ou https://.")
        return url
    publication_date = forms.DateField(
        label="Data de publicação oficial",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=(
            "Data em que o documento foi oficialmente publicado. "
            "Este campo é informativo e não define quando o bot pode usar o conteúdo."
        ),
    )
    effective_date = forms.DateField(
        label="Início da vigência para o bot",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=(
            "A partir desta data o documento pode ser recuperado nas respostas. "
            "Se ela estiver no futuro, o conteúdo poderá ser publicado no índice, "
            "mas o bot aguardará essa data para usá-lo."
        ),
    )
    effective_until = forms.DateField(
        label="Fim da vigência para o bot",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=(
            "Depois desta data o bot deixa de recuperar o documento. "
            "Deixe em branco quando não houver término de vigência."
        ),
    )
    pdf = forms.FileField(
        label="Arquivo PDF",
        required=False,
        help_text=f"Tamanho máximo: {settings.MAX_PDF_MEGABYTES} MB.",
    )

    def clean(self) -> dict[str, object]:
        cleaned = super().clean()
        slug = (slugify(cleaned.get("title", "")) or "documento")[:180]
        cleaned["slug"] = slug
        cleaned["description"] = ""
        cleaned["authority"] = Document._meta.get_field("authority").get_default()
        if slug and Document.objects.filter(slug=slug).exists():
            self.add_error(
                "title",
                "Já existe um documento com o identificador gerado para este título. "
                "Use 'Enviar nova versão' no documento existente.",
            )
        if not any(field in self.errors for field in ("institutional_scope", "center", "program")):
            try:
                scope, center, program = resolve_institutional_scope(
                    cleaned.get("institutional_scope"),
                    cleaned.get("center"),
                    cleaned.get("program"),
                )
            except ValueError as exc:
                self.add_error(None, str(exc))
            else:
                cleaned["institutional_scope"] = scope
                cleaned["center"] = center
                cleaned["program"] = program
        _validate_effective_period(self, cleaned)
        return cleaned


class DocumentVersionSubmissionForm(DocumentSourceSubmissionMixin, forms.Form):
    effective_date = forms.DateField(
        label="Início da vigência para o bot",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=(
            "A partir desta data a nova versão pode ser recuperada nas respostas. "
            "Uma data futura mantém a versão indisponível para o bot até esse dia."
        ),
    )
    effective_until = forms.DateField(
        label="Fim da vigência para o bot",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=(
            "Depois desta data o bot deixa de recuperar esta versão. "
            "Deixe em branco quando não houver término de vigência."
        ),
    )
    pdf = forms.FileField(
        label="Arquivo PDF",
        required=False,
        help_text=f"Tamanho máximo: {settings.MAX_PDF_MEGABYTES} MB.",
    )

    def clean(self) -> dict[str, object]:
        cleaned = super().clean()
        _validate_effective_period(self, cleaned)
        return cleaned


class EffectivePeriodUpdateForm(forms.Form):
    effective_date = forms.DateField(
        label="Início da vigência para o bot",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=(
            "Primeiro dia em que esta versão pode aparecer nas respostas. "
            "Deixe em branco se ela já estiver vigente e não houver uma data oficial."
        ),
    )
    effective_until = forms.DateField(
        label="Fim da vigência para o bot",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=(
            "Depois desta data o bot deixa de recuperar a versão. "
            "Deixe em branco quando não houver término."
        ),
    )

    def clean(self) -> dict[str, object]:
        cleaned = super().clean()
        _validate_effective_period(self, cleaned)
        return cleaned


def _validate_effective_period(
    form: forms.Form,
    cleaned: dict[str, object],
) -> None:
    start = cleaned.get("effective_date")
    end = cleaned.get("effective_until")
    if start is not None and end is not None and end < start:  # type: ignore[operator]
        form.add_error("effective_until", "O fim da vigência não pode anteceder o início.")
