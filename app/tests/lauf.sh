#!/bin/bash
# Misst an der nachgebauten Trefferseite und vergleicht die Raenge mit dem Soll.
#   tests/lauf.sh <messung|vergleich> <Stoerung oder -> [Bildschirm] [Programm]
# Rueckgabe 0 = alle gelungenen Suchen haben die richtigen Raenge.
cd "$(dirname "$0")/.."
. tests/umgebung.sh
PROFIL=$(mktemp -d); PORT=$((8100 + RANDOM % 800)); BILDSCHIRM=${3:-1920x1080}; PROGRAMM=${4:-$PROGRAMM}
STOERUNG=${2/-/} node tests/testseite.js $PORT > "$PROFIL/server.log" & SEITE=$!
sleep .5
timeout ${ZEIT:-150} xvfb-run -a -s "-screen 0 ${BILDSCHIRM}x24" $PROGRAMM --testseite=http://127.0.0.1:$PORT \
  --testprofil="$PROFIL/profil" --testlauf=$1 2>&1 | grep Schieflage
kill $SEITE
python3 tests/pruefen.py "$PROFIL/profil/messungen" "$AUSWERTUNG"; ERGEBNIS=$?
echo "Profil: $PROFIL"
exit $ERGEBNIS
