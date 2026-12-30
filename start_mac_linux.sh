#!/bin/sh
cd "$(dirname "$0")" || exit 1
[ -f venv/ready.txt ] || { python3 -m venv venv && venv/bin/python -m pip install -r requirements.txt && echo ok > venv/ready.txt; } || exit 1
exec venv/bin/python run.py
