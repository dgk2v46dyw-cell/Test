#!/bin/sh
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || python3 -m venv .venv || exit 1
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt || exit 1
.venv/bin/python -m pip install -q --disable-pip-version-check --only-binary :all: cryptg 2>/dev/null
exec .venv/bin/python app.py "$@"
