#!/usr/bin/env bash
# DB backup/restore (Decision D20). Requires DATABASE_URL or PG* env vars.
set -euo pipefail

CMD="${1:-backup}"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT_DIR="${BACKUP_DIR:-./backups}"
mkdir -p "$OUT_DIR"

case "$CMD" in
  backup)
    FILE="$OUT_DIR/algo_$STAMP.dump"
    echo "Backing up to $FILE"
    pg_dump "${DATABASE_URL:?set DATABASE_URL}" -Fc -f "$FILE"
    echo "done"
    ;;
  restore)
    FILE="${2:?usage: backup.sh restore <file.dump>}"
    echo "Restoring from $FILE"
    pg_restore --clean --if-exists -d "${DATABASE_URL:?set DATABASE_URL}" "$FILE"
    echo "done"
    ;;
  *)
    echo "usage: backup.sh [backup|restore <file>]"; exit 1 ;;
esac
