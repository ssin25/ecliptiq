#!/bin/bash
# First start of an Ubuntu server on Oracle Cloud. Attach as the "Cloud-init script" when creating it.
REPO="ssin25/ecliptiq"
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive

# Oracle's Ubuntu image blocks everything except SSH.
for port in 80 443; do iptables -I INPUT 5 -p tcp --dport $port -m state --state NEW -j ACCEPT; done
netfilter-persistent save || true

# The free 1 GB server needs swap.
if [ "$(free -m | awk '/^Mem/{print $2}')" -lt 2000 ] && [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile; chmod 600 /swapfile; mkswap /swapfile; swapon /swapfile
  echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi

apt="apt-get -o DPkg::Lock::Timeout=300"
$apt update
$apt install -y docker.io docker-compose-v2 unattended-upgrades git curl

useradd --system --create-home --shell /usr/sbin/nologin --groups docker ecliptiq
install -d -o ecliptiq -g ecliptiq -m 750 /opt/ecliptiq
openssl rand -hex 32 > /opt/ecliptiq/jwt
chown ecliptiq:ecliptiq /opt/ecliptiq/jwt; chmod 600 /opt/ecliptiq/jwt
sudo -u ecliptiq git clone -q "https://github.com/$REPO.git" /opt/ecliptiq/app

cat > /etc/systemd/system/ecliptiq-update.service <<'UNIT'
[Unit]
Description=Deploy the newest ECLIPTIQ build
After=docker.service network-online.target
Wants=network-online.target
[Service]
Type=oneshot
User=ecliptiq
ExecStart=/opt/ecliptiq/app/deploy/update.sh
TimeoutStartSec=20min
UNIT
cat > /etc/systemd/system/ecliptiq-update.timer <<'UNIT'
[Unit]
Description=Check for a new ECLIPTIQ build
[Timer]
OnBootSec=2min
OnUnitActiveSec=2min
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now ecliptiq-update.timer
