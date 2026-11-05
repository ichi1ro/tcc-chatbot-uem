#!/bin/sh

set -eu

: "${CHATWOOT_REDIS_PASSWORD_FILE:?missing Redis secret file}"
REDISCLI_AUTH=
IFS= read -r REDISCLI_AUTH < "$CHATWOOT_REDIS_PASSWORD_FILE" || [ -n "$REDISCLI_AUTH" ]
export REDISCLI_AUTH
exec redis-cli -h 127.0.0.1 -p 6379 ping
