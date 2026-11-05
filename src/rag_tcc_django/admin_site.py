"""AdminSite do projeto com página inicial guiada para curadores."""

from __future__ import annotations

from django.contrib.admin import AdminSite
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.http import url_has_allowed_host_and_scheme

ADMIN_MODE_SESSION_KEY = "rag_tcc_admin_mode"


class GuidedAdminSite(AdminSite):
    site_header = "RAG CTC/UEM — Administração"
    site_title = "RAG CTC/UEM"
    index_title = "Corpus, atendimento e avaliação"
    index_template = "admin/advanced_index.html"

    def advanced_areas(self, request: HttpRequest) -> list[dict[str, object]]:
        # Build from Django's permission-filtered list; labels and URLs stay canonical.
        apps = self._organized_apps(request)
        order = ("documents", "rag", "rag_channels", "evaluation", "logs", "auth")
        secondary = {
            "DocumentPage",
            "DocumentStatusEvent",
            "ParentChunk",
            "ChildChunk",
            "WebhookEvent",
            "OutboundDelivery",
            "GoldQuestion",
        }
        match = request.resolver_match
        current_model = match.url_name if match else ""
        areas = []
        for app in apps:
            primary, additional = [], []
            for model in app["models"]:
                model = {
                    **model,
                    "current": bool(
                        current_model
                        and (
                            current_model == model.get("url_name")
                            or current_model.startswith(
                                model.get(
                                    "url_prefix",
                                    f"{app['app_label']}_{model['object_name'].lower()}_",
                                )
                            )
                        )
                    ),
                }
                (additional if model["object_name"] in secondary else primary).append(model)
            areas.append(
                {
                    **app,
                    "primary_models": primary,
                    "additional_models": additional,
                    "current": any(model["current"] for model in [*primary, *additional])
                    or bool(match and match.kwargs.get("app_label") == app["app_label"]),
                    "additional_current": any(model["current"] for model in additional),
                }
            )
        return sorted(
            areas,
            key=lambda app: (
                order.index(app["app_label"]) if app["app_label"] in order else len(order),
                str(app["name"]),
            ),
        )

    def _organized_apps(self, request):
        from rag_tcc_django.logs.feed import available_sources

        apps = super().get_app_list(request)
        sources = available_sources(request.user)
        if not sources:
            return apps
        log_models = []
        remaining = []
        for app in apps:
            models = []
            for model in app["models"]:
                if app["app_label"] in {"logs", "admin"} or model["object_name"] in {
                    "DocumentStatusEvent",
                    "WebhookEvent",
                    "OutboundDelivery",
                }:
                    log_models.append(
                        {
                            **model,
                            "url_prefix": f"{app['app_label']}_{model['object_name'].lower()}_",
                        }
                    )
                else:
                    models.append(model)
            if models:
                remaining.append({**app, "models": models})
        log_models.insert(
            0,
            {
                "name": "Todos os logs",
                "object_name": "LogFeed",
                "perms": {"view": True},
                "admin_url": reverse(f"{self.name}:logs_feed"),
                "add_url": None,
                "view_only": True,
                "url_name": "logs_feed",
            },
        )
        remaining.append(
            {
                "name": "Logs",
                "app_label": "logs",
                "has_module_perms": True,
                "app_url": reverse(f"{self.name}:app_list", kwargs={"app_label": "logs"}),
                "models": log_models,
            }
        )
        return remaining

    def logs_view(self, request):
        from django.core.paginator import Paginator

        from rag_tcc_django.logs.feed import (
            LogFilterForm,
            available_sources,
            log_feed,
            present_rows,
        )

        if request.method != "GET":
            return HttpResponseNotAllowed(("GET",))
        sources = available_sources(request.user)
        if not sources:
            raise PermissionDenied
        form = LogFilterForm(request.GET, sources=sources)
        records = log_feed(request.user, sources, form.cleaned_data) if form.is_valid() else []
        page = Paginator(records, 40).get_page(request.GET.get("page"))
        page.object_list = present_rows(list(page.object_list), sources, request.user, self.name)
        query = request.GET.copy()
        query.pop("page", None)
        request.current_app = self.name
        return TemplateResponse(
            request,
            "admin/logs/feed.html",
            {
                **self.each_context(request),
                "title": "Todos os logs",
                "subtitle": None,
                "form": form,
                "page_obj": page,
                "filter_query": query.urlencode(),
            },
        )

    def get_urls(self):  # type: ignore[no-untyped-def]
        return [
            path("logs/", self.admin_view(self.logs_view), name="logs_feed"),
            path(
                "modo/<str:mode>/",
                self.admin_view(self.set_mode_view),
                name="set_mode",
            ),
            *super().get_urls(),
        ]

    @staticmethod
    def can_use_guided(request: HttpRequest) -> bool:
        return request.user.has_perm("documents.publish_document")

    @staticmethod
    def can_use_advanced(request: HttpRequest) -> bool:
        return request.user.has_perm("rag.view_embeddingindex")

    def is_guided(self, request: HttpRequest) -> bool:
        return (
            self.can_use_guided(request)
            and request.session.get(ADMIN_MODE_SESSION_KEY, "guided") == "guided"
        )

    def each_context(self, request: HttpRequest) -> dict[str, object]:
        context = super().each_context(request)
        context.update(
            {
                "admin_mode": "guided" if self.is_guided(request) else "advanced",
                "can_use_guided_admin": self.can_use_guided(request),
                "can_use_advanced_admin": self.can_use_advanced(request),
            }
        )
        if not self.is_guided(request):
            context["advanced_areas"] = self.advanced_areas(request)
        return context

    @staticmethod
    def _resolved_app_label(
        request: HttpRequest,
        app_labels: set[str],
    ) -> str | None:
        match = request.resolver_match
        if match is None:
            return None
        explicit_label = match.kwargs.get("app_label")
        if explicit_label in app_labels:
            return explicit_label
        url_name = match.url_name or ""
        for label in sorted(app_labels, key=len, reverse=True):
            if url_name.startswith(f"{label}_"):
                return label
        return None

    def get_app_list(self, request: HttpRequest, app_label: str | None = None):  # type: ignore[no-untyped-def]
        app_list = self._organized_apps(request)
        if app_label == "admin":
            app_label = "logs"
        if app_label:
            app_list = [app for app in app_list if app["app_label"] == app_label]
        if not self.is_guided(request):
            return app_list
        current_label = app_label or self._resolved_app_label(
            request,
            {app["app_label"] for app in app_list},
        )
        match = request.resolver_match
        if match and (match.url_name or "").startswith(
            (
                "admin_logentry_",
                "documents_documentstatusevent_",
                "rag_channels_webhookevent_",
                "rag_channels_outbounddelivery_",
                "logs_",
            )
        ):
            current_label = "logs"
        if current_label is None:
            return []
        return [app for app in app_list if app["app_label"] == current_label]

    def index(
        self,
        request: HttpRequest,
        extra_context: dict[str, object] | None = None,
    ) -> HttpResponse:
        if not self.is_guided(request):
            return super().index(request, extra_context=extra_context)

        from rag_tcc_django.rag.corpus import get_corpus_dashboard

        global_apps = [
            app
            for app in self._organized_apps(request)
            if app["app_label"] not in {"documents", "rag"}
        ]

        context = {
            **self.each_context(request),
            "title": "Corpus do assistente",
            "subtitle": None,
            "dashboard": get_corpus_dashboard(),
            "can_add_document": request.user.has_perm("documents.add_document"),
            "app_list": self.get_app_list(request),
            "guided_home_apps": global_apps,
            **(extra_context or {}),
        }
        request.current_app = self.name
        return TemplateResponse(request, "admin/corpus/index.html", context)

    def set_mode_view(self, request: HttpRequest, mode: str) -> HttpResponse:
        if request.method != "POST":
            return HttpResponseNotAllowed(("POST",))
        if mode == "guided":
            if not self.can_use_guided(request):
                raise PermissionDenied
        elif mode == "advanced":
            if not self.can_use_advanced(request):
                raise PermissionDenied
        else:
            raise PermissionDenied
        request.session[ADMIN_MODE_SESSION_KEY] = mode
        next_url = request.POST.get("next", "")
        if next_url and url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(next_url)
        return redirect(reverse("admin:index"))
