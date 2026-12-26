#!/bin/bash
# Removes the intake server. The collected data in /var/lib/schieflage stays.
set -u
[ "$(id -u)" = 0 ] || { echo "Please start this with sudo."; exit 1; }
systemctl disable --now schieflage-watch.timer schieflage-close-day.timer schieflage.service
rm -f /etc/systemd/system/schieflage.service /etc/systemd/system/schieflage-{close-day,watch}.{service,timer} /usr/local/bin/schieflage
systemctl daemon-reload
rm -rf /opt/schieflage /etc/schieflage
echo "Removed. Still there: /var/lib/schieflage (data), the user schieflage and three Ubuntu packages."
echo "If you had set up Apache: a2dissite schieflage-le-ssl schieflage && systemctl reload apache2"
