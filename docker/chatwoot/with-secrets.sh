#!/bin/sh

set -eu

: "${CHATWOOT_POSTGRES_PASSWORD_FILE:?missing PostgreSQL secret file}"
: "${CHATWOOT_REDIS_PASSWORD_FILE:?missing Redis secret file}"
: "${CHATWOOT_SECRET_KEY_BASE_FILE:?missing Rails secret file}"

POSTGRES_PASSWORD=
REDIS_PASSWORD=
SECRET_KEY_BASE=

IFS= read -r POSTGRES_PASSWORD < "$CHATWOOT_POSTGRES_PASSWORD_FILE" || [ -n "$POSTGRES_PASSWORD" ]
IFS= read -r REDIS_PASSWORD < "$CHATWOOT_REDIS_PASSWORD_FILE" || [ -n "$REDIS_PASSWORD" ]
IFS= read -r SECRET_KEY_BASE < "$CHATWOOT_SECRET_KEY_BASE_FILE" || [ -n "$SECRET_KEY_BASE" ]

if [ -z "$POSTGRES_PASSWORD" ] || [ -z "$REDIS_PASSWORD" ] || [ -z "$SECRET_KEY_BASE" ]; then
  echo "Chatwoot runtime secrets must not be empty" >&2
  exit 78
fi

export POSTGRES_PASSWORD REDIS_PASSWORD SECRET_KEY_BASE
exec "$@"
