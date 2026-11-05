#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
project="ragtccgatewayacceptance$$"
network="${GATEWAY_ACCEPTANCE_NETWORK:-${project}-network}"
image="$(
  sed -n 's/^    image: //p' "${root}/compose.gateway.yaml" | head -n 1
)"
report="${GATEWAY_ACCEPTANCE_REPORT_PATH:-/tmp/rag-tcc-gateway-acceptance-report.json}"
django_api_container="${project}-django-api"
chatwoot_container="${project}-chatwoot"
network_created=0
port="$(
  "${root}/.venv/bin/python" -c \
    'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()'
)"

gateway_compose() {
  GATEWAY_NETWORK_NAME="${network}" \
    GATEWAY_BIND_ADDRESS=127.0.0.1 \
    GATEWAY_HTTP_PORT="${port}" \
    docker compose \
      --project-name "${project}" \
      --file "${root}/compose.gateway.yaml" \
      "$@"
}

cleanup() {
  status=$?
  trap - EXIT
  gateway_compose down --remove-orphans >/dev/null 2>&1 || true
  docker rm --force "${django_api_container}" "${chatwoot_container}" >/dev/null 2>&1 || true
  if [[ "${network_created}" == "1" ]]; then
    docker network rm "${network}" >/dev/null 2>&1 || true
  fi
  exit "${status}"
}
trap cleanup EXIT

fail() {
  printf 'gateway acceptance failed: %s\n' "$*" >&2
  exit 1
}

if docker network inspect "${network}" >/dev/null 2>&1; then
  fail "isolated acceptance network already exists: ${network}"
fi
docker network create \
  --driver bridge \
  --internal \
  --label com.rag-tcc.purpose=gateway-acceptance \
  "${network}" >/dev/null
network_created=1

for specification in \
  "${django_api_container}:django-api:8001:rag-upstream" \
  "${chatwoot_container}:chatwoot-rails:3000:chatwoot-upstream"; do
  IFS=: read -r container alias listen_port body <<<"${specification}"
  docker run \
    --detach \
    --name "${container}" \
    --user 10001:10001 \
    --read-only \
    --tmpfs /config:size=4m,mode=0700,uid=10001,gid=10001 \
    --tmpfs /data:size=4m,mode=0700,uid=10001,gid=10001 \
    --tmpfs /tmp:size=4m,mode=1777 \
    --cap-drop ALL \
    --cap-add NET_BIND_SERVICE \
    --security-opt no-new-privileges:true \
    --network "${network}" \
    --network-alias "${alias}" \
    "${image}" \
    caddy respond --listen ":${listen_port}" --body "${body}" >/dev/null
done

gateway_compose config --quiet
gateway_compose up --detach --wait --wait-timeout 120

gateway_id="$(gateway_compose ps --quiet caddy)"
[[ -n "${gateway_id}" ]] || fail "gateway container was not created"
[[ "$(docker inspect --format '{{.Config.User}}' "${gateway_id}")" == "10001:10001" ]] \
  || fail "gateway does not run as the configured non-root user"
[[ "$(docker inspect --format '{{.HostConfig.ReadonlyRootfs}}' "${gateway_id}")" == "true" ]] \
  || fail "gateway root filesystem is writable"
[[ "$(docker network inspect --format '{{.Internal}}' "${network}")" == "true" ]] \
  || fail "gateway network is not internal"

gateway_body="$(
  curl \
    --fail \
    --silent \
    --show-error \
    --resolve "gateway.test:${port}:127.0.0.1" \
    "http://gateway.test:${port}/health/live"
)"
rag_body="$(
  curl \
    --fail \
    --silent \
    --show-error \
    --resolve "rag.test:${port}:127.0.0.1" \
    "http://rag.test:${port}/"
)"
chatwoot_body="$(
  curl \
    --fail \
    --silent \
    --show-error \
    --resolve "chatwoot.test:${port}:127.0.0.1" \
    "http://chatwoot.test:${port}/"
)"
[[ "${gateway_body}" == "ok" ]] || fail "gateway health route failed"
[[ "${rag_body}" == "rag-upstream" ]] || fail "RAG host route reached the wrong upstream"
[[ "${chatwoot_body}" == "chatwoot-upstream" ]] \
  || fail "Chatwoot host route reached the wrong upstream"

internal_rag="$(
  docker run --rm --network "${network}" "${image}" \
    curl --fail --silent --show-error "http://rag.test:${port}/"
)"
internal_chatwoot="$(
  docker run --rm --network "${network}" "${image}" \
    curl --fail --silent --show-error "http://chatwoot.test:${port}/"
)"
[[ "${internal_rag}" == "rag-upstream" ]] || fail "internal RAG alias did not route"
[[ "${internal_chatwoot}" == "chatwoot-upstream" ]] \
  || fail "internal Chatwoot alias did not route"

unknown_status="$(
  curl \
    --silent \
    --output /dev/null \
    --write-out '%{http_code}' \
    --resolve "unknown.test:${port}:127.0.0.1" \
    "http://unknown.test:${port}/"
)"
[[ "${unknown_status}" == "404" ]] || fail "unknown host was not rejected"

printf '{\n' >"${report}"
printf '  "status": "passed",\n' >>"${report}"
printf '  "image": "%s",\n' "${image}" >>"${report}"
printf '  "network_internal": true,\n' >>"${report}"
printf '  "host_routes": 2,\n' >>"${report}"
printf '  "internal_routes": 2,\n' >>"${report}"
printf '  "unknown_host_status": 404\n' >>"${report}"
printf '}\n' >>"${report}"

printf 'gateway acceptance passed; report: %s\n' "${report}"
