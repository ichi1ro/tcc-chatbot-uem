"""Telas de detalhe sem gravação para registros escritos pelos serviços e tarefas."""

from __future__ import annotations

from django.contrib import messages
from django.shortcuts import redirect


class ReadOnlyChangeFormMixin:
    """Remove os botões de salvar e recusa o envio do formulário de detalhe.

    Mesmo sem campos editáveis, o admin regrava o objeto inteiro ao salvar. Se a
    página foi aberta antes de uma tarefa terminar, isso sobrescreve o que a tarefa
    gravou (por exemplo, um índice volta a "Construindo" com as contagens zeradas).
    Ações da lista e telas próprias continuam disponíveis.
    """

    def change_view(self, request, object_id, form_url="", extra_context=None):  # type: ignore[no-untyped-def]
        if request.method == "POST":
            self.message_user(
                request,
                "Este registro é somente para consulta e não foi alterado.",
                messages.WARNING,
            )
            return redirect(request.path)
        extra_context = {
            **(extra_context or {}),
            "show_save": False,
            "show_save_and_continue": False,
            "show_save_and_add_another": False,
        }
        return super().change_view(request, object_id, form_url, extra_context)  # type: ignore[misc]
