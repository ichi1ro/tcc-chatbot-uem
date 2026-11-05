# syntax=docker/dockerfile:1.7

ARG PYTHON_IMAGE="python:3.14.5-slim-trixie@sha256:7d8de339aa8619f9b25e7d474d687ae4f6ef9704adad90a136af0f485adeccb7"

FROM ${PYTHON_IMAGE} AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

COPY requirements.lock ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --requirement requirements.lock

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-deps . \
    && pip uninstall --yes pip


FROM ${PYTHON_IMAGE} AS runtime

ARG APP_VERSION="0.2.0"
ARG APP_IMAGE_DIGEST="local"

LABEL org.opencontainers.image.title="rag-tcc-django" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${APP_IMAGE_DIGEST}"

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE="rag_tcc_django.settings" \
    DJANGO_TEMPLATE_ROOT="/opt/rag-tcc-django/templates" \
    DJANGO_MEDIA_ROOT="/var/lib/rag-tcc-django/media" \
    DJANGO_STATIC_ROOT="/var/lib/rag-tcc-django/static" \
    DJANGO_PORT="8001" \
    APP_VERSION="${APP_VERSION}" \
    APP_IMAGE_DIGEST="${APP_IMAGE_DIGEST}"

RUN apt-get update \
    && apt-get upgrade --yes --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall --yes pip setuptools wheel \
    && groupadd --gid 10002 rag-django \
    && useradd --uid 10002 --gid rag-django --no-create-home --shell /usr/sbin/nologin rag-django \
    && install -d -o rag-django -g rag-django -m 0750 \
       /opt/rag-tcc-django \
       /var/lib/rag-tcc-django/media \
       /var/lib/rag-tcc-django/static

COPY --from=builder /opt/venv /opt/venv
COPY --chown=10002:10002 manage.py /opt/rag-tcc-django/manage.py
COPY --chown=10002:10002 templates /opt/rag-tcc-django/templates
COPY --chmod=0555 docker/django-entrypoint.sh /usr/local/bin/django-entrypoint

USER 10002:10002
WORKDIR /opt/rag-tcc-django
EXPOSE 8001
STOPSIGNAL SIGTERM

HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health/live', timeout=2)"]

ENTRYPOINT ["/usr/local/bin/django-entrypoint"]
CMD ["api"]
