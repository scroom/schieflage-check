#!/bin/bash
# Entfernt die Annahmestelle. Die gesammelten Daten in /var/lib/schieflage bleiben.
set -u
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten."; exit 1; }
systemctl disable --now schieflage-wache.timer schieflage-abschluss.timer schieflage.service
rm -f /etc/systemd/system/schieflage.service /etc/systemd/system/schieflage-{abschluss,wache}.{service,timer} /usr/local/bin/schieflage
systemctl daemon-reload
rm -rf /opt/schieflage /etc/schieflage
echo "Entfernt. Geblieben sind: /var/lib/schieflage (Daten), der Benutzer schieflage und die drei Ubuntu-Pakete."
echo "Falls eingerichtet: a2dissite schieflage-le-ssl schieflage && systemctl reload apache2"
