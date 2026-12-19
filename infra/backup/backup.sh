#!/bin/bash
# Daily database backup (compose service "backup"). The computer is off at night, so there is no fixed hour: a backup
# is taken whenever the newest one is older than BACKUP_INTERVAL_HOURS, also right after start-up.
#   backup.sh loop | once | check
set -euo pipefail
DIR=/backups
INTERVAL_MIN=$(( ${BACKUP_INTERVAL_HOURS:-24} * 60 ))
KEEP=${BACKUP_KEEP:-14}
export PGHOST=${PGHOST:-db} PGUSER=$POSTGRES_USER PGPASSWORD=$POSTGRES_PASSWORD PGDATABASE=$POSTGRES_DB

recent() { [ -n "$(find "$DIR" -maxdepth 1 -name 'haberci-*.dump' -mmin "-$1" -print -quit)" ]; }

once() {
  local stamp tmp final
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  tmp="$DIR/.partial-$stamp.dump"
  final="$DIR/haberci-$stamp.dump"
  # shellcheck disable=SC2064
  trap "rm -f '$tmp'" RETURN
  pg_dump --format=custom --compress=6 --file="$tmp" || return 1
  # grep without -q: closing the pipe early would make pg_restore (and with pipefail the check) fail
  pg_restore --list "$tmp" | grep 'TABLE DATA public events ' >/dev/null || { echo "backup is incomplete"; return 1; }
  if [ -d /repo.git ]; then
    tar -C / -czf "$DIR/.partial-git.tar.gz" repo.git && mv "$DIR/.partial-git.tar.gz" "$DIR/haberci-git.tar.gz"
  fi
  mv "$tmp" "$final"
  echo "backup written: $final ($(du -h "$final" | cut -f1))"
  # only files named by this script; runs after a verified new backup, so a failing job never removes old ones
  find "$DIR" -maxdepth 1 -name 'haberci-*T*Z.dump' -printf '%f\n' | sort -r | tail -n "+$((KEEP + 1))" |
    while read -r old; do rm -f "$DIR/$old"; echo "expired: $old"; done
}

case "${1:-loop}" in
  once) once ;;
  check) recent $(( INTERVAL_MIN + 120 )) ;;
  loop)
    while true; do
      if ! recent "$INTERVAL_MIN"; then once || echo "BACKUP FAILED, next attempt in 10 minutes"; fi
      sleep 600
    done
    ;;
esac
