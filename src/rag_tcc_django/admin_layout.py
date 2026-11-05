"""Agrupamento visual dos registros, sem alterar campos ou permissões."""

from __future__ import annotations


class TechnicalDetailsMixin:
    overview_fields: tuple[str, ...] = ()

    def get_fieldsets(self, request, obj=None):  # type: ignore[no-untyped-def]
        if self.admin_site.is_guided(request):
            return super().get_fieldsets(request, obj)
        fields = super().get_fields(request, obj)
        overview = [name for name in self.overview_fields if name in fields]
        technical = [name for name in fields if name not in overview]
        sections = [(None, {"fields": overview})]
        if technical:
            sections.append(("Detalhes técnicos", {"fields": technical, "classes": ("collapse",)}))
        return sections
