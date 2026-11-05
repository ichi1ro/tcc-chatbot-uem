from __future__ import annotations

from django.conf import settings
from django.contrib import admin

CUSTOM_ADMIN_APPS = {"documents", "rag", "rag_channels", "evaluation"}


def test_project_interface_uses_only_brazilian_portuguese_locale() -> None:
    assert settings.LANGUAGE_CODE == "pt-br"
    assert settings.LANGUAGES == (("pt-br", "Português do Brasil"),)


def test_every_custom_admin_field_has_an_explicit_portuguese_label() -> None:
    failures: list[str] = []
    for model in admin.site._registry:
        if model._meta.app_label not in CUSTOM_ADMIN_APPS:
            continue
        automatic_model_name = model._meta.model_name.replace("_", " ")
        if str(model._meta.verbose_name) == automatic_model_name:
            failures.append(f"{model._meta.label}: nome do modelo automático")
        for field in (*model._meta.fields, *model._meta.many_to_many):
            _, _, _, kwargs = field.deconstruct()
            if "verbose_name" not in kwargs:
                failures.append(f"{model._meta.label}.{field.name}: sem verbose_name")
    assert not failures, "Rótulos sem tradução explícita:\n" + "\n".join(failures)
