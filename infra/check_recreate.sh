#!/usr/bin/env bash
# Local deployment regression: API replacement must not require restarting Nginx.
set -euo pipefail
cd "$(dirname "$0")/.."
frontend_before=$(docker compose ps -q frontend)
test -n "$frontend_before"
backend_before=$(docker compose ps -q backend)
old_ip=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$backend_before")
network=$(docker inspect --format '{{range $name, $value := .NetworkSettings.Networks}}{{$name}}{{end}}' "$backend_before")
holder="slotwise-dns-check-$$"
cleanup() {
  docker rm -f "$holder" >/dev/null 2>&1 || true
  docker compose up -d --no-deps backend >/dev/null
}
trap cleanup EXIT
# Hold the old address with an inert container so this tests an actual IP change.
docker compose stop backend
docker compose rm -f backend
docker run -d --name "$holder" --network "$network" --ip "$old_ip" redis:7-alpine sleep 180 >/dev/null
docker compose up -d --no-deps --wait backend
backend_after=$(docker compose ps -q backend)
test "$backend_before" != "$backend_after"
new_ip=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$backend_after")
test "$old_ip" != "$new_ip"
echo "API address changed: $old_ip -> $new_ip"
test "$frontend_before" = "$(docker compose ps -q frontend)"
for attempt in $(seq 1 15); do
  if python3 infra/check_stack.py; then
    echo 'API replacement passed without restarting the frontend.'
    exit 0
  fi
  sleep 1
done
exit 1
