#!/bin/bash
# Removes server and website. The collected data in /var/lib/schieflage stays.
set -u
[ "$(id -u)" = 0 ] || { echo "Please start this with sudo."; exit 1; }
systemctl disable --now schieflage-{watch,close-day,website}.timer schieflage.service
rm -f /etc/systemd/system/schieflage.service /etc/systemd/system/schieflage-{close-day,watch,website}.{service,timer} /usr/local/bin/schieflage
systemctl daemon-reload
rm -rf /opt/schieflage /etc/schieflage /var/www/schieflage-check
echo "Removed. Still there: /var/lib/schieflage (data), the user schieflage and three Ubuntu packages."
echo "If you had set up Apache: a2dissite schieflage schieflage-le-ssl schieflage-website schieflage-website-le-ssl && systemctl reload apache2"
