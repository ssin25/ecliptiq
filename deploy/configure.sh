#!/bin/bash
# Run on your own computer to give the server its keys. They are typed here and sent over SSH; nothing is stored locally.
#   deploy/configure.sh SERVER_IP
set -euo pipefail
ip="${1:?usage: configure.sh SERVER_IP}"
key="${SSH_KEY:-$HOME/.ssh/ecliptiq_server}"
ask()    { local v; read -r -p "$1${2:+ [$2]}: " v; printf '%s' "${v:-${2:-}}"; }
secret() { local v; read -r -s -p "$1 (hidden): " v; echo >&2; printf '%s' "$v"; }
quote()  { printf "%s='%s'\n" "$1" "${2//\'/\'\\\'\'}"; }

site=$(ask "Web address" "${ip//./-}.sslip.io")
gemini=$(secret "Gemini API key")
host=$(ask "Mail server" smtp.gmail.com)
port=$(ask "Mail port" 587)
user=$(ask "Sender email address")
pass=$(secret "Mail app password")
[ -n "$gemini" ] && [ -n "$user" ] && [ -n "$pass" ] || { echo "Gemini key, email and password are all required." >&2; exit 1; }

{ quote SITE_ADDRESS "$site"; quote GEMINI_API_KEY "$gemini"; quote SMTP_HOST "$host"; quote SMTP_PORT "$port"
  quote SMTP_USER "$user"; quote SMTP_PASS "$pass"; quote SMTP_FROM "$user"; } |
  ssh -i "$key" "ubuntu@$ip" 'sudo install -m 640 -o root -g ecliptiq /dev/stdin /opt/ecliptiq/env && sudo rm -f /opt/ecliptiq/failed'
echo "Saved. The server deploys within a few minutes: https://$site"
