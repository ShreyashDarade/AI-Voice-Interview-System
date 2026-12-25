#!/bin/sh
# Hourly: a database dump, then a copy of the files under MEDIA_ROOT (recordings, stills, resumes). The dump comes first,
# so every file it names is already there to be copied. Nothing is kept longer than 7 days after it was made or deleted:
# an erased person must not live on in a backup.
set -u
BACKUPS=${BACKUPS:-/backups}
MEDIA=${MEDIA:-/media}
KEEP_MIN=10080

dump() {
  f=$BACKUPS/interview-$(date -u +%Y%m%dT%H%M%SZ).dump
  pg_dump -U interview -Fc interview > "$f.part" && mv "$f.part" "$f" || { rm -f "$f.part"; echo "backup: the dump failed" >&2; }
  find "$BACKUPS" -name '*.dump' -mmin +$KEEP_MIN -delete
}

copy_media() {
  [ -d "$MEDIA" ] || { echo "backup: $MEDIA is not there, files are NOT backed up" >&2; return; }
  mkdir -p "$BACKUPS/media" "$BACKUPS/media-deleted"
  # new files, and files that were still being written last time
  (cd "$MEDIA" && find . -type f) | while IFS= read -r f; do
    to=$BACKUPS/media/$f
    [ -f "$to" ] && [ "$(stat -c %s "$MEDIA/$f")" = "$(stat -c %s "$to")" ] && continue
    mkdir -p "$(dirname "$to")"
    cp "$MEDIA/$f" "$to.part" && mv "$to.part" "$to" || { rm -f "$to.part"; echo "backup: could not copy $f" >&2; }
  done
  # deleted at the source: set aside, and dated so that the 7 days start now
  (cd "$BACKUPS/media" && find . -type f ! -name '*.part') | while IFS= read -r f; do
    [ -f "$MEDIA/$f" ] && continue
    to=$BACKUPS/media-deleted/$f
    mkdir -p "$(dirname "$to")"
    mv "$BACKUPS/media/$f" "$to" && touch "$to"
  done
  find "$BACKUPS/media-deleted" -type f -mmin +$KEEP_MIN -delete
}

while true; do
  dump
  copy_media
  [ -n "${ONCE:-}" ] && break
  sleep 3600
done
