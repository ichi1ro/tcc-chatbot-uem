"""Apaga as versões em texto simples antes da remoção do campo `source_type`.

As versões em texto simples são apagadas junto com páginas, eventos, fragmentos
dos índices e arquivos originais. Documentos que ficarem sem versões também são
removidos. Se alguma dessas versões estava no índice ativo, a impressão digital
dele deixa de corresponder às versões ativas e é preciso construir um novo
índice pelo painel.
"""

from django.db import migrations


def delete_plain_text_versions(apps, schema_editor):
    DocumentVersion = apps.get_model("documents", "DocumentVersion")
    DocumentStatusEvent = apps.get_model("documents", "DocumentStatusEvent")
    Document = apps.get_model("documents", "Document")
    ParentChunk = apps.get_model("rag", "ParentChunk")
    EmbeddingIndex = apps.get_model("rag", "EmbeddingIndex")

    versions = DocumentVersion.objects.filter(source_type="plain_text")
    version_ids = list(versions.values_list("pk", flat=True))
    if not version_ids:
        return
    document_ids = set(versions.values_list("document_id", flat=True))
    file_names = [name for name in versions.values_list("original_file", flat=True) if name]

    # Os children são removidos em cascata com os parents.
    ParentChunk.objects.filter(document_version_id__in=version_ids).delete()
    EmbeddingIndex.document_versions.through.objects.filter(
        documentversion_id__in=version_ids
    ).delete()
    EmbeddingIndex.objects.filter(publication_target_id__in=version_ids).update(
        publication_target=None
    )
    DocumentStatusEvent.objects.filter(version_id__in=version_ids).delete()
    DocumentVersion.objects.filter(pk__in=version_ids).update(content_source=None)
    DocumentVersion.objects.filter(pk__in=version_ids).delete()
    Document.objects.filter(pk__in=document_ids, versions__isnull=True).delete()

    storage = DocumentVersion._meta.get_field("original_file").storage
    for name in file_names:
        try:
            storage.delete(name)
        except OSError:
            pass


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0008_alter_document_program"),
        ("rag", "0007_queryrun_related_sources"),
    ]

    operations = [
        migrations.RunPython(delete_plain_text_versions, migrations.RunPython.noop),
    ]
