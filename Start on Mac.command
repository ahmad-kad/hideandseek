#!/bin/bash
# Double-click to play. Finds Python 3.11 or newer, or shows where to get it, then runs start.py.
cd "$(dirname "$0")" || exit 1
PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
for v in 14 13 12 11; do PATH="$PATH:/Library/Frameworks/Python.framework/Versions/3.$v/bin"; done

python=""
for v in 14 13 12 11; do
  if command -v "python3.$v" >/dev/null; then python="python3.$v"; break; fi
done

if [ -z "$python" ]; then
  echo
  echo "One thing to install first: Python (free)."
  echo
  echo "  1. Press Return. The download page opens."
  echo "  2. Click the big yellow Download button, open the file, and click Continue until it finishes."
  echo "  3. Double-click \"Start on Mac\" again."
  echo
  read -r -p "Press Return to open the download page. "
  open "https://www.python.org/downloads/"
  exit 0
fi

"$python" start.py "$@"
status=$?
if [ $status -ne 0 ] && [ $status -ne 130 ]; then
  echo
  read -r -p "The game stopped. The message above says why. Press Return to close. "
fi
exit $status
