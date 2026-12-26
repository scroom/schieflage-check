#!/bin/bash
# Runs all tests. Never contacts YouTube.
#
#   ./check.sh          everything that needs no browser window (seconds)
#   ./check.sh --all    also lets the real app measure a replica of the result page (minutes)
cd "$(dirname "$0")" || exit 1
PYTHON=python3; [ -x .venv/bin/python ] && PYTHON=$PWD/.venv/bin/python; export PYTHON
failed=0
echo "== Core, server and analysis"; $PYTHON -m pytest -q || failed=1
echo "== App";                        (cd app && node --test tests/unit_test.js) || failed=1
if [ "${1:-}" = --all ]; then
  echo "== App in a real browser";    app/tests/browser_test.sh || failed=1
fi
[ $failed = 0 ] && echo "All tests passed." || echo "Some tests FAILED."
exit $failed
