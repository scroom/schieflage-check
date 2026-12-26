#!/bin/bash
# tests/zusammen.sh <messung|vergleich> [ausfall]   App und Server zusammen, beide auf diesem Rechner
cd "$(dirname "$0")/.."; P=$(mktemp -d); A=$((8100+RANDOM%400)); B=$((A+400))
. tests/umgebung.sh; export SRV=$SERVER
export SCHIEFLAGE_DATEN=$P/server SCHIEFLAGE_PLAN=$P/plan.json PYTHONPATH=$SRV PYTHONDONTWRITEBYTECODE=1
python3 - "$P/plan.json" <<'E2'
import json, sys
p = json.load(open(__import__("os").environ["SRV"] + "/plan.json"))
p.update(begriffe={"T": ["Serverbegriff eins", "Politik"]}, pause_sekunden=[1, 1], bildanteil=1.0, neueste_app="9.9.9")
json.dump(p, open(sys.argv[1], "w"))
E2
CODE=$(python3 -m schieflage.verwaltung einladen Test | head -1 | sed 's/.*: //')
node tests/testseite.js $A > $P/seite.log & S=$!
server() { python3 -c "from wsgi import application as a; a.run('127.0.0.1', $B)" 2> $P/server.log & V=$!; }
app() { timeout 150 xvfb-run -a -s "-screen 0 1920x1080x24" $PROGRAMM --testseite=http://127.0.0.1:$A \
  --testserver=http://127.0.0.1:$B --testprofil=$P/profil --testlauf=$1 --testcode=$CODE 2>&1 | grep -v -i "dbus\|vaapi\|gpu\|ERROR:\|gvt1"; }
server; sleep 1.5; app $1
if [ "$2" = ausfall ]; then
  kill $V; echo "--- Server aus"; app messung; echo "wartend: $(ls $P/profil/ausgang/*.gz | wc -l)"
  server; sleep 1.5; echo "--- Server wieder da"; app messung; echo "wartend: $(ls $P/profil/ausgang/*.gz 2>/dev/null | wc -l)"
fi
python3 -m schieflage.verwaltung stationen; python3 -m schieflage.verwaltung befunde; python3 -m schieflage.verwaltung pruefen
echo "Quittungen: $(cat $P/profil/messungen/quittungen.jsonl | wc -l), Bilder: $(find $P/server/bilder -name '*.jpg' | wc -l), Schluesseldatei: $(stat -c %a $P/profil/teilnahme.json)"
kill $S $V; echo "Profil: $P"
