#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run the tests in tests/real_window on a real X11 window: a virtual screen (Xvfb) with a window manager
# (openbox) and real mouse and keyboard input (xdotool). Nothing appears on your own screen.
#
#     scripts/ci_real_window.sh [pytest options]
#
# Needs, on Debian/Ubuntu: xvfb openbox xdotool libxcb-cursor0 and Qt's other X11 libraries (the list is in
# .github/workflows/test.yml, job real-window).
set -euo pipefail
cd "$(dirname "$0")/.."

for tool in xvfb-run openbox xdotool; do
  command -v "$tool" >/dev/null || { echo "$tool is not installed (see the top of $0)" >&2; exit 1; }
done

export PET_PDV_REAL_WINDOW=1 QT_QPA_PLATFORM=xcb QT_SCALE_FACTOR=1
# openbox ends with the virtual screen
exec xvfb-run -a -s "-screen 0 1600x1000x24" \
  bash -c 'openbox & exec python -m pytest tests/real_window "$@"' bash "$@"
