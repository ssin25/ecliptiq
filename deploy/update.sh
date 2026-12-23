#!/bin/bash
# Runs on the server every two minutes. Deploys the newest commit on main once GitHub has built it.
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/ecliptiq/app}"
STATE="${STATE:-/opt/ecliptiq}"
[ -r "$STATE/env" ] || exit 0   # Not configured yet: see deploy/configure.sh.

cd "$APP_DIR"
git fetch -q origin main
new=$(git rev-parse origin/main)
want="$new $(sha256sum "$STATE/env" | cut -c1-16)"
[ "$want" != "$(cat "$STATE/deployed" 2>/dev/null)" ] || exit 0
[ "$want" != "$(cat "$STATE/failed" 2>/dev/null)" ] || exit 0

repo=$(git remote get-url origin | sed -E 's#^.*github\.com[:/]##; s#\.git$##')
arch=$(uname -m); case "$arch" in aarch64|arm64) arch=arm64 ;; *) arch=amd64 ;; esac
image="ghcr.io/$repo:$new-$arch"
docker pull -q "$image" >/dev/null 2>&1 || exit 0   # Still building, or the tests failed.

git reset -q --hard "$new"
set -a; . "$STATE/env"; set +a
if JWT_FILE="$STATE/jwt" deploy/release.sh "$image"; then
  echo "$want" > "$STATE/deployed"; rm -f "$STATE/failed"
else
  echo "$want" > "$STATE/failed"; exit 1
fi
