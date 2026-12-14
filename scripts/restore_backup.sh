#!/usr/bin/env bash
# Load tables from a scripts/backup.sh copy (schema/<table>.sql + ch/<table>/<part>/) into this
# clone's db-ch, e.g. staging on the backup host.
#
# Incremental: a table loaded before from the same BACKUP_DIR with the same schema reloads only the
# partitions whose parts changed in the backup since (any insert, merge, mutation or delete on the
# source renames parts), and drops partitions the backup no longer has. Anything else is dropped
# and fully loaded. What was loaded is kept in CH_DATA_DIR/restore_manifest/<table uuid>.*, so a
# recreated table or a new data dir means a full load. Local writes to a reloaded partition are lost.
# A mutation on the source (ALTER … DELETE/UPDATE, DELETE FROM) renames every part, so the next run
# reloads all of that table's partitions.
# Parts are copied, never moved, so the backup stays intact. Not during a backup run (half-sent parts).
#
# Usage (from the clone, as root):  scripts/restore_backup.sh BACKUP_DIR [TABLE...]
#   No TABLE: every table in BACKUP_DIR/schema. FULL=1: drop and fully reload each table.
#   ENV_FILE (default .env.staging.api), COMPOSE_FILE (default docker-compose.prod.api.yml),
#   CH_DATA_DIR (default: ENV_FILE's).
set -euo pipefail
export LC_ALL=C   # comm needs one sort order

cd "$(dirname "$0")/.."
B=$(realpath "${1:?usage: restore_backup.sh BACKUP_DIR [TABLE...]}"); shift
ENV_FILE=${ENV_FILE:-.env.staging.api}
COMPOSE_FILE=${COMPOSE_FILE:-docker-compose.prod.api.yml}
CH_DATA=${CH_DATA_DIR:-$(grep -m1 '^CH_DATA_DIR=' "$ENV_FILE" | cut -d= -f2-)}
[ -d "$CH_DATA/store" ] || { echo "CH_DATA_DIR ($CH_DATA) has no store/" >&2; exit 1; }
OWNER=$(stat -c %u:%g "$CH_DATA/store")
M=$CH_DATA/restore_manifest; mkdir -p "$M"; chown "$OWNER" "$M"
ch() { docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T db-ch clickhouse-client -q "$1" </dev/null; }   # not the loops' stdin
NOGUARD="SETTINGS max_table_size_to_drop=0, max_partition_size_to_drop=0"   # past the 50 GB guard
pid() { sed -E 's/_[0-9]+_[0-9]+_[0-9]+(_[0-9]+)?$//'; }                      # part name → partition id
uuid_of() { ch "SELECT uuid FROM system.tables WHERE database='default' AND name='$1'"; }

[ $# -gt 0 ] || set -- $(ls "$B/schema" | sed 's/\.sql$//')
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
for t in "$@"; do
  s=$B/schema/$t.sql
  [ -f "$s" ] || { echo "$t: no $s" >&2; exit 1; }
  { ls "$B/ch/$t" 2>/dev/null || true; } | sort > "$TMP/new"   # no ch/<table>/: no parts
  { cat "$s"; echo "-- from $B"; } > "$TMP/sql"
  uuid=$(uuid_of "$t")
  if [ -z "${FULL:-}" ] && [ -n "$uuid" ] && [ -f "$M/$uuid.parts" ] && cmp -s "$TMP/sql" "$M/$uuid.sql"; then
    comm -3 "$M/$uuid.parts" "$TMP/new" | tr -d '\t' | pid | sort -u > "$TMP/changed"
    for p in $(cat "$TMP/changed"); do ch "ALTER TABLE default.\`$t\` DROP PARTITION ID '$p' $NOGUARD"; done
    while read -r p; do grep -qxF "$(pid <<< "$p")" "$TMP/changed" && echo "$p"; done < "$TMP/new" > "$TMP/attach" || true
    how="$(wc -l < "$TMP/changed") partitions reloaded"
  else
    [ -z "$uuid" ] || rm -f "$M/$uuid.parts" "$M/$uuid.sql"
    ch "DROP TABLE IF EXISTS default.\`$t\` SYNC $NOGUARD"
    ch "$(cat "$s")"
    uuid=$(uuid_of "$t")
    cp "$TMP/new" "$TMP/attach"
    how="full load"
  fi
  det=$CH_DATA/store/${uuid:0:3}/$uuid/detached
  while read -r p; do
    cp -a "$B/ch/$t/$p" "$det/"; chown -R "$OWNER" "$det/$p"
    ch "ALTER TABLE default.\`$t\` ATTACH PART '$p'"
  done < "$TMP/attach"
  cp "$TMP/sql" "$M/$uuid.sql"; cp "$TMP/new" "$M/$uuid.parts"   # only once every part is in
  echo "$t: $how, $(wc -l < "$TMP/attach") parts attached, $(ch "SELECT count() FROM default.\`$t\`") rows"
done
