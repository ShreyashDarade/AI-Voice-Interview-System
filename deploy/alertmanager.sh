#!/bin/sh
# Alertmanager reads no environment variables, so its configuration is written from them here.
set -eu
out=${OUT:-/tmp}
# a value as a quoted YAML string
q() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/''/g")"; }
# checked here: a failure inside "$( )" below would not stop the script
if [ -n "${ALERT_EMAIL_TO:-}" ]; then : "${ALERT_SMTP_HOST:?set ALERT_SMTP_HOST as host:port}"; fi
umask 077
{
  echo "route: {receiver: team, group_by: [alertname], group_wait: 30s, repeat_interval: 4h}"
  echo "receivers:"
  echo "  - name: team"
  if [ -n "${ALERT_WEBHOOK_URL:-}" ]; then
    echo "    webhook_configs:"
    echo "      - url: $(q "$ALERT_WEBHOOK_URL")"
  fi
  if [ -n "${ALERT_EMAIL_TO:-}" ]; then
    echo "    email_configs:"
    echo "      - to: $(q "$ALERT_EMAIL_TO")"
    echo "        from: $(q "${ALERT_EMAIL_FROM:-$ALERT_EMAIL_TO}")"
    echo "        smarthost: $(q "$ALERT_SMTP_HOST")"
    if [ -n "${ALERT_SMTP_USER:-}" ]; then
      printf '%s' "${ALERT_SMTP_PASSWORD:-}" > "$out/smtp_password"
      echo "        auth_username: $(q "$ALERT_SMTP_USER")"
      echo "        auth_password_file: $(q "$out/smtp_password")"
    fi
  fi
} > "$out/alertmanager.yml"
[ -n "${ALERT_WEBHOOK_URL:-}${ALERT_EMAIL_TO:-}" ] || echo "WARNING: neither ALERT_WEBHOOK_URL nor ALERT_EMAIL_TO is set, so nobody is told about alerts" >&2
exec "${ALERTMANAGER:-/bin/alertmanager}" --config.file="$out/alertmanager.yml" --storage.path=/alertmanager
