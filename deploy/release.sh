#!/bin/bash
# Runs on the server: start the given image (or build one from this folder), and go back to the previous version if it is not healthy.
set -euo pipefail
cd "$(dirname "$0")/.."
export PANDIT_JWT_SECRET="$(cat "${JWT_FILE:-/opt/ecliptiq/jwt}")"
healthy() {
  for _ in $(seq 1 30); do
    docker compose -f deploy/compose.yml exec -T app python -c \
      "import urllib.request as u; u.urlopen('http://127.0.0.1:8899/readyz', timeout=3)" 2>/dev/null && return 0
    sleep 2
  done
  return 1
}
if [ -n "${1:-}" ]; then docker pull -q "$1" && docker tag "$1" ecliptiq-api:next; else docker build -t ecliptiq-api:next .; fi
docker image inspect ecliptiq-api:current >/dev/null 2>&1 && docker tag ecliptiq-api:current ecliptiq-api:previous
docker tag ecliptiq-api:next ecliptiq-api:current
docker compose -f deploy/compose.yml up -d --remove-orphans
if healthy; then
  docker image prune -f >/dev/null
  docker images --format "{{.Repository}}:{{.Tag}}" | grep "^ghcr.io/" | grep -vF "${1:-none}" | xargs -r docker rmi >/dev/null 2>&1 || true
  echo "Live: $(git rev-parse --short HEAD 2>/dev/null || echo local)"
  exit 0
fi
docker compose -f deploy/compose.yml logs --tail 40 app
if docker image inspect ecliptiq-api:previous >/dev/null 2>&1; then
  docker tag ecliptiq-api:previous ecliptiq-api:current
  docker compose -f deploy/compose.yml up -d
  healthy && echo "Not healthy. The previous version is running again."
fi
exit 1
