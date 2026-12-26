#!/bin/bash
# Richtet die Annahmestelle auf Ubuntu 24.04 ein. Aendert nichts an Apache,
# Firewall oder anderen Diensten. Rueckgaengig: entfernen.sh
#   sudo bash einrichtung/einrichten.sh [--mail adresse@beispiel.de]
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten."; exit 1; }
. /etc/os-release; [ "$ID" = ubuntu ] || { echo "Nur fuer Ubuntu gedacht."; exit 1; }
if ! systemctl is-active -q schieflage 2>/dev/null && ss -Hltn 'sport = :8765' | grep -q .; then
  echo "Port 8765 ist schon belegt. Abbruch, nichts geaendert."; exit 1
fi

echo "1. Pakete aus den Ubuntu-Quellen"
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-flask python3-cryptography gunicorn

echo "2. Eigener Benutzer ohne Anmeldung"
id schieflage >/dev/null 2>&1 || useradd --system --home-dir /var/lib/schieflage --shell /usr/sbin/nologin schieflage

echo "3. Programm nach /opt/schieflage, Messplan nach /etc/schieflage"
install -d -m 755 /opt/schieflage/schieflage /etc/schieflage
install -m 644 wsgi.py /opt/schieflage/
install -m 644 schieflage/*.py /opt/schieflage/schieflage/
[ -e /etc/schieflage/plan.json ] || install -m 644 plan.json /etc/schieflage/
install -d -m 750 -o schieflage -g schieflage /var/lib/schieflage
if [ "${1:-}" = --mail ] && [ -n "${2:-}" ]; then
  echo "SCHIEFLAGE_WACHE=--mail $2" > /etc/schieflage/wache.conf
fi

echo "4. Dienst, Tagesabschluss, Wache"
install -m 755 einrichtung/schieflage /usr/local/bin/schieflage
install -m 644 einrichtung/schieflage*.service einrichtung/schieflage*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now schieflage.service schieflage-abschluss.timer schieflage-wache.timer
systemctl restart schieflage.service
sleep 2
if python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/', timeout=5)"; then
  echo "Fertig. Der Dienst laeuft, von aussen ist er noch nicht erreichbar."
else
  echo "Der Dienst antwortet nicht. Protokoll: journalctl -u schieflage -n 30"; exit 1
fi
