#!/bin/bash
# Lets the real app measure the replica of the result page and checks the ranks.
# With the server part it also checks the way from the app to the intake server.
#
#   tests/browser_test.sh            all scenarios, about three minutes
#   tests/browser_test.sh network    one of: measurement comparison network captcha empty server
#
# Needs xvfb and Electron (npm ci) or the installed app: PROGRAM=schieflage-check
cd "$(dirname "$0")/.." || exit 1
export PYTHONPATH=.. PYTHONDONTWRITEBYTECODE=1
PYTHON=${PYTHON:-python3}
# Asking for Electron's path also downloads it the first time
PROGRAM=${PROGRAM:-$(node -p "require('electron')" | tail -1) --no-sandbox .}
SCENARIOS=${*:-measurement comparison network captcha empty server}
FAILED=0

for scenario in $SCENARIOS; do
  folder=$(mktemp -d); port=$((8100 + RANDOM % 400)); options=(); kind=measurement; fault=
  case $scenario in
    comparison) kind=comparison ;;
    network|captcha|empty) fault=$scenario ;;
  esac
  FAULT=$fault node tests/test_page.js $port > "$folder/page.log" & page=$!
  $PYTHON tests/check_browser_test.py make-plan "$folder/plan.json"
  if [ "$scenario" = server ]; then
    export SCHIEFLAGE_DATA=$folder/server SCHIEFLAGE_PLAN=$folder/plan.json
    code=$($PYTHON -m schieflage.server.admin invite Test | head -1 | sed 's/.*: //')
    $PYTHON -c "from schieflage.server.wsgi import application as a; a.run('127.0.0.1', $((port + 400)))" \
      > "$folder/server.log" 2>&1 & server=$!
    options=(--test-server=http://127.0.0.1:$((port + 400)) "--test-invitation=$code")
  fi
  sleep 1.5
  timeout 240 xvfb-run -a -s "-screen 0 1366x768x24" $PROGRAM --force-dark-mode "--test-site=http://127.0.0.1:$port" \
    "--test-profile=$folder/profile" "--test-plan=$folder/local_plan.json" --test-run=$kind "${options[@]}" > "$folder/app.log" 2>&1
  if $PYTHON tests/check_browser_test.py "$scenario" "$folder" "http://127.0.0.1:$port"; then
    echo "ok      $scenario"; rm -rf "$folder"
  else
    echo "FAILED  $scenario, see $folder"; FAILED=1
  fi
  kill $page ${server:-}; server=
done 2>/dev/null
exit $FAILED
