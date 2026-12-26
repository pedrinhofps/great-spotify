#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
lab=$(mktemp -d)
trap 'rm -rf -- "$lab"' EXIT
bundle=plugin/io.github.pedrinhofps.greatspotify.sdPlugin
export HOME="$lab" XDG_RUNTIME_DIR="$lab" XDG_DATA_HOME="$lab/data" XDG_CONFIG_HOME="$lab/config"
export XDG_CACHE_HOME="$lab/cache" XDG_STATE_HOME="$lab/state" PYTHONDONTWRITEBYTECODE=1
unset DISPLAY WAYLAND_DISPLAY AT_SPI_BUS_ADDRESS
dbus-run-session -- "$bundle/run-plugin" --diagnostico
PYTHONPATH="$bundle:tests" dbus-run-session -- /usr/bin/python3 -B -m unittest discover -s tests
dbus-run-session -- "${NODE:-node}" --test --test-reporter=tap tests/inspector.test.cjs tests/encoder.test.cjs
