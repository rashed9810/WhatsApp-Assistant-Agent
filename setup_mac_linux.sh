#!/usr/bin/env bash
# Installs everything once. Safe to run again.
set -e
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3 is missing: https://www.python.org/downloads/"; exit 1; }
command -v npm >/dev/null || { echo "Node.js is missing: https://nodejs.org (version 18 or newer)"; exit 1; }

cd brain
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -r requirements_step7_voice.txt -r requirements_dev.txt
[ -f .env ] || cp .env.example .env

cd ../bridge
npm install

cd ../brain
.venv/bin/python check_step8.py
echo
echo "Done. Now put your OpenAI key in brain/.env and your test number in bridge/config.js"
echo "Photos are optional (2 to 6 GB): brain/.venv/bin/pip install -r brain/requirements_step7_images.txt"
