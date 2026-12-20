#!/bin/sh
set -eu
cd "$(dirname "$0")"
uv sync --locked --python 3.13
if [ ! -x node_modules/.bin/electron ]; then npm ci; fi
exec npm start
