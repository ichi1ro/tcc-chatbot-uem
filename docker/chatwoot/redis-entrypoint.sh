#!/bin/sh

set -eu

: "${CHATWOOT_REDIS_PASSWORD_FILE:?missing Redis secret file}"
REDIS_PASSWORD_VALUE=
IFS= read -r REDIS_PASSWORD_VALUE < "$CHATWOOT_REDIS_PASSWORD_FILE" || [ -n "$REDIS_PASSWORD_VALUE" ]

case "$REDIS_PASSWORD_VALUE" in
  ""|*[!A-Za-z0-9_-]*)
    echo "Redis password must contain only letters, digits, underscore or hyphen" >&2
    exit 78
    ;;
esac
if [ "${#REDIS_PASSWORD_VALUE}" -lt 32 ]; then
  echo "Redis password must have at least 32 characters" >&2
  exit 78
fi

umask 077
{
  printf '%s\n' "bind 0.0.0.0"
  printf '%s\n' "protected-mode yes"
  printf '%s\n' "appendonly yes"
  printf '%s\n' "appendfsync everysec"
  printf 'requirepass %s\n' "$REDIS_PASSWORD_VALUE"
} > /run/redis/redis.conf
unset REDIS_PASSWORD_VALUE

chmod 0750 /run/redis
chmod 0400 /run/redis/redis.conf
chown redis:redis /run/redis /run/redis/redis.conf
exec /usr/bin/setpriv --reuid redis --regid redis --clear-groups \
  redis-server /run/redis/redis.conf
