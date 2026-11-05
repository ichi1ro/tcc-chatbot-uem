"""Provisionamento idempotente de perfis após a criação das permissões pelo Django."""

from __future__ import annotations

from django.contrib.auth.models import Group, Permission

ROLE_PERMISSIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "Curadores": (
        ("documents", "add_document"),
        ("documents", "change_document"),
        ("documents", "view_document"),
        ("documents", "change_documentversion"),
        ("documents", "view_documentversion"),
        ("documents", "view_documentpage"),
        ("documents", "view_documentstatusevent"),
        ("documents", "publish_document"),
        ("rag", "add_embeddingindex"),
        ("rag", "change_embeddingindex"),
        ("rag", "view_embeddingindex"),
        ("rag", "activate_index"),
        ("rag", "view_parentchunk"),
        ("rag", "view_childchunk"),
        ("rag", "view_queryrun"),
        ("rag", "test_rag"),
    ),
    "Secretaria": (
        ("rag_channels", "view_conversation"),
        ("rag_channels", "change_conversation"),
        ("rag_channels", "manage_handoff"),
        ("rag_channels", "view_message"),
        ("rag_channels", "view_webhookevent"),
        ("rag_channels", "view_outbounddelivery"),
        ("rag", "view_queryrun"),
        ("evaluation", "view_evaluationresult"),
        ("evaluation", "add_humanevaluation"),
        ("evaluation", "change_humanevaluation"),
        ("evaluation", "view_humanevaluation"),
    ),
    "Operadores": (
        ("logs", "view_runtimelog"),
        ("documents", "view_document"),
        ("documents", "view_documentversion"),
        ("documents", "view_documentpage"),
        ("documents", "view_documentstatusevent"),
        ("rag", "add_embeddingindex"),
        ("rag", "change_embeddingindex"),
        ("rag", "view_embeddingindex"),
        ("rag", "activate_index"),
        ("rag", "view_parentchunk"),
        ("rag", "view_childchunk"),
        ("rag", "view_queryrun"),
        ("rag", "test_rag"),
        ("rag_channels", "view_conversation"),
        ("rag_channels", "change_conversation"),
        ("rag_channels", "manage_handoff"),
        ("rag_channels", "view_message"),
        ("rag_channels", "change_webhookevent"),
        ("rag_channels", "view_webhookevent"),
        ("rag_channels", "change_outbounddelivery"),
        ("rag_channels", "view_outbounddelivery"),
        ("evaluation", "add_goldquestion"),
        ("evaluation", "change_goldquestion"),
        ("evaluation", "view_goldquestion"),
        ("evaluation", "change_evaluationrun"),
        ("evaluation", "view_evaluationrun"),
        ("evaluation", "run_evaluation"),
        ("evaluation", "view_evaluationresult"),
        ("evaluation", "add_humanevaluation"),
        ("evaluation", "change_humanevaluation"),
        ("evaluation", "view_humanevaluation"),
    ),
}


def ensure_role_groups(sender=None, **kwargs):  # type: ignore[no-untyped-def]
    if sender is not None and sender.label != "evaluation":
        return
    for role, permission_keys in ROLE_PERMISSIONS.items():
        group, _ = Group.objects.get_or_create(name=role)
        permissions = []
        for app_label, codename in permission_keys:
            permission = Permission.objects.filter(
                content_type__app_label=app_label,
                codename=codename,
            ).first()
            if permission is not None:
                permissions.append(permission)
        group.permissions.set(permissions)
