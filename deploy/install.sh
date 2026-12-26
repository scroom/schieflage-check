#!/bin/bash
# Installs or updates server and website on Ubuntu 24.04. Changes nothing about Apache,
# the firewall or other services. Undo with uninstall.sh.
#
#   sudo bash deploy/install.sh [--mail address@example.org]
#
# The first time it asks for the details of the imprint. They are stored in
# /etc/schieflage/contact.json, only on this server.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(id -u)" = 0 ] || { echo "Please start this with sudo."; exit 1; }
. /etc/os-release; [ "$ID" = ubuntu ] || { echo "This is made for Ubuntu only."; exit 1; }
if ! systemctl is-active -q schieflage 2>/dev/null && ss -Hltn 'sport = :8765' | grep -q .; then
  echo "Port 8765 is already in use. Stopped, nothing was changed."; exit 1
fi

echo "1. Packages from the Ubuntu archive"
# NEEDRESTART_SUSPEND and --no-upgrade: other services are neither restarted nor updated
NEEDRESTART_SUSPEND=1 DEBIAN_FRONTEND=noninteractive \
  apt-get install -y --no-upgrade --no-install-recommends python3-flask python3-cryptography gunicorn

echo "2. A user of its own that nobody can log in as"
id schieflage >/dev/null 2>&1 || useradd --system --home-dir /var/lib/schieflage --shell /usr/sbin/nologin schieflage

echo "3. Program to /opt/schieflage, study plan to /etc/schieflage"
rm -rf /opt/schieflage/schieflage
install -d -m 755 /opt/schieflage/schieflage /etc/schieflage
cp -r schieflage/__init__.py schieflage/core schieflage/server schieflage/website /opt/schieflage/schieflage/
install -d -m 755 /opt/schieflage/study
cp study/coding_scheme.json study/official_channels.csv study/media_orientation.csv /opt/schieflage/study/
chown -R root:root /opt/schieflage && chmod -R u=rwX,go=rX /opt/schieflage
if [ ! -e /etc/schieflage/plan.json ]; then
  install -m 644 study/plan.json /etc/schieflage/
elif ! cmp -s study/plan.json /etc/schieflage/plan.json; then
  echo "   The existing /etc/schieflage/plan.json stays. It differs from study/plan.json:"
  diff /etc/schieflage/plan.json study/plan.json || true
fi
install -d -m 750 -o schieflage -g schieflage /var/lib/schieflage
if [ "${1:-}" = --mail ] && [ -n "${2:-}" ]; then
  echo "SCHIEFLAGE_WATCH=--mail $2" > /etc/schieflage/watch.conf
fi

echo "4. Imprint of the website"
install -d -m 755 -o schieflage -g schieflage /var/www/schieflage-check
if [ ! -e /etc/schieflage/contact.json ]; then
  python3 deploy/ask_contact.py /etc/schieflage/contact.json
fi

echo "5. Service, daily seal, watch, website"
install -m 755 deploy/schieflage /usr/local/bin/schieflage
install -m 644 deploy/schieflage*.service deploy/schieflage*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now schieflage.service schieflage-close-day.timer schieflage-watch.timer schieflage-website.timer
systemctl restart schieflage.service
sleep 2
if ! python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/', timeout=5)"; then
  echo "The service does not answer. Log: journalctl -u schieflage -n 30"; exit 1
fi
schieflage website
echo "Done. Service and website are ready. They cannot be reached from outside yet."
