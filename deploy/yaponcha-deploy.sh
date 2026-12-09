#!/usr/bin/env bash
set -euo pipefail
umask 022

root=/srv/yaponcha
repo="$root/repo"
state=/var/lib/yaponcha-deploy
domain=yaponcha-anime-cafe.uz

as_deploy() {
    runuser -u deploy -- "$@"
}

as_django() {
    runuser -u yaponcha -- "$release/backend/.venv/bin/python" "$release/backend/manage.py" \
        "$@" --settings=config.settings_production
}

pm2() {
    runuser -u deploy -- env HOME=/home/deploy /home/deploy/.local/bin/pm2 "$@"
}

set_current() {
    ln -sfnT "$1" "$root/.current-next"
    mv -Tf "$root/.current-next" "$root/current"
}

exec 9>"$state/lock"
flock -n 9 || exit 0

as_deploy git -C "$repo" fetch --prune --no-tags origin
bundle="$(as_deploy git -C "$repo" rev-parse --verify -q refs/remotes/origin/production-ready)" || exit 0
if ! as_deploy git -C "$repo" cat-file -e "$bundle:frontend.tar.gz" 2>/dev/null; then
    echo "Waiting for GitHub Actions to publish the frontend archive."
    exit 0
fi
revision="$(as_deploy git -C "$repo" rev-parse "$bundle^1^{commit}")"
previous="$(readlink -e "$root/current")"
if [[ "$(cat "$previous/frontend/dist/revision.txt" 2>/dev/null || true)" == "$revision" ]]; then
    exit 0
fi
if [[ "$(cat "$state/failed" 2>/dev/null || true)" == "$revision" ]]; then
    exit 0
fi

release="$root/releases/ci-$revision"
activation_started=0
backup_tmp=''
recover() {
    local status=$?
    if [[ "$status" -ne 0 ]]; then
        printf '%s\n' "$revision" > "$state/failed"
        if [[ "$activation_started" -eq 1 ]]; then
            echo "Restoring previous code release. Check schema compatibility if migrations ran." >&2
            set_current "$previous"
            systemctl restart yaponcha-api.service || true
            pm2 startOrRestart "$previous/deploy/ecosystem.config.cjs" || true
            pm2 save || true
        fi
        if [[ -n "$backup_tmp" ]]; then
            rm -f -- "$backup_tmp"
        fi
    fi
}
trap recover EXIT
trap 'exit 143' TERM

if [[ ! -e "$release/.git" ]]; then
    as_deploy git -C "$repo" worktree add --detach "$release" "$revision"
fi
test "$(as_deploy git -C "$release" rev-parse HEAD)" = "$revision"

as_deploy python3 -m venv "$release/backend/.venv"
as_deploy "$release/backend/.venv/bin/python" -m pip install -r "$release/backend/requirements.txt"
as_deploy mkdir -p "$release/frontend/dist"
as_deploy git -C "$repo" show "$bundle:frontend.tar.gz" |
    as_deploy tar -xzf - -C "$release/frontend/dist" --no-same-owner --no-same-permissions
test -s "$release/frontend/dist/index.html"
test -s "$release/frontend/dist/images/yaponcha_logo.svg"

install -d -m 2750 -o yaponcha -g www-data "$release/backend/staticfiles"
as_django check --deploy
as_django collectstatic --noinput
chgrp -R www-data "$release/backend/staticfiles"
find "$release/backend/staticfiles" -type d -exec chmod 2750 {} +
find "$release/backend/staticfiles" -type f -exec chmod 0640 {} +
runuser -u www-data -- test -r "$release/backend/staticfiles/admin/css/base.css"

if ! as_django migrate --check; then
    as_django migrate --plan
    activation_started=1
    systemctl stop yaponcha-api.service
    backup_tmp="$(mktemp "$root/backups/.migration.XXXXXX")"
    runuser -u postgres -- pg_dump -Fc --no-owner --no-privileges yaponcha > "$backup_tmp"
    mv -T "$backup_tmp" "$root/backups/pre-migration-$revision.dump"
    backup_tmp=''
    as_django migrate --noinput
fi

activation_started=1
set_current "$release"
systemctl restart yaponcha-api.service
pm2 startOrRestart "$release/deploy/ecosystem.config.cjs"
pm2 save

curl_frontend=(curl -fsS --retry 5 --retry-connrefused --max-time 5 --resolve "$domain:443:127.0.0.1")
"${curl_frontend[@]}" "https://$domain/" -o "$state/index.html"
cmp "$state/index.html" "$release/frontend/dist/index.html"
"${curl_frontend[@]}" "https://$domain/api/menu/" -o "$state/menu.json"
python3 -c 'import json, sys; assert isinstance(json.load(sys.stdin), list)' < "$state/menu.json"

as_deploy bash -c 'printf "%s\n" "$1" > "$2/.revision.tmp" && mv -T "$2/.revision.tmp" "$2/revision.txt"' \
    bash "$revision" "$release/frontend/dist"
rm -f -- "$state/failed"
echo "Deployed $revision"
