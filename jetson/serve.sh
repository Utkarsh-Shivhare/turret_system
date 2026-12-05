#!/bin/sh
# Serve the HUD and API on port 80.
# Uses the Python already on this Jetson. Does not install or change packages.
# Torch 2.11 is already installed; libcudss lives next to it and is only added
# to this process's library path.
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)
OWNER=$(stat -c '%U' "$ROOT")
HOME_DIR=$(getent passwd "$OWNER" | cut -d: -f6)
PY_MM=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
NVIDIA_LIB="$HOME_DIR/.local/lib/python${PY_MM}/site-packages/nvidia/cu12/lib"
export TURRET_HOST="${TURRET_HOST:-0.0.0.0}"
export TURRET_PORT="${TURRET_PORT:-80}"
if [ -d "$NVIDIA_LIB" ]; then
  export LD_LIBRARY_PATH="$NVIDIA_LIB${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
exec python3 -m backend.server
