#!/usr/bin/env bash
# Activate the desired Python environment before running this script.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
exec python -m shoebox.cli serve --host 127.0.0.1 --port "${SHOEBOX_PORT:-7860}"
