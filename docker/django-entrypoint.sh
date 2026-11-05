#!/bin/sh
set -eu

role="${1:-api}"

case "${role}" in
  api)
    exec rag-tcc-django
    ;;
  worker)
    exec rag-tcc-django-worker
    ;;
  migrate)
    rag-tcc-django-manage migrate --noinput
    exec rag-tcc-django-manage collectstatic --noinput
    ;;
  manage)
    shift
    exec rag-tcc-django-manage "$@"
    ;;
  *)
    exec "$@"
    ;;
esac

