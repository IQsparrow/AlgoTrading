#!/usr/bin/env bash
# DB backup/restore (Decision D20). The work is in scripts/db_backup.py; see its help.
#   backup.sh backup
#   backup.sh restore <file.dump> --into <database>
set -euo pipefail
cd "$(dirname "$0")/.."
exec python -m scripts.db_backup "$@"
