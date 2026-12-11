#!/bin/zsh
# Double-click this file on macOS. Keep the Terminal window open while using ExamPro.
cd "${0:A:h}" || exit 1
if [[ ! -x .venv/bin/python ]]; then
  print 'Create the project Python environment first. See README.md.'
  read '?Press Enter to close.'
  exit 1
fi
print 'ExamPro login: http://127.0.0.1:8000/login.html'
print 'Keep this window open. Press Control+C to stop the server.'
PYTHONPYCACHEPREFIX="${TMPDIR:-/tmp}/exampro-pycache" .venv/bin/python -u server.py
read '?Press Enter to close.'
