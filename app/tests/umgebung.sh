# Sucht die beiden anderen Projektteile und das Programm. Ueberschreibbar von aussen.
finden() { for ort in "$@"; do [ -e "$ort" ] && { echo "$ort"; return; }; done; echo "Nicht gefunden: $1" >&2; exit 1; }
AUSWERTUNG=$(dirname "$(finden ../yt-audit/ranking.py ../../ranking.py)") || exit 1
SERVER=$(finden ../server ../../server) || exit 1
if [ -z "$PROGRAMM" ]; then
  if [ -x node_modules/electron/dist/electron ]; then PROGRAMM="node_modules/electron/dist/electron --no-sandbox ."
  else PROGRAMM=$(command -v schieflage-check) || { echo "Erst 'npm ci' ausfuehren oder das Paket installieren." >&2; exit 1; }; fi
fi
