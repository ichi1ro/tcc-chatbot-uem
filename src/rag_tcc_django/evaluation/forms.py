from typing import ClassVar

from django import forms
from django.db.models import Q

from rag_tcc_django.documents.models import Document
from rag_tcc_django.evaluation.documents import available_documents
from rag_tcc_django.evaluation.models import ExpectedDecision, GoldQuestion


class GoldQuestionForm(forms.ModelForm):
    class Meta:
        model = GoldQuestion
        exclude = ("category", "respondable", "expected_source_ids")
        help_texts: ClassVar = {
            "expected_documents": (
                "Busque pelo nome e selecione os documentos que contêm a resposta. "
                "Deixe vazio se o corpus não deve responder a esta pergunta."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        available_ids = set(available_documents().values_list("pk", flat=True))
        selected = self.instance.expected_documents.all() if not self.instance._state.adding else []
        field = self.fields["expected_documents"]
        # A alteração do corpus não deve apagar um gabarito ao editar a pergunta.
        field.queryset = Document.objects.filter(
            Q(pk__in=available_ids) | Q(pk__in=[document.pk for document in selected]),
        ).order_by("title", "pk")
        field.label_from_instance = lambda document: (
            document.title + ("" if document.pk in available_ids else " (fora do corpus atual)")
        )

    def clean(self):
        data = super().clean()
        if "expected_documents" in data:
            decision = data.get("expected_decision")
            documents = data["expected_documents"]
            if decision == ExpectedDecision.ANSWER and not documents:
                self.add_error(
                    "expected_documents",
                    "Selecione os documentos que fundamentam a resposta esperada.",
                )
            self.instance.respondable = (
                decision == ExpectedDecision.ANSWER if decision else bool(documents)
            )
            self.instance.expected_source_ids = []
        return data
