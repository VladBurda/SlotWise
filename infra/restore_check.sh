#!/usr/bin/env bash
# Local Compose restore rehearsal. Never modifies the source database.
set -euo pipefail
cd "$(dirname "$0")/.."
restore_db="slotwise_restore_$(date +%s)_${RANDOM}"
[[ "$restore_db" =~ ^slotwise_restore_[0-9]+_[0-9]+$ ]]
backup=$(mktemp)
cleanup() {
  docker compose exec -T postgres dropdb -U slotwise --if-exists "$restore_db"
  rm -f -- "$backup"
}
trap cleanup EXIT
docker compose exec -T postgres pg_dump -U slotwise -d slotwise -Fc > "$backup"
docker compose exec -T postgres createdb -U slotwise "$restore_db"
docker compose exec -T postgres pg_restore -U slotwise -d "$restore_db" --no-owner --exit-on-error < "$backup"
for table in appointments allocations workspaces users booking_events; do
  original=$(docker compose exec -T postgres psql -U slotwise -d slotwise -Atc "SELECT count(*) FROM $table")
  restored=$(docker compose exec -T postgres psql -U slotwise -d "$restore_db" -Atc "SELECT count(*) FROM $table")
  test "$original" = "$restored"
  echo "$table: $restored rows verified"
done
docker compose exec -T postgres psql -U slotwise -d "$restore_db" -Atc 'SELECT version_num FROM alembic_version'
echo 'Restore rehearsal passed; temporary database will be removed.'
