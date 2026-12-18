#!/usr/bin/env bash
# Read-only operator snapshot. Run on the VPS after separate deployment approval.
set -euo pipefail

root=/srv/yaponcha
backup_root=/var/lib/yaponcha-backup
minutes=30
failed=0
for service in yaponcha-api.service pm2-deploy.service nginx.service postgresql.service \
    yaponcha-deploy.timer yaponcha-backup.timer yaponcha-iiko-sync.timer yaponcha-iiko-reconcile.timer; do
    state="$(systemctl is-active "$service" || true)"
    printf 'unit=%s active=%s\n' "$service" "$state"
    if [[ "$state" != active ]]; then failed=1; fi
done

for service in yaponcha-iiko-sync.service yaponcha-iiko-reconcile.service \
    yaponcha-deploy.service yaponcha-backup.service; do
    printf 'unit=%s ' "$service"
    systemctl show "$service" -p Result -p ExecMainExitTimestamp --value | paste -sd ' ' -
    if [[ "$(systemctl show "$service" -p Result --value)" != success ]]; then failed=1; fi
done

for folder in "$root" "$backup_root"; do
    if [[ -d "$folder" ]]; then
        percent="$(df -P "$folder" | awk 'NR == 2 {gsub(/%/, "", $5); print $5}')"
        printf 'disk_path=%s used_percent=%s\n' "$folder" "$percent"
        if [[ ! "$percent" =~ ^[0-9]+$ ]] || (( percent >= 85 )); then failed=1; fi
    else
        printf 'disk_path=%s missing=true\n' "$folder"
        failed=1
    fi
done

latest_backup="$(find "$backup_root" -mindepth 2 -maxdepth 2 -name database.dump \
    -type f -printf '%T@\n' 2>/dev/null | sort -nr | sed -n '1p' || true)"
if [[ -n "$latest_backup" ]]; then
    backup_age=$(( $(date +%s) - ${latest_backup%.*} ))
    printf 'backup_age_seconds=%s\n' "$backup_age"
    if (( backup_age > 15 * 86400 )); then failed=1; fi
else
    printf 'backup_age_seconds=unknown\n'
    failed=1
fi

# Emit counts only. Access log and journal messages are never printed.
if [[ -r /var/log/nginx/yaponcha.access.log ]]; then
    tail -n 5000 /var/log/nginx/yaponcha.access.log |
        awk -F'"' '{split($3,a," "); if (a[1] ~ /^(429|502|503)$/) n[a[1]]++}
                   END {printf "http_last_5000 429=%d 502=%d 503=%d\n", n[429],n[502],n[503]}'
else
    printf 'http_last_5000=unknown\n'
fi
journalctl -u yaponcha-api.service --since "$minutes minutes ago" -o cat --no-pager |
    awk '/^order_access result=pin_invalid$/ {pin++}
         /^order_access result=(location_inaccurate|outside_cafe|location_stale)$/ {geo++}
         /^order_access result=rate_limited$/ {rate++}
         END {printf "access_last_30m pin_invalid=%d geofence_rejected=%d rate_limited=%d\n",pin,geo,rate}'

if ! runuser -u yaponcha -- "$root/current/backend/.venv/bin/python" "$root/current/backend/manage.py" \
    check_iiko_readiness --check-terminal --settings=config.settings_production; then
    failed=1
fi
exit "$failed"
